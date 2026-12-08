"""鉴权模式矩阵实测：真实启动应用、真实请求，记录实际状态码与错误码。

产出 docs/checks/auth-modes.log（机器可读）。全部离线（SQLite 临时文件），不连 PostgreSQL。

用法：
    python scripts/auth_probe.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

SIGNING_KEY = "probe-only-secret-0123456789abcdef"
BASE = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
CONTENT = "这是一条足够长的跟进内容描述"


def _offline_url() -> str:
    tmp = tempfile.mkdtemp(prefix="clawhunt2358-authprobe-")
    return "sqlite+pysqlite:///" + os.path.join(tmp, "probe.db")


def main() -> int:
    os.environ.pop("SALES_TEST_DATABASE_URL", None)
    os.environ["SALES_DATABASE_URL"] = _offline_url()
    # 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认）。导入 app.* 之前先显式降级为 dev，
    # 否则模块级 create_app() 会因缺密钥直接抛 RuntimeError。下面每个场景再按需切模式。
    os.environ["FOLLOWUP_AUTH_MODE"] = "dev"
    os.environ.pop("FOLLOWUP_AUTH_SECRET", None)

    from fastapi.testclient import TestClient

    from app.db import Base, create_db_engine, session_scope
    from app.main import create_app
    from app.models import POOL_PRIVATE, SalesLead
    from app.security import SIG_HEADER, TS_HEADER, sign_headers

    engine = create_db_engine(os.environ["SALES_DATABASE_URL"])
    Base.metadata.create_all(engine)

    owner = uuid.uuid4()
    supervisor = uuid.uuid4()

    def new_lead() -> uuid.UUID:
        with session_scope(engine) as s:
            lead = SalesLead(
                name="虚构示例会员企业",
                owner_id=owner,
                pool_status=POOL_PRIVATE,
                org_id=uuid.uuid4(),
                site_id=uuid.uuid4(),
                created_by=owner,
            )
            s.add(lead)
            s.flush()
            return lead.id

    rows: list[dict[str, object]] = []

    def record(mode: str, scenario: str, expect_status: int, expect_code: str, resp, extra: str = "") -> None:
        try:
            body = resp.json()
        except Exception:
            body = {}
        code = (body.get("error") or {}).get("code", "-")
        matched = resp.status_code == expect_status and (expect_code == "" or code == expect_code)
        expect = f"HTTP {expect_status}" + (f"; error.code={expect_code}" if expect_code else "")
        rows.append(
            {
                "mode": mode,
                "scenario": scenario,
                "expect": expect,
                "observed": f"HTTP {resp.status_code}; error.code={code}" + (f"; {extra}" if extra else ""),
                "matched": matched,
            }
        )

    # ── dev 模式：裸头可用 ────────────────────────────────────────────
    os.environ["FOLLOWUP_AUTH_MODE"] = "dev"
    os.environ.pop("FOLLOWUP_AUTH_SECRET", None)
    app = create_app()
    app.state.engine = engine
    with TestClient(app) as client:
        lead_id = new_lead()
        r = client.get(
            f"/api/sales/leads/{lead_id}/follow-ups",
            headers={"X-User-Id": str(owner), "X-User-Role": "sales_rep"},
        )
        record("dev", "裸身份头（sales_rep）读取列表", 200, "", r)
        r = client.get("/api/sales/leads/00000000-0000-0000-0000-000000000000/follow-ups")
        record("dev", "完全不带身份头", 401, "missing_user_identity", r)

    # ── production 模式：必须验签 ────────────────────────────────────
    os.environ["FOLLOWUP_AUTH_MODE"] = "production"
    os.environ["FOLLOWUP_AUTH_SECRET"] = SIGNING_KEY
    app = create_app()
    app.state.engine = engine
    with TestClient(app) as client:
        lead_id = new_lead()

        r = client.get(
            f"/api/sales/leads/{lead_id}/follow-ups",
            headers={"X-User-Id": str(supervisor), "X-User-Role": "supervisor"},
        )
        record("production", "裸头自称 supervisor（无签名）", 401, "missing_signature", r)

        r = client.get(
            f"/api/sales/leads/{lead_id}/follow-ups",
            headers={
                "X-User-Id": str(supervisor),
                "X-User-Role": "supervisor",
                TS_HEADER: str(int(time.time())),
                SIG_HEADER: "0" * 64,
            },
        )
        record("production", "伪造签名（64 个 0）", 401, "invalid_signature", r)

        tampered = sign_headers(SIGNING_KEY, str(owner), "sales_rep")
        tampered["X-User-Role"] = "supervisor"
        r = client.get(f"/api/sales/leads/{lead_id}/follow-ups", headers=tampered)
        record("production", "用 sales_rep 签名后篡改角色为 supervisor", 401, "invalid_signature", r)

        stale = sign_headers(SIGNING_KEY, str(owner), "sales_rep", timestamp=int(time.time()) - 3600)
        r = client.get(f"/api/sales/leads/{lead_id}/follow-ups", headers=stale)
        record("production", "时间戳为 1 小时前（超 300 秒窗口）", 401, "signature_expired", r)

        r = client.get(
            f"/api/sales/leads/{lead_id}/follow-ups",
            headers={
                "X-User-Id": str(owner),
                "X-User-Role": "sales_rep",
                TS_HEADER: "not-a-number",
                SIG_HEADER: "0" * 64,
            },
        )
        record("production", "时间戳不是整数", 401, "invalid_timestamp", r)

        created = client.post(
            f"/api/sales/leads/{lead_id}/follow-ups",
            headers=sign_headers(SIGNING_KEY, str(owner), "sales_rep"),
            json={"type": "phone", "occurred_at": (BASE - timedelta(hours=1)).isoformat(), "content": CONTENT},
        )
        record("production", "合法签名的 sales_rep 新增跟进", 201, "", created)

        r = client.post(
            f"/api/sales/follow-ups/{created.json()['id']}/void",
            headers=sign_headers(SIGNING_KEY, str(supervisor), "supervisor"),
            json={"reason": "签名合法的主管作废"},
        )
        record("production", "合法签名的 supervisor 作废", 200, "", r)

    # ── 出厂默认：不设任何 mode 时默认 production，缺密钥即拒绝启动 ──────
    os.environ.pop("FOLLOWUP_AUTH_MODE", None)
    os.environ.pop("FOLLOWUP_AUTH_SECRET", None)
    from app.config import load_settings

    default_mode = load_settings().auth_mode
    rows.append(
        {
            "mode": "default",
            "scenario": "不设 FOLLOWUP_AUTH_MODE 时的默认模式",
            "expect": "production（安全默认）",
            "observed": default_mode,
            "matched": default_mode == "production",
        }
    )
    try:
        create_app()
        default_startup = "启动成功（不符合预期）"
    except RuntimeError as exc:
        default_startup = f"RuntimeError: {str(exc)[:80]}"
    rows.append(
        {
            "mode": "default",
            "scenario": "默认模式下不提供 FOLLOWUP_AUTH_SECRET 启动",
            "expect": "启动即抛 RuntimeError，拒绝启动",
            "observed": default_startup,
            "matched": default_startup.startswith("RuntimeError"),
        }
    )

    # ── 启动自检：生产模式缺密钥 ──────────────────────────────────────
    os.environ["FOLLOWUP_AUTH_MODE"] = "production"
    os.environ.pop("FOLLOWUP_AUTH_SECRET", None)
    try:
        create_app()
        startup = "启动成功（不符合预期）"
    except RuntimeError as exc:
        startup = f"RuntimeError: {str(exc)[:80]}"
    rows.append(
        {
            "mode": "production",
            "scenario": "缺 FOLLOWUP_AUTH_SECRET 时启动",
            "expect": "启动即抛 RuntimeError，拒绝启动",
            "observed": startup,
            "matched": startup.startswith("RuntimeError"),
        }
    )

    os.environ["FOLLOWUP_AUTH_MODE"] = "dev"
    engine.dispose()

    out_dir = Path(os.environ.get("SALES_EVIDENCE_DIR") or (REPO_ROOT / "docs" / "checks"))
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# clawhunt-2358 鉴权模式矩阵实测",
        "# 生成时间: " + datetime.now(timezone.utc).isoformat(),
        "# 生成方式: python scripts/auth_probe.py（真实启动应用并请求，observed 为实际返回值）",
        "# 后端: SQLite 临时文件（离线，不连 PostgreSQL）",
        "",
    ]
    for row in rows:
        lines += [
            f"[{row['mode']}] {row['scenario']}",
            f"  expect:   {row['expect']}",
            f"  observed: {row['observed']}",
            f"  result:   {'PASS' if row.get('matched') else 'FAIL'}",
            "",
        ]
    ok = sum(1 for r in rows if r.get("matched"))
    lines.append(f"# total={len(rows)} matched={ok}")
    target = out_dir / "auth-modes.log"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    for row in rows:
        print(f"[{'PASS' if row.get('matched') else 'FAIL'}] [{row['mode']}] {row['scenario']}: {row['observed']}")
    print(f"total={len(rows)} matched={ok}")
    print(f"已写入 {target}")
    return 0 if ok == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
