"""有效性判定规则的单元测试（AC1 的规则层）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.rules import (
    REASON_CONTENT_TOO_SHORT,
    REASON_OCCURRED_IN_FUTURE,
    REASON_OCCURRED_TOO_OLD,
    REASON_TYPE_SYSTEM,
    evaluate_follow_up_validity,
)

SUBMITTED = datetime(2026, 12, 8, 2, 0, 0, tzinfo=timezone.utc)
LONG_ENOUGH = "这是一条足够长的跟进内容描述"


def test_valid_case_is_valid():
    out = evaluate_follow_up_validity(
        follow_up_type="phone",
        content=LONG_ENOUGH,
        occurred_at=SUBMITTED - timedelta(hours=1),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is True
    assert out.reasons == []


def test_system_type_is_never_valid():
    out = evaluate_follow_up_validity(
        follow_up_type="system",
        content=LONG_ENOUGH,
        occurred_at=SUBMITTED - timedelta(hours=1),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is False
    assert REASON_TYPE_SYSTEM in out.reasons


def test_content_shorter_than_ten_chars_is_invalid():
    out = evaluate_follow_up_validity(
        follow_up_type="phone",
        content="太短了",  # 4 个字
        occurred_at=SUBMITTED - timedelta(hours=1),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is False
    assert REASON_CONTENT_TOO_SHORT in out.reasons


def test_content_exactly_ten_chars_is_valid():
    out = evaluate_follow_up_validity(
        follow_up_type="phone",
        content="一二三四五六七八九十",  # 正好 10 个字
        occurred_at=SUBMITTED - timedelta(hours=1),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is True


@pytest.mark.parametrize("hours_old", [49, 72, 200])
def test_occurred_at_older_than_48h_is_invalid(hours_old: int):
    out = evaluate_follow_up_validity(
        follow_up_type="visit_on_site",
        content=LONG_ENOUGH,
        occurred_at=SUBMITTED - timedelta(hours=hours_old),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is False
    assert REASON_OCCURRED_TOO_OLD in out.reasons


def test_occurred_at_exactly_48h_boundary_is_valid():
    """恰好等于提交时间 - 48 小时属于「不早于」，判有效。"""

    out = evaluate_follow_up_validity(
        follow_up_type="visit_on_site",
        content=LONG_ENOUGH,
        occurred_at=SUBMITTED - timedelta(hours=48),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is True
    assert REASON_OCCURRED_TOO_OLD not in out.reasons


def test_occurred_at_after_submitted_at_is_invalid():
    out = evaluate_follow_up_validity(
        follow_up_type="meeting",
        content=LONG_ENOUGH,
        occurred_at=SUBMITTED + timedelta(minutes=1),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is False
    assert REASON_OCCURRED_IN_FUTURE in out.reasons


def test_multiple_reasons_are_all_reported():
    out = evaluate_follow_up_validity(
        follow_up_type="system",
        content="短",
        occurred_at=SUBMITTED - timedelta(hours=100),
        submitted_at=SUBMITTED,
    )
    assert out.is_valid is False
    assert set(out.reasons) == {
        REASON_TYPE_SYSTEM,
        REASON_CONTENT_TOO_SHORT,
        REASON_OCCURRED_TOO_OLD,
    }
