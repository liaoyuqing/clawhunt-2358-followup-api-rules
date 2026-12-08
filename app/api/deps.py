"""接口依赖：当前操作人（含生产模式鉴权）。

两种模式（由环境变量 FOLLOWUP_AUTH_MODE 决定）：

- dev（默认）：直接信任请求头注入的身份，仅用于本机联调与自动化测试。
  X-User-Id / X-User-Role 缺失或非法仍会报 401/400，但**不做签名校验**。
- production：必须提供 X-User-Timestamp + X-Iam-Signature，
  服务端用 FOLLOWUP_AUTH_SECRET 做 HMAC-SHA256 校验并检查时间戳防重放。
  裸头（无签名）→ 401，签名不对 → 401，时间戳过期 → 401。

这样「把 X-User-Role 改成 supervisor 就作废别人记录」的越权在 production 下不成立：
角色也被写进签名原文，没有密钥就无法伪造主管角色。
"""

from __future__ import annotations

import time
import uuid

from fastapi import Header

from ..config import AUTH_MODE_PRODUCTION, get_settings
from ..errors import ApiError
from ..security import SIG_HEADER, TS_HEADER, compute_signature
from ..services.follow_ups import Actor

ROLE_SALES_REP = "sales_rep"
ROLE_SUPERVISOR = "supervisor"
ROLES = (ROLE_SALES_REP, ROLE_SUPERVISOR)


def _verify_signature(*, user_id_raw: str, role: str, timestamp_raw: str | None, signature: str | None, signing_key: str, skew_seconds: int) -> None:
    if not timestamp_raw or not signature:
        raise ApiError(401, "missing_signature", "生产模式要求 X-User-Timestamp 与 X-Iam-Signature")
    try:
        ts = int(timestamp_raw)
    except ValueError:
        raise ApiError(401, "invalid_timestamp", "X-User-Timestamp 必须是 unix 秒整数")
    now_ts = int(time.time())
    if abs(now_ts - ts) > skew_seconds:
        raise ApiError(401, "signature_expired", "请求时间戳超出允许窗口，疑似重放")
    expected = compute_signature(signing_key, user_id_raw, role, str(ts))
    if not hmac_compare(expected, signature):
        raise ApiError(401, "invalid_signature", "身份签名校验失败")


def hmac_compare(a: str, b: str) -> bool:
    import hmac

    return hmac.compare_digest(a, b)


def get_actor(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_user_timestamp: str | None = Header(default=None, alias=TS_HEADER),
    x_iam_signature: str | None = Header(default=None, alias=SIG_HEADER),
) -> Actor:
    if not x_user_id:
        raise ApiError(401, "missing_user_identity", "缺少身份头 X-User-Id")
    try:
        user_id = uuid.UUID(x_user_id)
    except ValueError:
        raise ApiError(400, "invalid_user_identity", "X-User-Id 必须是 UUID")
    role = (x_user_role or ROLE_SALES_REP).strip()
    if role not in ROLES:
        raise ApiError(400, "invalid_user_role", "X-User-Role 必须是 sales_rep 或 supervisor")

    settings = get_settings()
    if settings.auth_mode == AUTH_MODE_PRODUCTION:
        signing_key = settings.auth_secret or ""
        _verify_signature(
            user_id_raw=x_user_id,
            role=role,
            timestamp_raw=x_user_timestamp,
            signature=x_iam_signature,
            signing_key=signing_key,
            skew_seconds=settings.auth_timestamp_skew_seconds,
        )
    return Actor(user_id=user_id, role=role)
