"""鉴权模式矩阵：dev 允许裸头，production 强制 HMAC 签名。

背景（安全红线）：dev 模式信任请求头，任何人把 X-User-Role 写成 supervisor
就能作废别人的跟进记录。production 模式要求 HMAC-SHA256 签名 + 时间戳防重放，
裸头或错签名一律 401；启动时缺密钥直接拒绝启动。

这些用例全部离线可跑（SQLite 后端），不依赖 PostgreSQL。
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import AUTH_MODE_PRODUCTION, load_settings
from app.main import create_app
from app.security import SIG_HEADER, TS_HEADER, sign_headers
from tests.conftest import make_lead

SIGNING_KEY = "test-hmac-secret-please-change-0123456789"
CREATED = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
LONG = "这是一条足够长的跟进内容描述"


def _client_in_production(monkeypatch, engine) -> TestClient:
    monkeypatch.setenv("FOLLOWUP_AUTH_MODE", AUTH_MODE_PRODUCTION)
    monkeypatch.setenv("FOLLOWUP_AUTH_SECRET", SIGNING_KEY)
    app = create_app()
    app.state.engine = engine
    return TestClient(app)


def test_default_mode_is_production_without_env(monkeypatch):
    """不设任何 FOLLOWUP_AUTH_MODE 时，应用默认就是 production（安全默认）。

    这条锁住「出厂默认」，防止有人把默认值改回 dev 而让裸头自称主管重新变成默认行为。
    """

    monkeypatch.delenv("FOLLOWUP_AUTH_MODE", raising=False)
    monkeypatch.delenv("FOLLOWUP_AUTH_SECRET", raising=False)
    settings = load_settings()
    assert settings.auth_mode == AUTH_MODE_PRODUCTION, settings.auth_mode
    with pytest.raises(RuntimeError) as exc:
        create_app()
    assert "FOLLOWUP_AUTH_SECRET" in str(exc.value)


def test_startup_fails_in_production_without_secret(monkeypatch):
    """生产模式缺密钥 → 启动即报错（不允许裸头自称主管上线）。"""

    monkeypatch.setenv("FOLLOWUP_AUTH_MODE", AUTH_MODE_PRODUCTION)
    monkeypatch.delenv("FOLLOWUP_AUTH_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        create_app()


def test_bare_headers_rejected_in_production(monkeypatch, engine, session, org_ids):
    """production 模式下裸头（无签名）作废他人记录 → 401。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with _client_in_production(monkeypatch, engine) as client:
        # 先用合法签名建一条记录（dev 之外的正常路径）
        good = sign_headers(SIGNING_KEY, str(owner), "sales_rep")
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=good,
            json={"type": "phone", "occurred_at": (CREATED - timedelta(hours=1)).isoformat(), "content": LONG},
        )
        assert created.status_code == 201, created.text
        fid = created.json()["id"]

        # 裸头冒充 supervisor 作废 → 401（无签名）
        bare = {"X-User-Id": str(supervisor), "X-User-Role": "supervisor"}
        resp = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=bare,
            json={"reason": "我是主管我要作废"},
        )
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "missing_signature"


def test_wrong_signature_rejected_in_production(monkeypatch, engine, session, org_ids):
    """production 模式下错签名 → 401。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)
    ts = str(int(time.time()))

    with _client_in_production(monkeypatch, engine) as client:
        forged = {
            "X-User-Id": str(owner),
            "X-User-Role": "supervisor",
            TS_HEADER: ts,
            SIG_HEADER: "0" * 64,  # 伪造签名
        }
        resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups", headers=forged)
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "invalid_signature"


def test_tampering_role_without_resigning_rejected(monkeypatch, engine, session, org_ids):
    """签名覆盖角色：用 sales_rep 签名后把角色改成 supervisor → 401。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with _client_in_production(monkeypatch, engine) as client:
        signed_as_rep = sign_headers(SIGNING_KEY, str(owner), "sales_rep")
        signed_as_rep["X-User-Role"] = "supervisor"  # 篡改角色，签名不再匹配
        resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups", headers=signed_as_rep)
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "invalid_signature"


def test_expired_timestamp_rejected_in_production(monkeypatch, engine, session, org_ids):
    """时间戳超出允许窗口 → 401（防重放）。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with _client_in_production(monkeypatch, engine) as client:
        old_ts = int(time.time()) - 3600  # 1 小时前，超过默认 300 秒窗口
        stale = sign_headers(SIGNING_KEY, str(owner), "sales_rep", timestamp=old_ts)
        resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups", headers=stale)
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "signature_expired"


def test_valid_signature_accepted_in_production(monkeypatch, engine, session, org_ids):
    """正确签名的 supervisor 可以作废，且签名角色受保护。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with _client_in_production(monkeypatch, engine) as client:
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=sign_headers(SIGNING_KEY, str(owner), "sales_rep"),
            json={"type": "phone", "occurred_at": (CREATED - timedelta(hours=1)).isoformat(), "content": LONG},
        )
        assert created.status_code == 201, created.text
        fid = created.json()["id"]

        resp = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=sign_headers(SIGNING_KEY, str(supervisor), "supervisor"),
            json={"reason": "签名合法的主管作废"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["voided_by"] == str(supervisor)


def test_dev_mode_allows_bare_headers(monkeypatch, engine, session, org_ids):
    """dev 模式（测试夹具显式开启）仍允许裸头，保证本机联调与自动化测试可用。"""

    monkeypatch.setenv("FOLLOWUP_AUTH_MODE", "dev")
    monkeypatch.delenv("FOLLOWUP_AUTH_SECRET", raising=False)
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    app = create_app()
    app.state.engine = engine
    with TestClient(app) as client:
        resp = client.get(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers={"X-User-Id": str(owner), "X-User-Role": "sales_rep"},
        )
        assert resp.status_code == 200, resp.text
