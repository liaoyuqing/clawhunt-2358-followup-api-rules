"""FastAPI 应用入口。

- 统一错误渲染：业务异常 → {"error": {"code", "message"}} + 对应 HTTP 状态码；
- 健康检查 GET /healthz；
- OpenAPI 文档在 /docs。
"""

from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api.follow_ups import router as follow_ups_router
from .config import get_settings
from .db import create_db_engine
from .errors import ApiError


def create_app() -> FastAPI:
    """建应用。引擎在启动时按环境变量创建，不写死任何连接串。"""

    app = FastAPI(
        title="会员空间平台 · 跟进记录接口",
        version="1.0.0",
        description="业务员工作台 v1 的跟进记录表与接口（工单 S3-SALES-012）。",
    )

    settings = get_settings()
    app.state.engine = create_db_engine(settings.database_url, echo=settings.db_echo)

    app.include_router(follow_ups_router)

    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "sales-follow-ups", "version": app.version}

    @app.get("/api/sales/whoami")
    def whoami(request: Request) -> dict[str, str]:
        """调试用：回显请求头解析出的身份（不含任何密钥）。"""

        return {
            "user_id": request.headers.get("x-user-id", ""),
            "role": request.headers.get("x-user-role", ""),
        }

    return app


app = create_app()
