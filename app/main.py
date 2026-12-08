"""FastAPI 应用入口。

- 启动期做鉴权配置自检：生产模式缺密钥直接抛错，不允许「裸头自称主管」上线；
- 统一错误渲染：业务异常 → {"error": {"code", "message"}} + 对应 HTTP 状态码；
- 健康检查 GET /healthz；
- OpenAPI 文档在 /docs。
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api.follow_ups import router as follow_ups_router
from .config import get_settings, validate_auth_config
from .db import create_db_engine
from .errors import ApiError


def create_app() -> FastAPI:
    """建应用。引擎与鉴权配置在启动时按环境变量校验，不写死任何连接串或密钥。"""

    settings = get_settings()
    validate_auth_config(settings)  # 生产模式缺 FOLLOWUP_AUTH_SECRET 会在这里抛 RuntimeError

    app = FastAPI(
        title="会员空间平台 · 跟进记录接口",
        version="1.0.0",
        description="业务员工作台 v1 的跟进记录表与接口（工单 S3-SALES-012）。",
    )

    app.state.engine = create_db_engine(settings.database_url, echo=settings.db_echo)
    app.state.settings = settings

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
            "auth_mode": settings.auth_mode,
        }

    return app


app = create_app()
