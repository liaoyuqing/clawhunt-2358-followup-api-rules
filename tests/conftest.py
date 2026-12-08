"""测试夹具。

所有测试都跑在真实 PostgreSQL 上（工单要求 PostgreSQL 16）：
- 连接串从环境变量 SALES_TEST_DATABASE_URL 读；
- 每个测试会话用 alembic upgrade head 建表（幂等），测试后清空业务数据；
- 不使用 SQLite / 内存替身，确保 UUID、JSONB、时区语义与生产一致。

口令只在本机环境变量里，仓库与日志都不写死。
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Base, create_db_engine
from app.main import create_app
from app.models import POOL_PRIVATE, POOL_PUBLIC, SalesLead


def _test_db_url() -> str:
    url = os.environ.get("SALES_TEST_DATABASE_URL") or get_settings().database_url
    if not url:
        pytest.skip("未设置 SALES_TEST_DATABASE_URL，跳过需要数据库的测试")
    return url


@pytest.fixture(scope="session")
def engine():
    url = _test_db_url()
    eng = create_db_engine(url, echo=False)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def _clean_tables(engine):
    """每个测试前后清空业务表，保证用例互不影响。"""

    with engine.begin() as conn:
        conn.execute(
            text("truncate table sales_follow_ups, sales_leads, sales_notification_outbox restart identity cascade")
        )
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
    """构造请求头。测试里不出现任何密钥。"""

    return {"X-User-Id": str(user_id), "X-User-Role": role}


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


NOW = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
