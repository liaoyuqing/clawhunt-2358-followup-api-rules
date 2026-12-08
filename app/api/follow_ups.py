"""跟进记录路由。

POST   /api/sales/leads/{id}/follow-ups      新增跟进
GET    /api/sales/leads/{id}/follow-ups      时间倒序分页
PATCH  /api/sales/follow-ups/{fid}            仅创建人、24 小时内改 content 与 result_tag
POST   /api/sales/follow-ups/{fid}/void      仅主管作废并留痕
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import clock
from ..db import get_db_session
from ..schemas import (
    FollowUpCreateIn,
    FollowUpOut,
    FollowUpPageOut,
    FollowUpPatchIn,
    FollowUpVoidIn,
    LeadFollowUpStateOut,
)
from ..services.follow_ups import (
    Actor,
    create_follow_up,
    get_lead_or_404,
    list_follow_ups,
    patch_follow_up,
    void_follow_up,
)
from .deps import get_actor

router = APIRouter(prefix="/api/sales", tags=["sales-follow-ups"])


def _to_out(row) -> FollowUpOut:
    return FollowUpOut(
        id=row.id,
        lead_id=row.lead_id,
        type=row.type,
        occurred_at=row.occurred_at,
        content=row.content,
        contact_person=row.contact_person,
        result_tag=row.result_tag,
        next_follow_up_at=row.next_follow_up_at,
        attachments=list(row.attachments or []),
        is_valid=row.is_valid,
        validity_reasons=list(row.validity_reasons or []),
        voided_by=row.voided_by,
        voided_at=row.voided_at,
        void_reason=row.void_reason,
        created_at=row.created_at,
        created_by=row.created_by,
        updated_at=row.updated_at,
        revision=row.revision,
    )


@router.post("/leads/{lead_id}/follow-ups", response_model=FollowUpOut, status_code=201)
def post_follow_up(
    lead_id: uuid.UUID,
    payload: FollowUpCreateIn,
    session: Session = Depends(get_db_session),
    actor: Actor = Depends(get_actor),
) -> FollowUpOut:
    """新增跟进记录。公海线索返回 409。"""

    row, _lead = create_follow_up(
        session,
        lead_id=lead_id,
        actor=actor,
        payload=payload,
        submitted_at=clock.now(),
    )
    session.commit()
    return _to_out(row)


@router.get("/leads/{lead_id}/follow-ups", response_model=FollowUpPageOut)
def get_follow_ups(
    lead_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
    actor: Actor = Depends(get_actor),
) -> FollowUpPageOut:
    """按 occurred_at 倒序分页返回线索的跟进记录。"""

    rows, total = list_follow_ups(session, lead_id=lead_id, limit=limit, offset=offset)
    session.commit()
    return FollowUpPageOut(items=[_to_out(r) for r in rows], total=total, limit=limit, offset=offset)


@router.patch("/follow-ups/{follow_up_id}", response_model=FollowUpOut)
def patch_follow_up_endpoint(
    follow_up_id: uuid.UUID,
    payload: FollowUpPatchIn,
    session: Session = Depends(get_db_session),
    actor: Actor = Depends(get_actor),
) -> FollowUpOut:
    """修改跟进记录（仅创建人、24 小时内、occurred_at 不可改）。"""

    row = patch_follow_up(
        session,
        follow_up_id=follow_up_id,
        actor=actor,
        payload=payload,
        now=clock.now(),
    )
    session.commit()
    return _to_out(row)


@router.post("/follow-ups/{follow_up_id}/void", response_model=FollowUpOut)
def post_void_follow_up(
    follow_up_id: uuid.UUID,
    payload: FollowUpVoidIn,
    session: Session = Depends(get_db_session),
    actor: Actor = Depends(get_actor),
) -> FollowUpOut:
    """作废跟进记录（仅主管），作废后重算线索的 last_follow_up_at。"""

    row = void_follow_up(
        session,
        follow_up_id=follow_up_id,
        actor=actor,
        reason=payload.reason,
        now=clock.now(),
    )
    session.commit()
    return _to_out(row)


@router.get("/leads/{lead_id}/follow-up-state", response_model=LeadFollowUpStateOut)
def get_lead_follow_up_state(
    lead_id: uuid.UUID,
    session: Session = Depends(get_db_session),
    actor: Actor = Depends(get_actor),
) -> LeadFollowUpStateOut:
    """线索的跟进状态回执：便于客户端断言 last_follow_up_at 与回收计时。"""

    from sqlalchemy import func, select

    from ..models import SalesFollowUp

    lead = get_lead_or_404(session, lead_id)
    stmt = select(func.count()).select_from(SalesFollowUp).where(
        SalesFollowUp.lead_id == lead_id,
        SalesFollowUp.deleted_at.is_(None),
        SalesFollowUp.voided_by.is_(None),
        SalesFollowUp.is_valid.is_(True),
    )
    count = int(session.execute(stmt).scalar_one())
    session.commit()
    return LeadFollowUpStateOut(
        lead_id=lead.id,
        last_follow_up_at=lead.last_follow_up_at,
        recycle_at=lead.recycle_at,
        valid_follow_up_count=count,
    )
