"""请求/响应模型（pydantic v2）。

注意：本模块故意不用 `from __future__ import annotations`。
用了之后 pydantic/FastAPI 会在运行期用 eval 解析注解字符串，
而冻结时间（freezegun）会把 datetime.datetime 换成 FakeDatetime，
导致 schema 生成失败。保持注解在导入期求值即可避开。
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

FOLLOW_UP_TYPES = ("phone", "wechat", "visit_on_site", "tour", "meeting", "system")
RESULT_TAGS = ("有意向", "需再跟进", "暂无需求", "无人接听", "其他")


class AttachmentIn(BaseModel):
    """对象存储预签名上传返回的图片凭证。"""

    model_config = ConfigDict(extra="forbid")

    object_key: str = Field(min_length=1, max_length=256)
    url: str = Field(min_length=1, max_length=1024)
    content_type: str = Field(default="image/jpeg", max_length=128)

    @field_validator("content_type")
    @classmethod
    def _must_be_image(cls, v: str) -> str:
        if not v.startswith("image/"):
            raise ValueError("附件只允许图片类型")
        return v


class FollowUpCreateIn(BaseModel):
    """POST /api/sales/leads/{id}/follow-ups 的请求体。"""

    model_config = ConfigDict(extra="forbid")

    type: str
    occurred_at: datetime
    content: str = Field(min_length=1, max_length=4000)
    contact_person: str | None = Field(default=None, max_length=64)
    result_tag: str | None = None
    next_follow_up_at: datetime | None = None
    attachments: list[AttachmentIn] = Field(default_factory=list)

    @field_validator("type")
    @classmethod
    def _known_type(cls, v: str) -> str:
        if v not in FOLLOW_UP_TYPES:
            raise ValueError("type 必须是 " + "、".join(FOLLOW_UP_TYPES) + " 之一")
        return v

    @field_validator("result_tag")
    @classmethod
    def _known_tag(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v not in RESULT_TAGS:
            raise ValueError("result_tag 必须是 " + "、".join(RESULT_TAGS) + " 之一")
        return v

    @field_validator("attachments")
    @classmethod
    def _max_attachments(cls, v: list[AttachmentIn]) -> list[AttachmentIn]:
        if len(v) > 9:
            raise ValueError("附件最多 9 张图片")
        return v


class FollowUpPatchIn(BaseModel):
    """PATCH /api/sales/follow-ups/{fid} 的请求体。

    occurred_at 被显式建模为可选字段：传了就必须原样回传，否则报 422
    （工单口径：occurred_at 不可改）。
    """

    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, min_length=1, max_length=4000)
    result_tag: str | None = None
    occurred_at: datetime | None = None

    @field_validator("result_tag")
    @classmethod
    def _known_tag(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v not in RESULT_TAGS:
            raise ValueError("result_tag 必须是 " + "、".join(RESULT_TAGS) + " 之一")
        return v


class FollowUpVoidIn(BaseModel):
    """POST /api/sales/follow-ups/{fid}/void 的请求体。"""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class FollowUpOut(BaseModel):
    """跟进记录的对外结构。"""

    id: uuid.UUID
    lead_id: uuid.UUID
    type: str
    occurred_at: datetime
    content: str
    contact_person: str | None
    result_tag: str | None
    next_follow_up_at: datetime | None
    attachments: list[dict[str, Any]]
    is_valid: bool
    validity_reasons: list[str]
    voided_by: uuid.UUID | None
    voided_at: datetime | None
    void_reason: str | None
    created_at: datetime
    created_by: uuid.UUID
    updated_at: datetime
    revision: int


class FollowUpPageOut(BaseModel):
    """倒序分页结果。"""

    items: list[FollowUpOut]
    total: int
    limit: int
    offset: int


class LeadFollowUpStateOut(BaseModel):
    """线索的跟进状态回执（用于断言 last_follow_up_at 的变化）。"""

    lead_id: uuid.UUID
    last_follow_up_at: datetime | None
    recycle_at: datetime | None
    valid_follow_up_count: int
