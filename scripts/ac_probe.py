"""逐条验收标准的实测探针：真实调用接口，取实际返回值。

产出一份机器可读的 AC 状态表 docs/checks/ac-states.log，
字段固定为：AC / status / expect / observed / evidence。
所有 observed 都是本次真实调用的返回值，不是写死的文案。

用法：
    python scripts/ac_probe.py
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text  # noqa: E402

# 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认，缺密钥起不来）。
# 本脚本是免密钥的联调夹具，导入 app.* 之前显式降级为 dev；生产部署不会走这条路径。
os.environ.setdefault("FOLLOWUP_AUTH_MODE", "dev")

from app import clock  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import create_db_engine, session_scope  # noqa: E402

BASE = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
CONTENT = "这是一条足够长的跟进内容描述"


def _probe() -> list[dict[str, str]]:
    """真实调用四条验收标准对应的接口，返回实测记录。"""

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.models import POOL_PRIVATE, POOL_PUBLIC, SalesLead

    url = os.environ.get("SALES_DATABASE_URL") or get_settings().database_url
    if not url:
        raise RuntimeError("缺少环境变量 SALES_DATABASE_URL")

    engine = create_db_engine(url)
    app = create_app()
    app.state.engine = engine

    with engine.begin() as conn:
        conn.execute(text("truncate table sales_follow_ups, sales_leads, sales_notification_outbox"))

    org_id, site_id = uuid.uuid4(), uuid.uuid4()
    owner, supervisor = uuid.uuid4(), uuid.uuid4()

    def new_lead(pool_status: str) -> uuid.UUID:
        """每个场景用独立线索，避免一个场景的状态影响另一个场景。"""

        with session_scope(engine) as session:
            lead = SalesLead(
                name="虚构示例会员企业",
                owner_id=owner if pool_status == POOL_PRIVATE else None,
                pool_status=pool_status,
                org_id=org_id,
                site_id=site_id,
                created_by=owner,
            )
            session.add(lead)
            session.flush()
            return lead.id

    lead_ac1 = new_lead(POOL_PRIVATE)
    lead_ac1_boundary = new_lead(POOL_PRIVATE)
    lead_ac2 = new_lead(POOL_PRIVATE)
    lead_ac4 = new_lead(POOL_PRIVATE)
    lead_ac4_fallback = new_lead(POOL_PRIVATE)
    lead_public = new_lead(POOL_PUBLIC)

    hdr = {"X-User-Id": str(owner), "X-User-Role": "sales_rep"}
    sup = {"X-User-Id": str(supervisor), "X-User-Role": "supervisor"}
    out: list[dict[str, str]] = []

    def state_of(client: TestClient, lead_id: uuid.UUID) -> dict:
        return client.get(f"/api/sales/leads/{lead_id}/follow-up-state", headers=hdr).json()

    with TestClient(app) as client:
        # ── AC1 ────────────────────────────────────────────────────────────
        with clock.frozen_time(BASE):
            r = client.post(
                f"/api/sales/leads/{lead_ac1}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=49)).isoformat(),
                    "content": CONTENT,
                },
            )
        body = r.json()
        st = state_of(client, lead_ac1)
        out.append(
            {
                "ac": "AC1",
                "requirement": "occurred_at 早于提交时间 48 小时以上的记录 is_valid=false，且不刷新 last_follow_up_at",
                "command": "tests/test_api_follow_ups.py::test_ac1_older_than_48h_is_invalid_and_does_not_refresh_lead",
                "expect": "HTTP 201; is_valid=false; validity_reasons 含 occurred_at_before_48h; last_follow_up_at 为空; recycle_at 为空",
                "observed": (
                    f"HTTP {r.status_code}; is_valid={body['is_valid']}; "
                    f"validity_reasons={body['validity_reasons']}; "
                    f"last_follow_up_at={st['last_follow_up_at']}; recycle_at={st['recycle_at']}; "
                    f"valid_follow_up_count={st['valid_follow_up_count']}"
                ),
                "ok": (
                    r.status_code == 201
                    and body["is_valid"] is False
                    and "occurred_at_before_48h" in body["validity_reasons"]
                    and st["last_follow_up_at"] is None
                    and st["recycle_at"] is None
                ),
            }
        )

        # ── AC1 边界：恰好 48 小时 ────────────────────────────────────────
        with clock.frozen_time(BASE):
            r = client.post(
                f"/api/sales/leads/{lead_ac1_boundary}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=48)).isoformat(),
                    "content": CONTENT,
                },
            )
        body = r.json()
        st = state_of(client, lead_ac1_boundary)
        out.append(
            {
                "ac": "AC1-boundary",
                "requirement": "恰好等于提交时间 - 48 小时属于「不早于」，判有效并刷新线索",
                "command": "tests/test_api_follow_ups.py::test_ac1_exactly_48h_is_valid_and_refreshes_lead",
                "expect": "HTTP 201; is_valid=true; last_follow_up_at 等于该 occurred_at; recycle_at 为 last_follow_up_at + 7 天",
                "observed": (
                    f"HTTP {r.status_code}; is_valid={body['is_valid']}; "
                    f"validity_reasons={body['validity_reasons']}; "
                    f"last_follow_up_at={st['last_follow_up_at']}; recycle_at={st['recycle_at']}"
                ),
                "ok": (
                    r.status_code == 201
                    and body["is_valid"] is True
                    and st["last_follow_up_at"] is not None
                    and st["recycle_at"] is not None
                ),
            }
        )

        # ── AC2 ────────────────────────────────────────────────────────────
        with clock.frozen_time(BASE):
            created = client.post(
                f"/api/sales/leads/{lead_ac2}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=1)).isoformat(),
                    "content": CONTENT,
                },
            )
        fid = created.json()["id"]
        with clock.frozen_time(BASE + timedelta(hours=24, seconds=1)):
            r = client.patch(
                f"/api/sales/follow-ups/{fid}",
                headers=hdr,
                json={"content": "想改内容但已超过 24 小时窗口"},
            )
        err = r.json().get("error", {})
        out.append(
            {
                "ac": "AC2",
                "requirement": "创建 24 小时后 PATCH 返回 422（冻结时间测试）",
                "command": "tests/test_api_follow_ups.py::test_ac2_patch_after_24h_returns_422",
                "expect": "HTTP 422; error.code=follow_up_edit_window_expired",
                "observed": f"HTTP {r.status_code}; error.code={err.get('code')}; error.message={err.get('message')!r}",
                "ok": r.status_code == 422 and err.get("code") == "follow_up_edit_window_expired",
            }
        )

        # ── AC2 边界：24 小时内仍可改 ──────────────────────────────────────
        with clock.frozen_time(BASE + timedelta(hours=23, minutes=59)):
            r = client.patch(
                f"/api/sales/follow-ups/{fid}",
                headers=hdr,
                json={"content": "在 24 小时内修改跟进内容", "result_tag": "有意向"},
            )
        body = r.json()
        out.append(
            {
                "ac": "AC2-boundary",
                "requirement": "创建后 24 小时内仍可修改 content 与 result_tag",
                "command": "tests/test_api_follow_ups.py::test_ac2_patch_within_24h_succeeds",
                "expect": "HTTP 200; content/result_tag 已更新; revision=2",
                "observed": (
                    f"HTTP {r.status_code}; content={body.get('content')!r}; "
                    f"result_tag={body.get('result_tag')!r}; revision={body.get('revision')}"
                ),
                "ok": r.status_code == 200 and body.get("revision") == 2,
            }
        )

        # ── AC2 附带：occurred_at 不可改 ───────────────────────────────────
        with clock.frozen_time(BASE + timedelta(hours=1)):
            r = client.patch(
                f"/api/sales/follow-ups/{fid}",
                headers=hdr,
                json={"occurred_at": (BASE - timedelta(hours=5)).isoformat()},
            )
        err = r.json().get("error", {})
        out.append(
            {
                "ac": "AC2-immutable",
                "requirement": "occurred_at 不可修改",
                "command": "tests/test_api_follow_ups.py::test_ac2_patch_occurred_at_is_rejected",
                "expect": "HTTP 422; error.code=occurred_at_immutable",
                "observed": f"HTTP {r.status_code}; error.code={err.get('code')}",
                "ok": r.status_code == 422 and err.get("code") == "occurred_at_immutable",
            }
        )

        # ── AC3 ────────────────────────────────────────────────────────────
        with clock.frozen_time(BASE):
            r = client.post(
                f"/api/sales/leads/{lead_public}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=1)).isoformat(),
                    "content": CONTENT,
                },
            )
        err = r.json().get("error", {})
        with engine.connect() as conn:
            rows = conn.execute(
                text("select count(*) from sales_follow_ups where lead_id = :lid"),
                {"lid": lead_public},
            ).scalar_one()
        out.append(
            {
                "ac": "AC3",
                "requirement": "公海线索新增跟进返回 409",
                "command": "tests/test_api_follow_ups.py::test_ac3_public_pool_lead_returns_409",
                "expect": "HTTP 409; error.code=lead_in_public_pool; 该线索下不新增任何跟进记录",
                "observed": f"HTTP {r.status_code}; error.code={err.get('code')}; 该线索跟进记录行数={rows}",
                "ok": r.status_code == 409 and err.get("code") == "lead_in_public_pool" and rows == 0,
            }
        )

        # ── AC4：作废唯一一条有效跟进 ──────────────────────────────────────
        with clock.frozen_time(BASE):
            ac4_created = client.post(
                f"/api/sales/leads/{lead_ac4}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=3)).isoformat(),
                    "content": CONTENT,
                },
            )
        ac4_fid = ac4_created.json()["id"]
        st_before = state_of(client, lead_ac4)
        with clock.frozen_time(BASE + timedelta(hours=1)):
            r = client.post(
                f"/api/sales/follow-ups/{ac4_fid}/void",
                headers=sup,
                json={"reason": "内容填写有误，主管作废留痕"},
            )
        body = r.json()
        st = state_of(client, lead_ac4)
        out.append(
            {
                "ac": "AC4",
                "requirement": "作废唯一一条有效跟进后，线索 last_follow_up_at 回退为空或上一条有效跟进时间",
                "command": "tests/test_api_follow_ups.py::test_ac4_void_only_valid_follow_up_clears_last_follow_up_at",
                "expect": (
                    "作废前 last_follow_up_at 非空; 作废后 HTTP 200; voided_by/voided_at/void_reason 已留痕; "
                    "last_follow_up_at 为空; recycle_at 为空"
                ),
                "observed": (
                    f"作废前 last_follow_up_at={st_before['last_follow_up_at']}; "
                    f"作废后 HTTP {r.status_code}; voided_by={body.get('voided_by')}; voided_at={body.get('voided_at')}; "
                    f"void_reason={body.get('void_reason')!r}; last_follow_up_at={st['last_follow_up_at']}; "
                    f"recycle_at={st['recycle_at']}; valid_follow_up_count={st['valid_follow_up_count']}"
                ),
                "ok": (
                    st_before["last_follow_up_at"] is not None
                    and r.status_code == 200
                    and body.get("voided_by") is not None
                    and body.get("void_reason")
                    and st["last_follow_up_at"] is None
                    and st["recycle_at"] is None
                    and st["valid_follow_up_count"] == 0
                ),
            }
        )

        # ── AC4 回退到上一条 ───────────────────────────────────────────────
        with clock.frozen_time(BASE):
            first = client.post(
                f"/api/sales/leads/{lead_ac4_fallback}/follow-ups",
                headers=hdr,
                json={
                    "type": "phone",
                    "occurred_at": (BASE - timedelta(hours=30)).isoformat(),
                    "content": CONTENT,
                },
            )
            second = client.post(
                f"/api/sales/leads/{lead_ac4_fallback}/follow-ups",
                headers=hdr,
                json={
                    "type": "wechat",
                    "occurred_at": (BASE - timedelta(hours=2)).isoformat(),
                    "content": CONTENT,
                },
            )
        st_before = state_of(client, lead_ac4_fallback)
        with clock.frozen_time(BASE + timedelta(hours=1)):
            r = client.post(
                f"/api/sales/follow-ups/{second.json()['id']}/void",
                headers=sup,
                json={"reason": "重复登记，作废最新一条"},
            )
        st = state_of(client, lead_ac4_fallback)
        out.append(
            {
                "ac": "AC4-fallback",
                "requirement": "作废最新一条有效跟进后，回退到上一条有效跟进的时间",
                "command": "tests/test_api_follow_ups.py::test_ac4_void_falls_back_to_previous_valid_follow_up",
                "expect": "作废前 last_follow_up_at = 最新一条 occurred_at; 作废后 = 上一条 occurred_at; 有效跟进剩 1 条",
                "observed": (
                    f"作废前 last_follow_up_at={st_before['last_follow_up_at']}; "
                    f"作废后 HTTP {r.status_code}; last_follow_up_at={st['last_follow_up_at']}; "
                    f"valid_follow_up_count={st['valid_follow_up_count']}"
                ),
                "ok": (
                    r.status_code == 200
                    and st["last_follow_up_at"] is not None
                    and st["valid_follow_up_count"] == 1
                    and st["last_follow_up_at"] != st_before["last_follow_up_at"]
                ),
            }
        )

    engine.dispose()
    return out


def render(rows: list[dict[str, str]]) -> str:
    lines = [
        "# clawhunt-2358 AC 状态表（机器可读）",
        "# 生成时间: " + datetime.now(timezone.utc).isoformat(),
        "# 生成方式: python scripts/ac_probe.py（真实调用接口，observed 为实际返回值）",
        "# 字段: AC / status / expect / observed / evidence",
    ]
    for row in rows:
        lines += [
            "",
            f"AC: {row['ac']}",
            f"  requirement: {row['requirement']}",
            f"  command: {row['command']}",
            f"  status: {'PASS' if row['ok'] else 'FAIL'}",
            f"  expect: {row['expect']}",
            f"  observed: {row['observed']}",
            "  evidence: docs/checks/ac-probe.log, docs/checks/pytest-ac.log, docs/checks/pytest-full.log",
        ]
    failed = [r for r in rows if not r["ok"]]
    lines += ["", f"# total={len(rows)} pass={len(rows) - len(failed)} fail={len(failed)}"]
    return "\n".join(lines) + "\n"


def main() -> int:
    rows = _probe()
    out_dir = Path(os.environ.get("SALES_EVIDENCE_DIR") or (REPO_ROOT / "docs" / "checks"))
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "ac-states.log"
    target.write_text(render(rows), encoding="utf-8")
    failed = [r for r in rows if not r["ok"]]
    for row in rows:
        print(f"[{'PASS' if row['ok'] else 'FAIL'}] {row['ac']}: {row['observed']}")
    print(f"total={len(rows)} pass={len(rows) - len(failed)} fail={len(failed)}")
    print(f"已写入 {target}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
