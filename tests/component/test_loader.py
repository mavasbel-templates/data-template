from __future__ import annotations

from collections.abc import Sequence

import pytest

from data_template.core import Item, ValidationError
from data_template.loader import Loader
from data_template.port import Store, StoreError


class FakeStore:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.added: list[Item] = []

    def ping(self) -> bool:
        return True

    def add_items(self, items: Sequence[Item]) -> int:
        if self.fail:
            raise StoreError("duplicate key")
        self.added.extend(items)
        return len(items)


def test_load_validates_then_writes() -> None:
    """UC-DATA-01: valid rows validate, then write once."""
    store = FakeStore()
    loader = Loader(store)
    assert loader.load([{"name": "Ada", "ingest_run_id": 1}]) == 1
    assert store.added == [Item(ingest_run_id=1, name="Ada")]


def test_invalid_row_writes_nothing() -> None:
    store = FakeStore()
    loader = Loader(store)
    with pytest.raises(ValidationError):
        loader.load([{"name": "Ada", "ingest_run_id": 1}, {"name": ""}])
    assert store.added == []


def test_empty_input_is_rejected() -> None:
    with pytest.raises(ValidationError, match="no rows"):
        Loader(FakeStore()).load([])


def test_store_error_is_propagated_without_partial_write() -> None:
    store = FakeStore(fail=True)
    with pytest.raises(StoreError):
        Loader(store).load([{"name": "Ada", "ingest_run_id": 1}])
    assert store.added == []


def test_fake_store_satisfies_port() -> None:
    store: Store = FakeStore()
    assert store.ping() is True
