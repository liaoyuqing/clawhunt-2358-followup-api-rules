"""通知发件箱（提醒投递用的桩）。

通知模块在别的工单里，本单只写发件箱表并提供一个本地投递器（不发外网、不引第三方 SDK）。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import AuditMixin, UUIDPKMixin
from ..db import Base

KIND_FOLLOW_UP_REMINDER = "follow_up_reminder"


class SalesNotificationOutbox(UUIDPKMixin, AuditMixin, Base):
    """待投递的通知。due_at = next_follow_up_at 提前 30 分钟。"""

    __tablename__ = "sales_notification_outbox"

    kind: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    follow_up_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    payload: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
