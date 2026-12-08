"""一键建库建表 + 演示数据（脚本入口）。

用法（口令只放环境变量）：
    python -m app.bootstrap --demo

表结构来自 Alembic 迁移（本模块只负责在测试库里创建 schema 与演示数据），
详见 README「准备测试库」。
"""

from __future__ import annotations

import argparse
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from .db import Base, create_db_engine, session_scope
from .models import POOL_PRIVATE, POOL_PUBLIC, SalesFollowUp, SalesLead


def create_schema(engine) -> None:
    """按 Base.metadata 建表（幂等）。生产环境请用 alembic upgrade head。"""

    Base.metadata.create_all(engine)


def seed_demo(session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """造两个虚构线索：一个是私海已领取，一个是公海未领取。"""

    now = datetime.now(timezone.utc)
    org_id = uuid.uuid4()
    site_id = uuid.uuid4()
    owner_id = uuid.uuid4()

    private_lead = SalesLead(
        name="虚构示例甲会员企业",
        owner_id=owner_id,
        pool_status=POOL_PRIVATE,
        org_id=org_id,
        site_id=site_id,
        created_by=owner_id,
    )
    public_lead = SalesLead(
        name="虚构示例乙会员企业",
        owner_id=None,
        pool_status=POOL_PUBLIC,
        org_id=org_id,
        site_id=site_id,
        created_by=owner_id,
    )
    session.add_all([private_lead, public_lead])
    session.flush()
    return private_lead.id, public_lead.id, owner_id


def main() -> int:
    parser = argparse.ArgumentParser(description="建表并造演示数据")
    parser.add_argument("--demo", action="store_true", help="造两条虚构线索")
    args = parser.parse_args()

    settings_env = None
    from .config import get_settings

    settings_env = get_settings()
    if not settings_env.database_url:
        print("缺少环境变量 SALES_DATABASE_URL")
        return 2

    engine = create_db_engine(settings_env.database_url, echo=settings_env.db_echo)
    create_schema(engine)
    print("schema 就绪")

    if args.demo:
        with session_scope(engine) as session:
            private_id, public_id, owner_id = seed_demo(session)
            print("私海线索:", private_id)
            print("公海线索:", public_id)
            print("负责人:", owner_id)

    with engine.connect() as conn:
        rows = conn.execute(
            text("select table_name from information_schema.tables where table_schema='public' and table_name like 'sales_%' order by table_name")
        ).scalars().all()
        print("sales_* 表:", ", ".join(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
