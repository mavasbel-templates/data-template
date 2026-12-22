"""Key and bucket grammar shared by the store and object-store adapters."""

from __future__ import annotations

import hashlib
import re
from typing import NamedTuple

from data_template.core.errors import BadInput

KEY_PATTERN = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
BUCKET_PATTERN = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
META_SUFFIX = ".meta.json"


class StoredObject(NamedTuple):
    body: bytes
    content_type: str
    etag: str


def validate_key(key: str) -> str:
    segments = key.split("/")
    if KEY_PATTERN.fullmatch(key) is None or "." in segments or ".." in segments:
        raise BadInput(f"invalid key: {key!r}")
    return key


def validate_object_key(key: str) -> str:
    if validate_key(key).endswith(META_SUFFIX):
        raise BadInput(f"invalid key: {key!r}")
    return key


def validate_bucket(bucket: str) -> str:
    if BUCKET_PATTERN.fullmatch(bucket) is None:
        raise BadInput(f"invalid bucket: {bucket!r}")
    return bucket


def etag(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()
