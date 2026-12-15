"""SqlPort: parameterised SQL with ``?`` placeholders; never string interpolation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class SqlPort(Protocol):
    def execute(self, sql: str, params: Sequence[object]) -> int: ...

    def query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]: ...
