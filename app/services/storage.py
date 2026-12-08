"""对象存储预签名上传的桩。

真实对象存储属于其它工单，本单只约定接口形状：
- 应用侧只保存 object_key 与可访问 url，不保存文件字节；
- 最多 9 张图片，超出在服务层拦掉。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class PresignedUpload:
    """预签名上传票据。"""

    object_key: str
    upload_url: str
    public_url: str
    expires_at: datetime
    required_headers: dict[str, str]


def build_presigned_upload(
    *,
    file_name: str,
    content_type: str,
    storage_base_url: str,
    expires_seconds: int,
    now: datetime | None = None,
) -> PresignedUpload:
    """生成一张图片的预签名上传票据（桩实现，不发外网请求）。"""

    stamp = now or datetime.now(timezone.utc)
    suffix = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else "jpg"
    object_key = f"follow-ups/{uuid.uuid4().hex}.{suffix}"
    expires_at = stamp + timedelta(seconds=expires_seconds)
    base = storage_base_url.rstrip("/")
    return PresignedUpload(
        object_key=object_key,
        upload_url=f"{base}/{object_key}?upload=presigned",
        public_url=f"{base}/{object_key}",
        expires_at=expires_at,
        required_headers={"Content-Type": content_type},
    )
