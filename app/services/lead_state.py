"""线索跟进状态的重算。

两种语义要分清：
- 新增有效跟进时：last_follow_up_at 取「本次 occurred_at」与「原值」中的较大者（只增不减），
  并据此重置 7 天回收计时；
- 作废后：重新计算，last_follow_up_at 允许回退到上一条有效跟进的时间，或没有有效跟随时为空。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import SalesFollowUp, SalesLead


def _recycle_at(last_follow_up_at: datetime | None, settings: Settings) -> datetime | None:
    if last_follow_up_at is None:
        return None
    return last_follow_up_at + timedelta(days=settings.recycle_days)


def refresh_lead_after_valid_follow_up(session: Session, lead: SalesLead, occurred_at: datetime, settings: Settings) -> None:
    """有效跟进刷新线索：只增不减，并重置回收计时。"""

    current = lead.last_follow_up_at
    new_value = occurred_at if current is None else max(current, occurred_at)
    lead.last_follow_up_at = new_value
    lead.recycle_at = _recycle_at(new_value, settings)
    session.add(lead)


def recompute_lead_follow_up_state(session: Session, lead: SalesLead, settings: Settings) -> None:
    """作废后重算线索状态：取剩余有效跟进里最新的 occurred_at，没有则置空。"""

    stmt = select(SalesFollowUp.occurred_at).where(
        SalesFollowUp.lead_id == lead.id,
        SalesFollowUp.deleted_at.is_(None),
        SalesFollowUp.voided_by.is_(None),
        SalesFollowUp.is_valid.is_(True),
    )
    rows = session.execute(stmt).scalars().all()
    latest = max(rows) if rows else None
    lead.last_follow_up_at = latest
    lead.recycle_at = _recycle_at(latest, settings)
    session.add(lead)
