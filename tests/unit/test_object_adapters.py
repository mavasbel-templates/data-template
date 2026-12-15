"""Unit tier: ObjectStorePort adapters (FileObjectStore on tmp_path, MemoryObjectStore)."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from data_template.adapters.file_object_store import FileObjectStore
from data_template.adapters.memory_object_store import MemoryObjectStore
from data_template.core.errors import BadInput, Missing
from data_template.core.keys import etag
from data_template.ports.object_store_port import ObjectStorePort


def _stores(tmp_path: Path) -> list[ObjectStorePort]:
    return [FileObjectStore(str(tmp_path)), MemoryObjectStore()]


def test_uc_data_obj_01_put_then_get(tmp_path: Path) -> None:
    """UC-DATA-OBJ-01: put returns the sha256 etag; get returns body, type and etag."""
    for store in _stores(tmp_path):
        assert store.put_object("bucket-1", "rows/a.jsonl", b"old", "text/plain") == etag(b"old")
        assert store.put_object("bucket-1", "rows/a.jsonl", b"body", "application/x-ndjson") == (
            etag(b"body")
        )
        found = store.get_object("bucket-1", "rows/a.jsonl")
        assert found == (b"body", "application/x-ndjson", etag(b"body"))
        assert (found.body, found.content_type, found.etag) == tuple(found)


def test_file_object_store_layout(tmp_path: Path) -> None:
    FileObjectStore(str(tmp_path)).put_object("bucket-1", "k", b"v", "text/plain")
    assert sorted(os.listdir(tmp_path / "bucket-1")) == ["k", "k.meta.json"]
    assert (tmp_path / "bucket-1" / "k.meta.json").read_bytes() == b'{"content_type": "text/plain"}'


@pytest.mark.parametrize(
    ("bucket", "key", "message"),
    [
        ("Bad_Bucket", "k", "invalid bucket: 'Bad_Bucket'"),
        ("bucket-1", "../k", "invalid key: '../k'"),
        ("bucket-1", "k.meta.json", "invalid key: 'k.meta.json'"),
    ],
)
def test_uc_data_obj_n1_invalid_names(tmp_path: Path, bucket: str, key: str, message: str) -> None:
    """UC-DATA-OBJ-N1: invalid bucket or key is bad input."""
    for store in _stores(tmp_path):
        calls: list[Callable[[], object]] = [
            partial(store.put_object, bucket, key, b"v", "text/plain"),
            partial(store.get_object, bucket, key),
        ]
        for call in calls:
            with pytest.raises(BadInput) as caught:
                call()
            assert str(caught.value) == message


def test_uc_data_obj_n1_missing_object_and_root(tmp_path: Path) -> None:
    """UC-DATA-OBJ-N1: a missing object or root is a missing resource."""
    for store in _stores(tmp_path):
        with pytest.raises(Missing) as caught:
            store.get_object("bucket-1", "absent")
        assert str(caught.value) == "object not found: bucket-1/absent"
    absent = tmp_path / "absent"
    store = FileObjectStore(str(absent))
    for call in (
        lambda: store.put_object("bucket-1", "k", b"v", "text/plain"),
        lambda: store.get_object("bucket-1", "k"),
    ):
        with pytest.raises(Missing) as missing:
            call()
        assert str(missing.value) == f"object root missing: {absent}"


@pytest.mark.parametrize("meta", [None, b"{bad", b"[]", b"{}", b'{"content_type": 1}'])
def test_file_object_store_malformed_metadata(tmp_path: Path, meta: bytes | None) -> None:
    store = FileObjectStore(str(tmp_path))
    store.put_object("bucket-1", "k", b"v", "text/plain")
    sidecar = tmp_path / "bucket-1" / "k.meta.json"
    if meta is None:
        sidecar.unlink()
    else:
        sidecar.write_bytes(meta)
    with pytest.raises(BadInput) as caught:
        store.get_object("bucket-1", "k")
    assert str(caught.value) == "malformed object metadata: bucket-1/k"


def test_file_object_store_write_failure_leaves_no_temp_file(tmp_path: Path) -> None:
    store = FileObjectStore(str(tmp_path))
    store.put_object("bucket-1", "a/b", b"v", "text/plain")
    with pytest.raises(BadInput) as caught:
        store.put_object("bucket-1", "a", b"v", "text/plain")
    assert str(caught.value) == "cannot write object: bucket-1/a"
    assert sorted(os.listdir(tmp_path / "bucket-1")) == ["a"]
    (tmp_path / "bucket-1" / "f").write_bytes(b"")
    with pytest.raises(BadInput):
        store.put_object("bucket-1", "f/x", b"v", "text/plain")


def test_file_object_store_temp_files_beside_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "no-such-temp-dir"))
    store = FileObjectStore(str(root))
    store.put_object("bucket-1", "deep/k", b"v", "text/plain")
    assert store.get_object("bucket-1", "deep/k").body == b"v"
