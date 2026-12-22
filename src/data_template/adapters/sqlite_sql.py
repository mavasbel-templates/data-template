"""SqliteSql: SqlPort on a SQLite file (standard library sqlite3)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing

from data_template.core.errors import BadInput, Missing


class SqliteSql:
    def __init__(self, path: str) -> None:
        self._path = path

    def _connect(self) -> sqlite3.Connection:
        try:
            conn = sqlite3.connect(self._path)
        except sqlite3.Error as error:
            raise Missing(f"database unreachable: {self._path}") from error
        conn.row_factory = sqlite3.Row
        # Equivalent case mutants: SQLite pragma names and values are case-insensitive.
        conn.execute("PRAGMA foreign_keys = ON")  # pragma: no mutate
        return conn

    def execute(self, sql: str, params: Sequence[object]) -> int:
        with closing(self._connect()) as conn:
            try:
                with conn:
                    return conn.execute(sql, tuple(params)).rowcount
            except sqlite3.Error as error:
                raise BadInput(f"sql error: {error}") from error

    def query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]:
        with closing(self._connect()) as conn:
            try:
                return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]
            except sqlite3.Error as error:
                raise BadInput(f"sql error: {error}") from error
