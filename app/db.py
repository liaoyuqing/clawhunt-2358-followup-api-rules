"""数据库引擎与会话工厂。

生产与集成证据用 PostgreSQL 16；离线确定性复跑用 SQLite（临时文件），
两者共用同一套可移植 ORM 类型（见 app/models/base.py）。
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """所有 ORM 模型的基类（Alembic 的 autogenerate 也用它）。"""


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    """按连接串建引擎。

    - 连接串来自环境变量，不落盘；
    - SQLite（离线复跑）额外关掉线程检查，方便 TestClient 在同一进程里多连接读写。
    """

    if url.startswith("sqlite"):
        return create_engine(
            url,
            echo=echo,
            future=True,
            connect_args={"check_same_thread": False},
        )
    return create_engine(url, echo=echo, pool_pre_ping=True, future=True)


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    eng = engine if engine is not None else create_db_engine(require_url())
    return sessionmaker(bind=eng, autoflush=False, expire_on_commit=False, future=True)


def require_url() -> str:
    from .config import get_settings

    url = get_settings().database_url
    if not url:
        raise RuntimeError("缺少环境变量 SALES_DATABASE_URL（见 README「准备测试库」）")
    return url


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    """脚本用的事务上下文：正常结束提交，异常回滚。"""

    factory = get_session_factory(engine)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ── FastAPI 依赖 ──────────────────────────────────────────────────────────
from fastapi import Request  # noqa: E402


def get_db_session(request: Request) -> Iterator[Session]:
    """FastAPI 依赖：从 app.state.engine 取引擎，开一个请求级会话。"""

    engine: Engine = request.app.state.engine
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
