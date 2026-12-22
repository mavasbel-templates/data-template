"""PostgresSql: SqlPort on Postgres (psycopg); the password arrives as a masked Secret."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg.rows import dict_row

from data_template.core.errors import BadInput, Missing
from data_template.core.secrets import Secret


def to_pyformat(sql: str) -> str:
    """Translate the port's ``?`` placeholders to psycopg's ``%s``."""
    return sql.replace("%", "%%").replace("?", "%s")


class PostgresSql:
    def __init__(self, dsn: str, password: Secret) -> None:
        self._dsn = dsn
        self._password = password

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        try:
            return psycopg.connect(
                self._dsn,
                password=self._password.reveal(),
                connect_timeout=3,
                row_factory=dict_row,
            )
        except psycopg.Error as error:
            raise Missing("database unreachable") from error

    def execute(self, sql: str, params: Sequence[object]) -> int:
        with self._connect() as conn:
            try:
                return conn.execute(to_pyformat(sql), tuple(params)).rowcount
            except psycopg.Error as error:
                raise BadInput(f"sql error: {error}") from error

    def query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]:
        with self._connect() as conn:
            try:
                return list(conn.execute(to_pyformat(sql), tuple(params)).fetchall())
            except psycopg.Error as error:
                raise BadInput(f"sql error: {error}") from error
