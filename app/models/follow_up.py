"""跟进记录表 sales_follow_ups。"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import AuditMixin, UUIDPKMixin
from ..db import Base


class SalesFollowUp(UUIDPKMixin, AuditMixin, Base):
    """一条跟进记录。

    is_valid 由服务层的有效性判定写入，判定依据：类型不是系统记录、内容不少于 10 字、
    occurred_at 不早于提交时间 48 小时且不晚于提交时间。
    """

    __tablename__ = "sales_follow_ups"

    lead_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_tag: Mapped[str | None] = mapped_column(String(16), nullable=True)
    next_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attachments: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list, nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    validity_reasons: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    voided_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
