"""MemoryObjectStore: ObjectStorePort held in a dict."""

from __future__ import annotations

from data_template.core.errors import Missing
from data_template.core.keys import StoredObject, etag, validate_bucket, validate_object_key


class MemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> str:
        self._objects[(validate_bucket(bucket), validate_object_key(key))] = (body, content_type)
        return etag(body)

    def get_object(self, bucket: str, key: str) -> StoredObject:
        found = self._objects.get((validate_bucket(bucket), validate_object_key(key)))
        if found is None:
            raise Missing(f"object not found: {bucket}/{key}")
        body, content_type = found
        return StoredObject(body, content_type, etag(body))
