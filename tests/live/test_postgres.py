from __future__ import annotations

import os
from uuid import uuid4

import psycopg
import pytest

from data_template.core import Item
from data_template.port import StoreError
from data_template.postgres import PostgresStore

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://template_admin:template_admin@localhost:55432/template_db"
)
READONLY_URL = os.environ.get(
    "READONLY_URL", "postgresql://template_reader:template_reader@localhost:55432/template_db"
)

pytestmark = pytest.mark.live


def test_ping_true_and_select_one() -> None:
    store = PostgresStore(DATABASE_URL)
    assert store.ping() is True
    with psycopg.connect(DATABASE_URL) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_ping_false_on_unreachable_database() -> None:
    store = PostgresStore("postgresql://nobody:nobody@127.0.0.1:1/none")
    assert store.ping() is False


def test_add_items_and_readonly_role_cannot_write() -> None:
    store = PostgresStore(DATABASE_URL)
    unique = f"live-item-{uuid4().hex}"
    with psycopg.connect(DATABASE_URL) as conn:
        run_id = conn.execute(
            "INSERT INTO ingest_run (source_ref) VALUES ('live-test') RETURNING id"
        ).fetchone()
        assert run_id is not None
        ingest_run_id = int(run_id[0])
    assert store.add_items([Item(ingest_run_id=ingest_run_id, name=unique)]) == 1
    with psycopg.connect(READONLY_URL) as conn:
        found = conn.execute(
            "SELECT count(*) FROM sample_item WHERE name = %s", (unique,)
        ).fetchone()
        assert found == (1,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO sample_item (ingest_run_id, name) VALUES (%s, 'denied')",
                (ingest_run_id,),
            )


def test_duplicate_and_orphan_and_null_are_rejected_without_partial_write() -> None:
    store = PostgresStore(DATABASE_URL)
    tag = uuid4().hex
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute(
            "INSERT INTO ingest_run (source_ref) VALUES ('negative-test') RETURNING id"
        ).fetchone()
        assert row is not None
        ingest_run_id = int(row[0])
        conn.execute(
            "INSERT INTO sample_item (ingest_run_id, name) VALUES (%s, %s)",
            (ingest_run_id, f"dup-{tag}"),
        )
    with pytest.raises(StoreError):
        store.add_items([Item(ingest_run_id=ingest_run_id, name=f"dup-{tag}")])
    with pytest.raises(StoreError):
        store.add_items([Item(ingest_run_id=999_999_999, name=f"orphan-{tag}")])
    with pytest.raises(StoreError):
        store.add_items([Item(ingest_run_id=ingest_run_id, name="   ")])
    with psycopg.connect(DATABASE_URL) as conn:
        assert conn.execute(
            "SELECT count(*) FROM sample_item WHERE name IN (%s, %s, %s)",
            (f"dup-{tag}", f"orphan-{tag}", "   "),
        ).fetchone() == (1,)
