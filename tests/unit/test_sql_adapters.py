"""Unit tier: SqlPort adapters (SqliteSql on a tmp_path file, PostgresSql on a fake driver)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from data_template.adapters.postgres_sql import PostgresSql, to_pyformat
from data_template.adapters.sqlite_sql import SqliteSql
from data_template.core.errors import BadInput, Missing
from data_template.core.secrets import Secret
from data_template.ports.sql_port import SqlPort

SCHEMA = (
    "CREATE TABLE ingest_run (id INTEGER PRIMARY KEY)",
    "CREATE TABLE sample_item (ingest_run_id INTEGER NOT NULL REFERENCES ingest_run (id), "
    "name TEXT NOT NULL, UNIQUE (ingest_run_id, name))",
    "INSERT INTO ingest_run (id) VALUES (1)",
)


def _sqlite(tmp_path: Path) -> SqlPort:
    sql = SqliteSql(str(tmp_path / "data.sqlite3"))
    for statement in SCHEMA:
        sql.execute(statement, [])
    return sql


def test_uc_data_sql_01_sqlite_execute_and_query(tmp_path: Path) -> None:
    """UC-DATA-SQL-01: parameterised insert and query return rowcount and row maps."""
    sql = _sqlite(tmp_path)
    insert = "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)"
    assert sql.execute(insert, [1, "a", 1, "b"]) == 2
    assert sql.query(
        "SELECT ingest_run_id, name FROM sample_item WHERE name > ? ORDER BY name", [""]
    ) == [
        {"ingest_run_id": 1, "name": "a"},
        {"ingest_run_id": 1, "name": "b"},
    ]
    assert sql.query("SELECT name FROM sample_item WHERE name = ?", ["zzz"]) == []


def test_uc_data_sql_n1_sqlite_errors(tmp_path: Path) -> None:
    """UC-DATA-SQL-N1: SQL errors are bad input with no partial write; unreachable is missing."""
    sql = _sqlite(tmp_path)
    with pytest.raises(BadInput) as orphan:
        sql.execute(
            "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)", [1, "ok", 9, "x"]
        )
    assert str(orphan.value) == "sql error: FOREIGN KEY constraint failed"
    assert sql.query("SELECT count(*) AS n FROM sample_item", []) == [{"n": 0}]
    with pytest.raises(BadInput) as bad_query:
        sql.query("SELECT nope FROM sample_item", [])
    assert str(bad_query.value) == "sql error: no such column: nope"
    absent = tmp_path / "no-dir" / "x.sqlite3"
    for call in (
        lambda: SqliteSql(str(absent)).execute("SELECT 1", []),
        lambda: SqliteSql(str(absent)).query("SELECT 1", []),
    ):
        with pytest.raises(Missing) as missing:
            call()
        assert str(missing.value) == f"database unreachable: {absent}"


def test_to_pyformat_escapes_percent_and_maps_placeholders() -> None:
    assert to_pyformat("SELECT '%' || ? WHERE a = ?") == "SELECT '%%' || %s WHERE a = %s"


class _Cursor:
    rowcount = 5

    def fetchall(self) -> list[dict[str, object]]:
        return [{"one": 1}]


class _Conn:
    def __init__(self, calls: list[tuple[str, tuple[object, ...]]], fail: bool) -> None:
        self.calls = calls
        self.fail = fail

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[object, ...]) -> _Cursor:
        if self.fail:
            raise psycopg.errors.UniqueViolation("duplicate key")
        self.calls.append((sql, params))
        return _Cursor()


def _fake_driver(
    monkeypatch: pytest.MonkeyPatch, fail: bool = False
) -> tuple[list[tuple[str, dict[str, Any]]], list[tuple[str, tuple[object, ...]]]]:
    connects: list[tuple[str, dict[str, Any]]] = []
    calls: list[tuple[str, tuple[object, ...]]] = []

    def connect(dsn: str, **kwargs: Any) -> _Conn:
        connects.append((dsn, kwargs))
        return _Conn(calls, fail)

    monkeypatch.setattr(psycopg, "connect", connect)
    return connects, calls


def test_uc_data_sql_01_postgres_adapter_passes_secret_and_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UC-DATA-SQL-01: PostgresSql connects with the revealed secret and translated params."""
    connects, calls = _fake_driver(monkeypatch)
    sql = PostgresSql("postgresql://user@host/db", Secret("example-token-not-real"))
    assert sql.execute("INSERT INTO t VALUES (?)", ["a"]) == 5
    assert sql.query("SELECT ? AS one", [1]) == [{"one": 1}]
    expected = {"password": "example-token-not-real", "connect_timeout": 3, "row_factory": dict_row}
    assert connects == [("postgresql://user@host/db", expected)] * 2
    assert calls == [("INSERT INTO t VALUES (%s)", ("a",)), ("SELECT %s AS one", (1,))]


def test_uc_data_sql_n1_postgres_adapter_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """UC-DATA-SQL-N1: driver SQL errors are bad input; connection failure is missing."""
    _fake_driver(monkeypatch, fail=True)
    sql = PostgresSql("dsn", Secret("example-token-not-real"))
    for call in (lambda: sql.execute("X", []), lambda: sql.query("X", [])):
        with pytest.raises(BadInput) as bad:
            call()
        assert str(bad.value) == "sql error: duplicate key"

    def refuse(dsn: str, **kwargs: Any) -> _Conn:
        raise psycopg.OperationalError("connection refused for example-token-not-real")

    monkeypatch.setattr(psycopg, "connect", refuse)
    for call in (lambda: sql.execute("X", []), lambda: sql.query("X", [])):
        with pytest.raises(Missing) as missing:
            call()
        assert str(missing.value) == "database unreachable"
