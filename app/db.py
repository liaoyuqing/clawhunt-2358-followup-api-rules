"""数据库引擎与会话工厂。"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """所有 ORM 模型的基类（Alembic 的 autogenerate 也用它）。"""


def create_db_engine(url: str, *, echo: bool = False) -> Engine:
    """按连接串建引擎；连接串来自环境变量，不落盘。"""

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
# 请求级会话：每个请求一个事务，接口里显式 commit，异常由依赖回滚。
from fastapi import Request  # noqa: E402  (放在 Base 定义之后便于单文件阅读)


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
