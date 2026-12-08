"""接口测试：逐条验收标准 + 边界与失败用例。

AC1  早于提交时间 48 小时以上的记录 is_valid=false 且不刷新 last_follow_up_at
AC2  创建 24 小时后 PATCH 返回 422（冻结时间）
AC3  公海线索新增跟进返回 409
AC4  作废唯一一条有效跟进后 last_follow_up_at 回退为空或上一条有效跟进时间
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app import clock
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import POOL_PRIVATE, POOL_PUBLIC, SalesFollowUp, SalesLead
from tests.conftest import headers, iso, make_lead

LONG = "这是一条足够长的跟进内容描述"
CREATED = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)


# ── AC1：48 小时以外 → is_valid=false 且不刷新 last_follow_up_at ──────────
def test_ac1_older_than_48h_is_invalid_and_does_not_refresh_lead(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={
                "type": "phone",
                "occurred_at": iso(CREATED - timedelta(hours=49)),
                "content": LONG,
                "result_tag": "需再跟进",
            },
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["is_valid"] is False
    assert "occurred_at_before_48h" in body["validity_reasons"]

    session.expire_all()
    db_lead = session.get(SalesLead, lead.id)
    assert db_lead.last_follow_up_at is None, "无效跟进不得刷新 last_follow_up_at"
    assert db_lead.recycle_at is None

    state = client.get(f"/api/sales/leads/{lead.id}/follow-up-state", headers=headers(owner)).json()
    assert state["last_follow_up_at"] is None
    assert state["valid_follow_up_count"] == 0


def test_ac1_exactly_48h_is_valid_and_refreshes_lead(client, session, org_ids):
    """边界：恰好 48 小时属于「不早于」，判有效并刷新线索。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)
    occurred = CREATED - timedelta(hours=48)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(occurred), "content": LONG},
        )
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_valid"] is True

    session.expire_all()
    db_lead = session.get(SalesLead, lead.id)
    assert db_lead.last_follow_up_at is not None
    assert db_lead.last_follow_up_at.astimezone(timezone.utc) == occurred


def test_ac1_valid_follow_up_refreshes_lead_with_max_occurred_at(client, session, org_ids):
    """刷新规则：取 occurred_at 与原值中的较大者（只增不减）。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)
    newer = CREATED - timedelta(hours=2)
    older = CREATED - timedelta(hours=40)

    with clock.frozen_time(CREATED):
        client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(newer), "content": LONG},
        )
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "wechat", "occurred_at": iso(older), "content": LONG},
        )
    assert resp.status_code == 201, resp.text

    session.expire_all()
    db_lead = session.get(SalesLead, lead.id)
    assert db_lead.last_follow_up_at.astimezone(timezone.utc) == newer


# ── AC2：创建 24 小时后 PATCH 返回 422 ──────────────────────────────────
def test_ac2_patch_after_24h_returns_422(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    assert created.status_code == 201, created.text
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=24, seconds=1)):
        resp = client.patch(
            f"/api/sales/follow-ups/{fid}",
            headers=headers(owner),
            json={"content": "想改一下内容但已经超过 24 小时"},
        )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "follow_up_edit_window_expired"


def test_ac2_patch_within_24h_succeeds(client, session, org_ids):
    """边界：恰好 24 小时内仍可改。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=23, minutes=59)):
        resp = client.patch(
            f"/api/sales/follow-ups/{fid}",
            headers=headers(owner),
            json={"content": "在 24 小时内修改跟进内容", "result_tag": "有意向"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["content"] == "在 24 小时内修改跟进内容"
    assert body["result_tag"] == "有意向"
    assert body["revision"] == 2


def test_ac2_patch_occurred_at_is_rejected(client, session, org_ids):
    """occurred_at 不可改。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.patch(
            f"/api/sales/follow-ups/{fid}",
            headers=headers(owner),
            json={"occurred_at": iso(CREATED - timedelta(hours=5))},
        )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "occurred_at_immutable"


def test_patch_by_other_user_returns_403(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    other = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.patch(
            f"/api/sales/follow-ups/{fid}",
            headers=headers(other),
            json={"content": "我不是创建人却想改内容"},
        )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "not_follow_up_creator"


# ── AC3：公海线索新增跟进返回 409 ───────────────────────────────────────
def test_ac3_public_pool_lead_returns_409(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=None, pool_status=POOL_PUBLIC)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"]["code"] == "lead_in_public_pool"

    session.expire_all()
    count = len(session.execute(select(SalesFollowUp)).scalars().all())
    assert count == 0, "409 时不应写入任何跟进记录"


def test_ac3_private_pool_lead_allows_create(client, session, org_ids):
    """对照：私海（已领取）线索允许新增跟进。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner, pool_status=POOL_PRIVATE)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    assert resp.status_code == 201, resp.text


# ── AC4：作废唯一一条有效跟进后 last_follow_up_at 回退 ───────────────────
def test_ac4_void_only_valid_follow_up_clears_last_follow_up_at(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=3)), "content": LONG},
        )
    assert created.status_code == 201, created.text
    fid = created.json()["id"]

    session.expire_all()
    assert session.get(SalesLead, lead.id).last_follow_up_at is not None

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=headers(supervisor, "supervisor"),
            json={"reason": "内容填写有误，主管作废留痕"},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["voided_by"] == str(supervisor)
    assert body["void_reason"] == "内容填写有误，主管作废留痕"
    assert body["voided_at"] is not None

    session.expire_all()
    db_lead = session.get(SalesLead, lead.id)
    assert db_lead.last_follow_up_at is None, "作废唯一有效跟进后应回退为空"
    assert db_lead.recycle_at is None

    state = client.get(f"/api/sales/leads/{lead.id}/follow-up-state", headers=headers(owner)).json()
    assert state["last_follow_up_at"] is None
    assert state["valid_follow_up_count"] == 0


def test_ac4_void_falls_back_to_previous_valid_follow_up(client, session, org_ids):
    """作废最新一条有效跟进后，回退到上一条有效跟进的时间。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    first_occurred = CREATED - timedelta(hours=30)
    second_occurred = CREATED - timedelta(hours=2)

    with clock.frozen_time(CREATED):
        first = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(first_occurred), "content": LONG},
        )
        second = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "wechat", "occurred_at": iso(second_occurred), "content": LONG},
        )
    assert first.status_code == 201 and second.status_code == 201

    session.expire_all()
    assert session.get(SalesLead, lead.id).last_follow_up_at.astimezone(timezone.utc) == second_occurred

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.post(
            f"/api/sales/follow-ups/{second.json()['id']}/void",
            headers=headers(supervisor, "supervisor"),
            json={"reason": "重复登记，作废最新一条"},
        )
    assert resp.status_code == 200, resp.text

    session.expire_all()
    db_lead = session.get(SalesLead, lead.id)
    assert db_lead.last_follow_up_at.astimezone(timezone.utc) == first_occurred


def test_void_by_non_supervisor_returns_403(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=headers(owner, "sales_rep"),
            json={"reason": "业务员不能自己作废"},
        )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "only_supervisor_can_void"


def test_void_without_reason_returns_422(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        resp = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=headers(supervisor, "supervisor"),
            json={"reason": "   "},
        )
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "void_reason_required"


def test_void_twice_returns_409(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    supervisor = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = created.json()["id"]

    with clock.frozen_time(CREATED + timedelta(hours=1)):
        first = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=headers(supervisor, "supervisor"),
            json={"reason": "第一次作废"},
        )
        second = client.post(
            f"/api/sales/follow-ups/{fid}/void",
            headers=headers(supervisor, "supervisor"),
            json={"reason": "第二次作废"},
        )
    assert first.status_code == 200
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "follow_up_already_voided"
