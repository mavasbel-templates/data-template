"""MemoryStore: StorePort held in a dict."""

from __future__ import annotations

from data_template.core.keys import validate_key


class MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self._data.get(validate_key(key))

    def put(self, key: str, value: bytes) -> None:
        self._data[validate_key(key)] = value

    def delete(self, key: str) -> bool:
        return self._data.pop(validate_key(key), None) is not None

    def list(self, prefix: str) -> list[str]:
        return sorted(key for key in self._data if key.startswith(prefix))
