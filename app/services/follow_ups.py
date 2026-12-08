"""跟进记录的业务逻辑：创建 / 列表 / 修改 / 作废。

角色与权限口径（对接点见 README）：
- 新增跟进：线索必须在私海（已领取），公海线索返回 409；
- 修改跟进：只有创建人可改，且创建后 24 小时内可改 content 与 result_tag，occurred_at 不可改；
- 作废跟进：只有主管可作废，作废后重算线索的 last_follow_up_at；
- 不提供物理删除接口，只能软删除。

时间口径：所有时间点统一为带时区的 UTC，比较时不再混用 naive datetime。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import clock
from ..config import Settings, get_settings
from ..errors import ApiError
from ..models import POOL_PUBLIC, SalesFollowUp, SalesLead
from ..rules import evaluate_follow_up_validity
from ..schemas import FollowUpCreateIn, FollowUpPatchIn
from .lead_state import recompute_lead_follow_up_state, refresh_lead_after_valid_follow_up
from .notifications import schedule_follow_up_reminder


def as_utc(value: datetime) -> datetime:
    """把 naive 时间当成 UTC；带时区的转成 UTC。"""

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class Actor:
    """当前操作人。取自请求头，供鉴权判定使用。"""

    user_id: uuid.UUID
    role: str

    @property
    def is_supervisor(self) -> bool:
        return self.role in ("supervisor", "manager")


def get_lead_or_404(session: Session, lead_id: uuid.UUID) -> SalesLead:
    lead = session.get(SalesLead, lead_id)
    if lead is None or lead.deleted_at is not None:
        raise ApiError(404, "lead_not_found", "线索不存在或已删除")
    return lead


def get_follow_up_or_404(session: Session, follow_up_id: uuid.UUID) -> SalesFollowUp:
    row = session.get(SalesFollowUp, follow_up_id)
    if row is None or row.deleted_at is not None:
        raise ApiError(404, "follow_up_not_found", "跟进记录不存在或已删除")
    return row


def create_follow_up(
    session: Session,
    *,
    lead_id: uuid.UUID,
    actor: Actor,
    payload: FollowUpCreateIn,
    settings: Settings | None = None,
    submitted_at: datetime | None = None,
    org_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
) -> tuple[SalesFollowUp, SalesLead]:
    """新增一条跟进记录，并按判定结果刷新线索状态。"""

    cfg = settings or get_settings()
    lead = get_lead_or_404(session, lead_id)

    if lead.pool_status == POOL_PUBLIC:
        raise ApiError(409, "lead_in_public_pool", "公海线索不允许新增跟进，请先领取线索")

    submitted = as_utc(submitted_at) if submitted_at is not None else clock.now()
    occurred = as_utc(payload.occurred_at)

    outcome = evaluate_follow_up_validity(
        follow_up_type=payload.type,
        content=payload.content,
        occurred_at=occurred,
        submitted_at=submitted,
        min_content_length=cfg.min_content_length,
        validity_window_hours=cfg.validity_window_hours,
    )

    row = SalesFollowUp(
        lead_id=lead.id,
        type=payload.type,
        occurred_at=occurred,
        content=payload.content,
        contact_person=payload.contact_person,
        result_tag=payload.result_tag,
        next_follow_up_at=as_utc(payload.next_follow_up_at) if payload.next_follow_up_at else None,
        attachments=[a.model_dump() for a in payload.attachments],
        is_valid=outcome.is_valid,
        validity_reasons=list(outcome.reasons),
        org_id=org_id or lead.org_id,
        site_id=site_id or lead.site_id,
        created_by=actor.user_id,
        created_at=submitted,
        updated_at=submitted,
    )
    session.add(row)
    session.flush()

    if row.is_valid:
        refresh_lead_after_valid_follow_up(session, lead, row.occurred_at, cfg)

    if row.next_follow_up_at is not None:
        schedule_follow_up_reminder(
            session,
            lead=lead,
            follow_up=row,
            next_follow_up_at=row.next_follow_up_at,
            settings=cfg,
        )

    session.flush()
    return row, lead


def list_follow_ups(
    session: Session,
    *,
    lead_id: uuid.UUID,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[SalesFollowUp], int]:
    """时间倒序分页。"""

    get_lead_or_404(session, lead_id)
    conditions = (SalesFollowUp.lead_id == lead_id, SalesFollowUp.deleted_at.is_(None))

    total = session.execute(select(func.count()).select_from(SalesFollowUp).where(*conditions)).scalar_one()
    stmt = (
        select(SalesFollowUp)
        .where(*conditions)
        .order_by(SalesFollowUp.occurred_at.desc(), SalesFollowUp.created_at.desc(), SalesFollowUp.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = list(session.execute(stmt).scalars())
    return rows, int(total)


def patch_follow_up(
    session: Session,
    *,
    follow_up_id: uuid.UUID,
    actor: Actor,
    payload: FollowUpPatchIn,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> SalesFollowUp:
    """修改跟进记录：仅创建人、创建后 24 小时内、只能改 content 与 result_tag。"""

    cfg = settings or get_settings()
    row = get_follow_up_or_404(session, follow_up_id)

    if row.created_by != actor.user_id:
        raise ApiError(403, "not_follow_up_creator", "只有跟进记录的创建人可以修改")

    moment = as_utc(now) if now is not None else clock.now()
    deadline = as_utc(row.created_at) + timedelta(hours=cfg.edit_window_hours)
    if moment > deadline:
        raise ApiError(
            422,
            "follow_up_edit_window_expired",
            f"跟进记录创建后 {cfg.edit_window_hours} 小时内才可修改，已过修改窗口",
        )

    if payload.occurred_at is not None and as_utc(payload.occurred_at) != as_utc(row.occurred_at):
        raise ApiError(422, "occurred_at_immutable", "occurred_at 不可修改")

    was_valid = row.is_valid
    if payload.content is not None:
        row.content = payload.content
    if payload.result_tag is not None:
        row.result_tag = payload.result_tag

    outcome = evaluate_follow_up_validity(
        follow_up_type=row.type,
        content=row.content,
        occurred_at=as_utc(row.occurred_at),
        submitted_at=as_utc(row.created_at),
        min_content_length=cfg.min_content_length,
        validity_window_hours=cfg.validity_window_hours,
    )
    row.is_valid = outcome.is_valid
    row.validity_reasons = list(outcome.reasons)
    row.revision = row.revision + 1
    row.updated_at = moment
    session.add(row)
    session.flush()

    if was_valid != row.is_valid:
        lead = get_lead_or_404(session, row.lead_id)
        if row.is_valid:
            refresh_lead_after_valid_follow_up(session, lead, as_utc(row.occurred_at), cfg)
        else:
            recompute_lead_follow_up_state(session, lead, cfg)

    return row


def void_follow_up(
    session: Session,
    *,
    follow_up_id: uuid.UUID,
    actor: Actor,
    reason: str,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> SalesFollowUp:
    """作废跟进记录（仅主管），留痕并重算线索状态。"""

    cfg = settings or get_settings()

    if not actor.is_supervisor:
        raise ApiError(403, "only_supervisor_can_void", "只有主管可以作废跟进记录")

    if not (reason or "").strip():
        raise ApiError(422, "void_reason_required", "作废必须填写原因")

    row = get_follow_up_or_404(session, follow_up_id)
    if row.voided_by is not None:
        raise ApiError(409, "follow_up_already_voided", "跟进记录已作废")

    moment = as_utc(now) if now is not None else clock.now()
    row.voided_by = actor.user_id
    row.voided_at = moment
    row.void_reason = reason.strip()
    row.revision = row.revision + 1
    row.updated_at = moment
    session.add(row)
    session.flush()

    lead = get_lead_or_404(session, row.lead_id)
    recompute_lead_follow_up_state(session, lead, cfg)
    return row
