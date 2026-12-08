"""有效跟进判定规则（纯函数，无 IO）。

工单口径：type 不为 system、content 不少于 10 字、occurred_at 不早于提交时间 48 小时
且不晚于提交时间。三条全部满足才算有效跟进，只有有效跟进会刷新线索 last_follow_up_at。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

TYPE_SYSTEM = "system"

MIN_CONTENT_LENGTH = 10
VALIDITY_WINDOW_HOURS = 48

REASON_TYPE_SYSTEM = "type_is_system"
REASON_CONTENT_TOO_SHORT = "content_too_short"
REASON_OCCURRED_TOO_OLD = "occurred_at_before_48h"
REASON_OCCURRED_IN_FUTURE = "occurred_at_after_submitted_at"


@dataclass(frozen=True)
class ValidityOutcome:
    """判定结果。reasons 为空表示有效。"""

    is_valid: bool
    reasons: list[str]

    @property
    def reason_text(self) -> str:
        return ",".join(self.reasons)


def evaluate_follow_up_validity(
    *,
    follow_up_type: str,
    content: str,
    occurred_at: datetime,
    submitted_at: datetime,
    min_content_length: int = MIN_CONTENT_LENGTH,
    validity_window_hours: int = VALIDITY_WINDOW_HOURS,
) -> ValidityOutcome:
    """判定一条跟进记录是否有效。

    边界口径：
    - content 长度按去空白后的字符数算，等于下限 10 视为合格；
    - occurred_at 恰好等于「提交时间 - 48 小时」视为合格（早于该时刻才判失效）；
    - occurred_at 晚于提交时间视为未来跟进，判失效。
    """

    reasons: list[str] = []

    if follow_up_type == TYPE_SYSTEM:
        reasons.append(REASON_TYPE_SYSTEM)

    if len((content or "").strip()) < min_content_length:
        reasons.append(REASON_CONTENT_TOO_SHORT)

    earliest_allowed = submitted_at - timedelta(hours=validity_window_hours)
    if occurred_at < earliest_allowed:
        reasons.append(REASON_OCCURRED_TOO_OLD)
    if occurred_at > submitted_at:
        reasons.append(REASON_OCCURRED_IN_FUTURE)

    return ValidityOutcome(is_valid=not reasons, reasons=reasons)
