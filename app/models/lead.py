"""线索表（本单自带的最小实现，对接点见 README）。

跟进记录依赖线索的三个属性：负责人 owner_id、公海/私海标记 pool_status、
最近有效跟进时间 last_follow_up_at。本单只读这四个字段的写入结果，
不对线索本身的业务规则负责。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import AuditMixin, UUIDPKMixin
from ..db import Base

POOL_PRIVATE = "private"
POOL_PUBLIC = "public"


class SalesLead(UUIDPKMixin, AuditMixin, Base):
    """线索（最小字段集）。"""

    __tablename__ = "sales_leads"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    pool_status: Mapped[str] = mapped_column(String(16), nullable=False, default=POOL_PRIVATE)
    last_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recycle_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
