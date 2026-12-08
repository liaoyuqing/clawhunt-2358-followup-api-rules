"""运行期配置。

约定：配置与密钥只从环境变量读取，代码里不写死任何连接串或口令。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """全部业务阈值都可用环境变量覆盖，默认值与工单需求一致。"""

    database_url: str
    admin_database_url: str
    db_echo: bool
    recycle_days: int
    reminder_lead_minutes: int
    edit_window_hours: int
    validity_window_hours: int
    min_content_length: int
    max_attachments: int
    storage_base_url: str
    storage_presign_expires_seconds: int


def load_settings() -> Settings:
    return Settings(
        database_url=_env("SALES_DATABASE_URL", "") or "",
        admin_database_url=_env("SALES_ADMIN_DATABASE_URL", "") or "",
        db_echo=(_env("SALES_DB_ECHO", "0") == "1"),
        recycle_days=_env_int("SALES_RECYCLE_DAYS", 7),
        reminder_lead_minutes=_env_int("SALES_REMINDER_LEAD_MINUTES", 30),
        edit_window_hours=_env_int("SALES_FOLLOW_UP_EDIT_WINDOW_HOURS", 24),
        validity_window_hours=_env_int("SALES_FOLLOW_UP_VALIDITY_WINDOW_HOURS", 48),
        min_content_length=_env_int("SALES_FOLLOW_UP_MIN_CONTENT_LENGTH", 10),
        max_attachments=_env_int("SALES_FOLLOW_UP_MAX_ATTACHMENTS", 9),
        storage_base_url=_env("SALES_STORAGE_BASE_URL", "https://storage-stub.invalid") or "",
        storage_presign_expires_seconds=_env_int("SALES_STORAGE_PRESIGN_EXPIRES_SECONDS", 900),
    )


def get_settings() -> Settings:
    """每次都重新读取环境变量，避免测试里改完变量拿到旧值。"""

    return load_settings()
