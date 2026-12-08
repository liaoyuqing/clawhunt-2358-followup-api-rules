"""通知桩：提醒的排期与「投递」。

通知模块属于其它工单，本单不引第三方 SDK、不发外网：
- 排期：创建跟进时若填了 next_follow_up_at，就往 sales_notification_outbox 写一条待投递提醒，
  due_at = next_follow_up_at 提前 30 分钟；
- 投递：deliver_due_reminders() 是本地桩，把到期且未发的记录标记为已发，并返回「已投递」的通知内容。
真实通知模块接进来时，替换 deliver_due_reminders 的实现即可，对接点见 README。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import KIND_FOLLOW_UP_REMINDER, SalesFollowUp, SalesLead, SalesNotificationOutbox


def schedule_follow_up_reminder(
    session: Session,
    *,
    lead: SalesLead,
    follow_up: SalesFollowUp,
    next_follow_up_at: datetime,
    settings: Settings,
) -> SalesNotificationOutbox:
    """排期一条「下次跟进提醒」。"""

    due_at = next_follow_up_at - timedelta(minutes=settings.reminder_lead_minutes)
    outbox = SalesNotificationOutbox(
        org_id=follow_up.org_id,
        site_id=follow_up.site_id,
        created_by=follow_up.created_by,
        kind=KIND_FOLLOW_UP_REMINDER,
        target_user_id=lead.owner_id,
        lead_id=lead.id,
        follow_up_id=follow_up.id,
        due_at=due_at,
        payload={
            "title": "跟进提醒",
            "lead_name": lead.name,
            "occurred_at": follow_up.occurred_at.isoformat(),
            "next_follow_up_at": next_follow_up_at.isoformat(),
        },
    )
    session.add(outbox)
    session.flush()
    return outbox


def deliver_due_reminders(session: Session, *, now: datetime, limit: int = 100) -> list[dict[str, Any]]:
    """本地投递桩：把到期的提醒标记为已发，并返回通知内容。"""

    stmt = (
        select(SalesNotificationOutbox)
        .where(
            SalesNotificationOutbox.kind == KIND_FOLLOW_UP_REMINDER,
            SalesNotificationOutbox.sent_at.is_(None),
            SalesNotificationOutbox.due_at <= now,
            SalesNotificationOutbox.deleted_at.is_(None),
        )
        .order_by(SalesNotificationOutbox.due_at.asc())
        .limit(limit)
    )
    delivered: list[dict[str, Any]] = []
    for row in session.execute(stmt).scalars():
        row.sent_at = now
        session.add(row)
        delivered.append(
            {
                "id": str(row.id),
                "kind": row.kind,
                "target_user_id": str(row.target_user_id) if row.target_user_id else None,
                "due_at": row.due_at.isoformat(),
                "payload": dict(row.payload),
            }
        )
    return delivered


def pending_reminder_count(session: Session, follow_up_id: uuid.UUID) -> int:
    stmt = select(SalesNotificationOutbox.id).where(
        SalesNotificationOutbox.follow_up_id == follow_up_id,
        SalesNotificationOutbox.sent_at.is_(None),
        SalesNotificationOutbox.deleted_at.is_(None),
    )
    return len(session.execute(stmt).scalars().all())
