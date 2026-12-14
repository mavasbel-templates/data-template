"""data-loader-port: outbound contract. Abstraction types only."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .core import Item


class Store(Protocol):
    def ping(self) -> bool: ...

    def add_items(self, items: Sequence[Item]) -> int: ...


class StoreError(RuntimeError):
    """A write failed; the transaction rolled back with no partial artifact."""
