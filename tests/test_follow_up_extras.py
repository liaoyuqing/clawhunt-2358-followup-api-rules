"""补充用例：分页排序、附件上限、提醒排期、字段校验、软删除语义。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app import clock
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SalesFollowUp, SalesNotificationOutbox
from app.services.notifications import deliver_due_reminders, pending_reminder_count
from tests.conftest import headers, iso, make_lead

LONG = "这是一条足够长的跟进内容描述"
CREATED = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)


def test_list_is_descending_by_occurred_at(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        for hours in (40, 10, 25):
            client.post(
                f"/api/sales/leads/{lead.id}/follow-ups",
                headers=headers(owner),
                json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=hours)), "content": LONG},
            )

    resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups", headers=headers(owner))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    occurred = [datetime.fromisoformat(i["occurred_at"]) for i in body["items"]]
    assert occurred == sorted(occurred, reverse=True)


def test_list_supports_pagination(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        for hours in (40, 30, 20):
            client.post(
                f"/api/sales/leads/{lead.id}/follow-ups",
                headers=headers(owner),
                json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=hours)), "content": LONG},
            )

    resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups?limit=2&offset=0", headers=headers(owner))
    body = resp.json()
    assert body["total"] == 3
    assert body["limit"] == 2
    assert body["offset"] == 0
    assert len(body["items"]) == 2

    resp2 = client.get(f"/api/sales/leads/{lead.id}/follow-ups?limit=2&offset=2", headers=headers(owner))
    assert len(resp2.json()["items"]) == 1


def test_more_than_9_attachments_returns_422(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    attachments = [
        {"object_key": f"follow-ups/fig-{i}.jpg", "url": f"https://storage.example.invalid/follow-ups/fig-{i}.jpg"}
        for i in range(10)
    ]
    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={
                "type": "visit_on_site",
                "occurred_at": iso(CREATED - timedelta(hours=1)),
                "content": LONG,
                "attachments": attachments,
            },
        )
    assert resp.status_code == 422, resp.text


def test_nine_attachments_are_accepted(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    attachments = [
        {"object_key": f"follow-ups/fig-{i}.jpg", "url": f"https://storage.example.invalid/follow-ups/fig-{i}.jpg"}
        for i in range(9)
    ]
    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={
                "type": "visit_on_site",
                "occurred_at": iso(CREATED - timedelta(hours=1)),
                "content": LONG,
                "attachments": attachments,
            },
        )
    assert resp.status_code == 201, resp.text
    assert len(resp.json()["attachments"]) == 9


def test_unknown_type_returns_422(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "wechat_call", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    assert resp.status_code == 422, resp.text


def test_unknown_result_tag_returns_422(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={
                "type": "phone",
                "occurred_at": iso(CREATED - timedelta(hours=1)),
                "content": LONG,
                "result_tag": "暂时没想法",
            },
        )
    assert resp.status_code == 422, resp.text


def test_next_follow_up_at_schedules_reminder_30_minutes_earlier(client, session, org_ids):
    """填写 next_follow_up_at 后，提醒排期在它之前 30 分钟。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)
    next_at = CREATED + timedelta(days=2)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={
                "type": "phone",
                "occurred_at": iso(CREATED - timedelta(hours=1)),
                "content": LONG,
                "next_follow_up_at": iso(next_at),
            },
        )
    assert resp.status_code == 201, resp.text
    fid = resp.json()["id"]

    session.expire_all()
    outbox = session.execute(
        select(SalesNotificationOutbox).where(SalesNotificationOutbox.follow_up_id == uuid.UUID(fid))
    ).scalar_one()
    assert outbox.kind == "follow_up_reminder"
    assert outbox.target_user_id == owner
    assert outbox.due_at.astimezone(timezone.utc) == next_at - timedelta(minutes=30)
    assert pending_reminder_count(session, uuid.UUID(fid)) == 1


def test_reminder_stub_delivers_when_due(session, engine, org_ids):
    """提醒投递桩：到期后标记为已发。"""

    from app.db import session_scope

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    with session_scope(engine) as s:
        lead = make_lead(s, org_id=org_id, site_id=site_id, owner_id=owner)
        with clock.frozen_time(CREATED):
            from app.schemas import FollowUpCreateIn
            from app.services.follow_ups import Actor, create_follow_up

            create_follow_up(
                s,
                lead_id=lead.id,
                actor=Actor(user_id=owner, role="sales_rep"),
                payload=FollowUpCreateIn(
                    type="phone",
                    occurred_at=CREATED - timedelta(hours=1),
                    content=LONG,
                    next_follow_up_at=CREATED + timedelta(minutes=10),
                ),
                submitted_at=CREATED,
            )

    due = CREATED + timedelta(minutes=10)
    with session_scope(engine) as s:
        assert pending_reminder_count(s, list(s.execute(select(SalesFollowUp)).scalars())[0].id) == 1
        delivered = deliver_due_reminders(s, now=due)
        assert len(delivered) == 1
        assert delivered[0]["kind"] == "follow_up_reminder"

    with session_scope(engine) as s:
        assert pending_reminder_count(s, list(s.execute(select(SalesFollowUp)).scalars())[0].id) == 0


def test_no_delete_endpoint_is_exposed(client, session, org_ids):
    """不提供物理删除：删除路由返回 405。"""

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

    resp = client.delete(f"/api/sales/follow-ups/{fid}", headers=headers(owner))
    assert resp.status_code in (404, 405), resp.text


def test_soft_deleted_follow_up_is_hidden(client, session, org_ids):
    """软删除的记录不出现在列表里（deleted_at 非空即视为已删）。"""

    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        created = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            headers=headers(owner),
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    fid = uuid.UUID(created.json()["id"])

    row = session.get(SalesFollowUp, fid)
    row.deleted_at = datetime.now(timezone.utc)
    session.commit()

    resp = client.get(f"/api/sales/leads/{lead.id}/follow-ups", headers=headers(owner))
    assert resp.json()["total"] == 0


def test_missing_identity_header_returns_401(client, session, org_ids):
    org_id, site_id = org_ids
    owner = uuid.uuid4()
    lead = make_lead(session, org_id=org_id, site_id=site_id, owner_id=owner)

    with clock.frozen_time(CREATED):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/follow-ups",
            json={"type": "phone", "occurred_at": iso(CREATED - timedelta(hours=1)), "content": LONG},
        )
    assert resp.status_code == 401, resp.text


def test_lead_not_found_returns_404(client, org_ids):
    resp = client.get(
        f"/api/sales/leads/{uuid.uuid4()}/follow-ups",
        headers=headers(uuid.uuid4()),
    )
    assert resp.status_code == 404, resp.text
