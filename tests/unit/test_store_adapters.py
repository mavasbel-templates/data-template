"""Unit tier: StorePort adapters (FileStore on pytest's tmp_path, MemoryStore)."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from data_template.adapters.file_store import FileStore
from data_template.adapters.memory_store import MemoryStore
from data_template.core.errors import BadInput, Missing
from data_template.ports.store_port import StorePort


def _stores(tmp_path: Path) -> list[StorePort]:
    return [FileStore(str(tmp_path)), MemoryStore()]


def test_uc_data_store_01_round_trip(tmp_path: Path) -> None:
    """UC-DATA-STORE-01: put, get, list by prefix, overwrite and delete."""
    for store in _stores(tmp_path):
        assert store.get("a/b/c") is None
        store.put("a/b/c", b"one")
        store.put("a/b/c", b"two")
        store.put("a/x", b"x")
        store.put("b", b"")
        assert store.get("a/b/c") == b"two"
        assert store.get("b") == b""
        assert store.list("") == ["a/b/c", "a/x", "b"]
        assert store.list("a/") == ["a/b/c", "a/x"]
        assert store.list("zz") == []
        assert store.delete("a/x") is True
        assert store.delete("a/x") is False
        assert store.list("") == ["a/b/c", "b"]


@pytest.mark.parametrize("key", ["../escape", "a/./b", ""])
def test_uc_data_store_n1_invalid_key(tmp_path: Path, key: str) -> None:
    """UC-DATA-STORE-N1: invalid keys are bad input on every operation."""
    for store in _stores(tmp_path):
        calls: list[Callable[[], object]] = [
            partial(store.get, key),
            partial(store.put, key, b"v"),
            partial(store.delete, key),
        ]
        for call in calls:
            with pytest.raises(BadInput) as caught:
                call()
            assert str(caught.value) == f"invalid key: {key!r}"


def test_uc_data_store_n1_root_missing(tmp_path: Path) -> None:
    """UC-DATA-STORE-N1: a missing root is a missing resource on every operation."""
    missing = tmp_path / "absent"
    store = FileStore(str(missing))
    for call in (
        lambda: store.get("k"),
        lambda: store.put("k", b"v"),
        lambda: store.delete("k"),
        lambda: store.list(""),
    ):
        with pytest.raises(Missing) as caught:
            call()
        assert str(caught.value) == f"store root missing: {missing}"
    root_file = tmp_path / "file"
    root_file.write_bytes(b"")
    with pytest.raises(Missing):
        FileStore(str(root_file)).list("")


def test_file_store_key_under_a_file_cannot_be_written(tmp_path: Path) -> None:
    store = FileStore(str(tmp_path))
    store.put("a", b"file")
    with pytest.raises(BadInput) as caught:
        store.put("a/b", b"v")
    assert str(caught.value) == "cannot write key: 'a/b'"
    assert store.get("a/b") is None
    assert store.delete("a/b") is False


def test_file_store_failed_replace_leaves_no_temp_file(tmp_path: Path) -> None:
    store = FileStore(str(tmp_path))
    store.put("a/b", b"v")
    with pytest.raises(BadInput) as caught:
        store.put("a", b"over a directory")
    assert str(caught.value) == "cannot write key: 'a'"
    assert sorted(os.listdir(tmp_path)) == ["a"]
    assert sorted(os.listdir(tmp_path / "a")) == ["b"]
    assert store.get("a") is None
    assert store.delete("a") is False
    assert store.list("") == ["a/b"]


def test_file_store_writes_temp_file_beside_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "no-such-temp-dir"))
    FileStore(str(root)).put("k", b"v")
    assert (root / "k").read_bytes() == b"v"
    assert os.listdir(root) == ["k"]
