"""data-loader: application use case over the outbound port."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .core import Item, ValidationError, validate_row
from .port import Store, StoreError


class Loader:
    def __init__(self, store: Store) -> None:
        self._store = store

    def load(self, rows: Sequence[Mapping[str, object]]) -> int:
        # Validate every row before writing so a bad row leaves no partial load.
        items: list[Item] = [validate_row(row) for row in rows]
        if not items:
            raise ValidationError("no rows to load")
        try:
            return self._store.add_items(items)
        except StoreError:
            raise
