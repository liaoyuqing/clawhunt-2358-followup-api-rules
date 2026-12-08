"""运行期配置。

约定：配置与密钥只从环境变量读取，代码里不写死任何连接串或口令。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

AUTH_MODE_DEV = "dev"
AUTH_MODE_PRODUCTION = "production"
AUTH_MODES = (AUTH_MODE_DEV, AUTH_MODE_PRODUCTION)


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
    # 鉴权模式：**默认 production（安全默认）**——直接起服务必须带签名密钥，否则启动即报错，
    # 避免「裸头自称主管」被当成出厂默认。dev 仅用于本机联调与自动化测试夹具，
    # 必须由调用方（tests/conftest.py、scripts/run_offline.py、scripts/run_all.py）显式设置。
    auth_mode: str
    auth_secret: str | None
    auth_timestamp_skew_seconds: int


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
        auth_mode=(_env("FOLLOWUP_AUTH_MODE", AUTH_MODE_PRODUCTION) or AUTH_MODE_PRODUCTION).lower(),
        auth_secret=_env("FOLLOWUP_AUTH_SECRET"),
        auth_timestamp_skew_seconds=_env_int("FOLLOWUP_AUTH_SKEW_SECONDS", 300),
    )


def get_settings() -> Settings:
    """每次都重新读取环境变量，避免测试里改完变量拿到旧值。"""

    return load_settings()


def validate_auth_config(settings: Settings) -> None:
    """启动期鉴权自检：生产模式缺密钥直接拒绝启动，避免「裸头自称主管」漏洞。"""

    if settings.auth_mode not in AUTH_MODES:
        raise RuntimeError(
            "FOLLOWUP_AUTH_MODE 只能是 " + " 或 ".join(AUTH_MODES) + f"（当前 {settings.auth_mode!r}）"
        )
    if settings.auth_mode == AUTH_MODE_PRODUCTION:
        if not settings.auth_secret:
            raise RuntimeError(
                "FOLLOWUP_AUTH_MODE=production 必须设置 FOLLOWUP_AUTH_SECRET（HMAC 签名密钥），"
                "否则任何人都能伪造主管身份，拒绝启动。"
            )
        if len(settings.auth_secret) < 16:
            raise RuntimeError("FOLLOWUP_AUTH_SECRET 太短（至少 16 字符），生产模式拒绝使用弱密钥。")
