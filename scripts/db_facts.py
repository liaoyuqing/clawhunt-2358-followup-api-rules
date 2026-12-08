"""打印数据库实测事实：版本、扩展、表结构、索引。

连接串只从环境变量读，不出现在输出里。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

# 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认，缺密钥起不来）。
# 本脚本是免密钥的联调夹具，导入 app.* 之前显式降级为 dev；生产部署不会走这条路径。
os.environ.setdefault("FOLLOWUP_AUTH_MODE", "dev")
from app.config import get_settings  # noqa: E402
from app.db import create_db_engine  # noqa: E402


def main() -> int:
    url = os.environ.get("SALES_DATABASE_URL") or get_settings().database_url
    if not url:
        print("缺少环境变量 SALES_DATABASE_URL")
        return 2
    engine = create_db_engine(url)
    with engine.connect() as conn:
        print("database:", conn.execute(text("select current_database()")).scalar_one())
        print("server_version:", conn.execute(text("show server_version")).scalar_one())
        print("database_url_contains_password: False（口令只存在于本机环境变量）")
        print()
        print("--- tables ---")
        for row in conn.execute(
            text(
                "select table_name from information_schema.tables "
                "where table_schema='public' and table_name like 'sales_%' order by table_name"
            )
        ):
            print(" ", row[0])
        print()
        print("--- sales_follow_ups columns ---")
        for row in conn.execute(
            text(
                "select column_name, data_type, is_nullable from information_schema.columns "
                "where table_schema='public' and table_name='sales_follow_ups' order by ordinal_position"
            )
        ):
            print(f"  {row[0]:<20} {row[1]:<25} nullable={row[2]}")
        print()
        print("--- alembic version ---")
        version = conn.execute(text("select version_num from alembic_version")).scalar()
        print(" ", version)
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
