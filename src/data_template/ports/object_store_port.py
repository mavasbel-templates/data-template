"""ObjectStorePort: S3-shaped object storage, etag = sha256 hex of the body."""

from __future__ import annotations

from typing import Protocol

from data_template.core.keys import StoredObject


class ObjectStorePort(Protocol):
    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> str: ...

    def get_object(self, bucket: str, key: str) -> StoredObject: ...
