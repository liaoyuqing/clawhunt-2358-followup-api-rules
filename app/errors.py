"""统一的业务错误：状态码 + 错误码 + 面向用户的中文说明。"""

from __future__ import annotations


class ApiError(Exception):
    """业务异常。接口层把它渲染成 {"error": {"code", "message"}}。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
