"""生产模式鉴权：HMAC-SHA256 签名头 + 时间戳防重放。

问题背景：dev 模式的裸身份头（X-User-Id / X-User-Role）由客户端自己填写，
任何人把 X-User-Role 写成 supervisor 就能作废别人的跟进记录。

生产模式（FOLLOWUP_AUTH_MODE=production）要求三个头同时存在且校验通过：
- X-User-Id       操作人 UUID
- X-User-Role     sales_rep / supervisor
- X-User-Timestamp 请求时间戳（unix 秒，字符串）
- X-Iam-Signature HMAC-SHA256(secret, "<user_id>\\n<role>\\n<timestamp>") 的十六进制

签名由可信网关用共享密钥签发，客户端拿不到密钥，因此无法自封主管。
时间戳与服务器时间相差超过 FOLLOWUP_AUTH_SKEW_SECONDS（默认 300 秒）即拒绝，防重放。
"""

from __future__ import annotations

import hashlib
import hmac
import time

SIG_HEADER = "X-Iam-Signature"
TS_HEADER = "X-User-Timestamp"


def canonical_payload(user_id: str, role: str, timestamp: str) -> str:
    """签名原文：三个字段用换行拼起来，顺序固定。"""

    return f"{user_id}\n{role}\n{timestamp}"


def compute_signature(secret: str, user_id: str, role: str, timestamp: str) -> str:
    """用共享密钥算 HMAC-SHA256 十六进制签名。"""

    payload = canonical_payload(user_id, role, timestamp).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_headers(secret: str, user_id: str, role: str, timestamp: int | None = None) -> dict[str, str]:
    """给测试与联调脚本用：生成一整套已签名的身份头。"""

    ts = str(int(time.time()) if timestamp is None else int(timestamp))
    signature = compute_signature(secret, user_id, role, ts)
    return {
        "X-User-Id": user_id,
        "X-User-Role": role,
        "X-User-Timestamp": ts,
        SIG_HEADER: signature,
    }
