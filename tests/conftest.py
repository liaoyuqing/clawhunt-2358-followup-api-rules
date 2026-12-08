"""测试夹具（双后端）。

默认 **离线**：不设 SALES_TEST_DATABASE_URL / SALES_DATABASE_URL 时，自动用 SQLite
临时文件跑规则层 + 状态机 + API 全链路 + 鉴权矩阵，零外部依赖、可确定性复现。

设了 SALES_TEST_DATABASE_URL（postgresql+psycopg://...）时跑真实 PostgreSQL 16，
UUID / JSONB / 时区语义与生产一致，用于增强证据（scripts/run_all.py）。

关键顺序：必须先解析后端、把 SALES_DATABASE_URL 指向测试库，再导入 app.*，
否则 app.main 模块级 create_app() 会因空连接串报错。
"""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timezone


def _resolve_backend() -> tuple[str, str]:
    """返回 (backend, url)。未配置 PG 时回落到 SQLite 临时文件。"""

    url = os.environ.get("SALES_TEST_DATABASE_URL") or os.environ.get("SALES_DATABASE_URL") or ""
    if url.startswith("postgres"):
        return "postgres", url
    tmp_dir = tempfile.mkdtemp(prefix="clawhunt2358-offline-")
    return "sqlite", "sqlite+pysqlite:///" + os.path.join(tmp_dir, "offline.db")


BACKEND, _URL = _resolve_backend()
# 在任何 app.* 导入之前把连接串定死，供 app.main 模块级 create_app() 使用。
os.environ["SALES_DATABASE_URL"] = _URL
os.environ["SALES_TEST_DATABASE_URL"] = _URL
# 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认）。测试夹具在这里显式降级为 dev，
# 只为了免密钥跑用例；这不代表生产默认，生产部署必须保持 production + 注入密钥。
os.environ.setdefault("FOLLOWUP_AUTH_MODE", "dev")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import Base, create_db_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import POOL_PRIVATE, POOL_PUBLIC, SalesLead  # noqa: E402


@pytest.fixture(scope="session")
def backend() -> str:
    return BACKEND


@pytest.fixture(scope="session")
def engine():
    eng = create_db_engine(_URL, echo=False)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def _clean_tables(engine, backend):
    """每个测试前后清空业务表，保证用例互不影响（按方言选清表语句）。"""

    with engine.begin() as conn:
        if backend == "postgres":
            conn.execute(
                text("truncate table sales_follow_ups, sales_leads, sales_notification_outbox restart identity cascade")
            )
        else:
            for table in ("sales_follow_ups", "sales_leads", "sales_notification_outbox"):
                conn.execute(text(f"delete from {table}"))
    yield


@pytest.fixture()
def session(engine) -> Session:
    from sqlalchemy.orm import sessionmaker

    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    s = factory()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture()
def client(engine) -> TestClient:
    app = create_app()
    app.state.engine = engine
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def org_ids() -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.uuid4(), uuid.uuid4()


def make_lead(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    owner_id: uuid.UUID | None,
    pool_status: str = POOL_PRIVATE,
    name: str = "虚构示例会员企业",
    last_follow_up_at: datetime | None = None,
) -> SalesLead:
    """造一条虚构线索（不使用任何真实企业或个人信息）。"""

    lead = SalesLead(
        name=name,
        owner_id=owner_id,
        pool_status=pool_status,
        last_follow_up_at=last_follow_up_at,
        org_id=org_id,
        site_id=site_id,
        created_by=owner_id or uuid.uuid4(),
    )
    session.add(lead)
    session.commit()
    session.refresh(lead)
    return lead


def headers(user_id: uuid.UUID, role: str = "sales_rep") -> dict[str, str]:
    """dev 模式的裸身份头。测试里不出现任何密钥。"""

    return {"X-User-Id": str(user_id), "X-User-Role": role}


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


NOW = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
