"""FileObjectStore: ObjectStorePort on a directory; content type in ``<key>.meta.json``."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from data_template.core.errors import BadInput, Missing
from data_template.core.keys import (
    META_SUFFIX,
    StoredObject,
    etag,
    validate_bucket,
    validate_object_key,
)


def _atomic_write(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
    except OSError:
        os.unlink(temp)
        raise


class FileObjectStore:
    def __init__(self, root: str) -> None:
        self._root = Path(root)

    def _paths(self, bucket: str, key: str) -> tuple[Path, Path]:
        validate_bucket(bucket)
        validate_object_key(key)
        if not self._root.is_dir():
            raise Missing(f"object root missing: {self._root}")
        body = self._root / bucket / key
        return body, body.with_name(body.name + META_SUFFIX)

    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> str:
        body_path, meta_path = self._paths(bucket, key)
        try:
            body_path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(body_path, body)
            _atomic_write(meta_path, json.dumps({"content_type": content_type}).encode())
        except OSError as error:
            raise BadInput(f"cannot write object: {bucket}/{key}") from error
        return etag(body)

    def get_object(self, bucket: str, key: str) -> StoredObject:
        body_path, meta_path = self._paths(bucket, key)
        if not body_path.is_file():
            raise Missing(f"object not found: {bucket}/{key}")
        try:
            content_type = json.loads(meta_path.read_bytes())["content_type"]
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise BadInput(f"malformed object metadata: {bucket}/{key}") from error
        if not isinstance(content_type, str):
            raise BadInput(f"malformed object metadata: {bucket}/{key}")
        body = body_path.read_bytes()
        return StoredObject(body, content_type, etag(body))
