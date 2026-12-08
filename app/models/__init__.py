"""把所有模型登记到 Base.metadata（否则 Alembic 建表时看不到）。"""

from __future__ import annotations

from .base import AuditMixin, UUIDPKMixin, utcnow
from .follow_up import SalesFollowUp
from .lead import POOL_PRIVATE, POOL_PUBLIC, SalesLead
from .outbox import KIND_FOLLOW_UP_REMINDER, SalesNotificationOutbox

__all__ = [
    "AuditMixin",
    "UUIDPKMixin",
    "utcnow",
    "SalesFollowUp",
    "SalesLead",
    "POOL_PRIVATE",
    "POOL_PUBLIC",
    "SalesNotificationOutbox",
    "KIND_FOLLOW_UP_REMINDER",
]
