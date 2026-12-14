"""data-loader adapter: Postgres implementation of the Store port."""

from __future__ import annotations

from collections.abc import Sequence

import psycopg

from .core import Item
from .port import StoreError


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def ping(self) -> bool:
        try:
            with psycopg.connect(self._dsn, connect_timeout=3) as conn:
                conn.execute("SELECT 1")  # pragma: no mutate  # SQL keywords are case-insensitive
        except psycopg.Error:
            return False
        return True

    def add_items(self, items: Sequence[Item]) -> int:
        try:
            with psycopg.connect(self._dsn, connect_timeout=3) as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        # pragma: no mutate (SQL keywords are case-insensitive)
                        cur.executemany(
                            "INSERT INTO sample_item (ingest_run_id, name) VALUES (%s, %s)",
                            [(item.ingest_run_id, item.name) for item in items],
                        )
        except psycopg.Error as error:
            raise StoreError(str(error)) from error
        return len(items)
