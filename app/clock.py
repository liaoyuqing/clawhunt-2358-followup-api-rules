"""应用时钟：所有「现在」都从这里取。

为什么不用 freezegun 直接冻结整个进程：
freezegun 会把 datetime.datetime 换成 FakeDatetime，pydantic 在运行期解析
datetime 注解时会把 FakeDatetime 当成未知类型，接口层直接报 schema 生成失败
（PydanticSchemaGenerationError）。所以本项目改为「应用级时钟」：
业务代码只认 clock.now()，测试用 clock.frozen_at() 冻结这一个入口。
好处是：冻结范围明确、不会污染第三方库、也不依赖进程级 monkey patch。

真实平台接入时把 clock.now() 换成平台统一时间服务即可，对接点见 README。
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

_frozen_at: datetime | None = None


def now() -> datetime:
    """当前时间（UTC，带时区）。被冻结时返回冻结值。"""

    if _frozen_at is not None:
        return _frozen_at.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def frozen_at(value: datetime | None) -> datetime | None:
    """设置/取消冻结时间。传 None 表示回到真实时间。"""

    global _frozen_at
    _frozen_at = value.astimezone(timezone.utc) if value is not None else None
    return _frozen_at


def current_frozen() -> datetime | None:
    """当前冻结值（没冻结时返回 None），用于测试断言。"""

    return _frozen_at


@contextmanager
def frozen_time(value: datetime) -> Iterator[datetime]:
    """上下文管理器：在代码块内冻结时间，退出后自动恢复。"""

    previous = current_frozen()
    frozen_at(value)
    try:
        yield value.astimezone(timezone.utc)
    finally:
        frozen_at(previous)
