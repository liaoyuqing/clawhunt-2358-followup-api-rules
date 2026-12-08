"""业务表公共字段与可移植类型。

统一约定：id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at（软删除）。

可移植性说明（为什么不用 PG 专有类型直写）：
生产是 PostgreSQL 16，但为了能离线确定性复跑（SQLite 内存/临时文件，不依赖 PG），
这里用 SQLAlchemy 的通用类型 + `with_variant`：
- `Uuid(as_uuid=True)`：PG 上是 UUID，SQLite 上是 CHAR(32)；
- `JSON().with_variant(JSONB(), "postgresql")`：PG 上是 JSONB，SQLite 上是 TEXT；
- `UTCDateTime`：统一按 UTC 存储与取回，SQLite 不保存时区信息也不会丢掉 tz-aware 语义。

真正的建表语句仍以 Alembic 迁移（PG 专有）为准；这里的可移植类型只服务于 ORM 与离线测试。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, TypeDecorator, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


def utcnow() -> datetime:
    """带时区的当前时间（UTC）。所有时间字段统一用它，避免 naive datetime。"""

    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """时区安全的 DateTime：写入统一转 UTC，读出统一补成 UTC aware。

    SQLite 不保存时区，读回来的 datetime 是 naive 的；这里统一按 UTC 解释，
    保证「冻结时间 + 边界比较」在离线路径与 PG 上语义一致。
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: D401
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


#: 可移植 JSON 列类型：PG 用 JSONB，其它方言用通用 JSON。
JSONType = JSON().with_variant(JSONB(), "postgresql")


class UUIDPKMixin:
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)


class AuditMixin:
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, default=None)
