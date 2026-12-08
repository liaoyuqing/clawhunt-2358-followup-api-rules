"""接口依赖：当前操作人。

鉴权在本单里做成「请求头注入身份」的最小可替换实现：
- X-User-Id：操作人 UUID；
- X-User-Role：角色，取 sales_rep / supervisor。

真实平台接入时把这两个头换成平台自己的会话解析即可，对接点见 README。
"""

from __future__ import annotations

import uuid

from fastapi import Header

from ..errors import ApiError
from ..services.follow_ups import Actor

ROLE_SALES_REP = "sales_rep"
ROLE_SUPERVISOR = "supervisor"
ROLES = (ROLE_SALES_REP, ROLE_SUPERVISOR)


def get_actor(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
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
    return Actor(user_id=user_id, role=role)
