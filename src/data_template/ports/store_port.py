"""StorePort: key-value persistence."""

from __future__ import annotations

from typing import Protocol


class StorePort(Protocol):
    def get(self, key: str) -> bytes | None: ...

    def put(self, key: str, value: bytes) -> None: ...

    def delete(self, key: str) -> bool: ...

    def list(self, prefix: str) -> list[str]: ...
