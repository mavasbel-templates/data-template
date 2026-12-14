"""Contract tests pinning CLI surface, adapter call shape and exact messages."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest

import data_template.cli as cli
from data_template.core import Item, ValidationError
from data_template.loader import Loader
from data_template.port import StoreError
from data_template.postgres import PostgresStore


def test_read_rows_skips_blank_lines_and_keeps_values(tmp_path: Path) -> None:
    rows = tmp_path / "rows.jsonl"
    rows.write_text(
        json.dumps({"name": "Ada", "ingest_run_id": 1})
        + "\n\n   \n"
        + json.dumps({"name": "Zoé", "ingest_run_id": 2})
        + "\n",
        encoding="utf-8",
    )
    assert cli.read_rows(str(rows)) == [
        {"name": "Ada", "ingest_run_id": 1},
        {"name": "Zoé", "ingest_run_id": 2},
    ]


def test_parse_args_help_names_program_and_flags(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.parse_args(["--help"])
    out = capsys.readouterr().out
    assert "usage: dataload" in out
    assert "Postgres connection string" in out
    assert "JSONL rows to load" in out
    assert "XX" not in out


def test_parse_args_reports_every_missing_required_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli.parse_args([])
    assert "the following arguments are required: --dsn, --file" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.parse_args(["--dsn", "d"])
    assert "the following arguments are required: --file" in capsys.readouterr().err


def test_main_uses_sys_argv_when_argv_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = tmp_path / "rows.jsonl"
    rows.write_text(json.dumps({"name": "Ada", "ingest_run_id": 1}) + "\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["dataload", "--dsn", "dsn-argv", "--file", str(rows)])
    recorded: list[str] = []

    def fake_store(dsn: str) -> PostgresStore:
        recorded.append(dsn)
        store = PostgresStore(dsn)
        store.add_items = lambda items: len(items)  # type: ignore[method-assign]
        return store

    monkeypatch.setattr(cli, "PostgresStore", fake_store)
    assert cli.main() == 0
    assert recorded == ["dsn-argv"]
    assert capsys.readouterr().out == "loaded 1 rows\n"


def test_main_builds_the_dsn_store_when_none_is_injected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = tmp_path / "rows.jsonl"
    rows.write_text(json.dumps({"name": "Ada", "ingest_run_id": 1}) + "\n", encoding="utf-8")
    recorded: list[str] = []

    def fake_store(dsn: str) -> PostgresStore:
        recorded.append(dsn)
        store = PostgresStore(dsn)
        store.add_items = lambda items: len(items)  # type: ignore[method-assign]
        return store

    monkeypatch.setattr(cli, "PostgresStore", fake_store)
    assert cli.main(["--dsn", "dsn-explicit", "--file", str(rows)], store=None) == 0
    assert recorded == ["dsn-explicit"]


def test_main_validation_error_message_and_stream(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope.jsonl"
    assert cli.main(["--dsn", "d", "--file", str(missing)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: cannot read rows: ")


def test_main_store_error_message_and_stream(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = tmp_path / "rows.jsonl"
    rows.write_text(json.dumps({"name": "Ada", "ingest_run_id": 1}) + "\n", encoding="utf-8")

    class FailingStore:
        def ping(self) -> bool:
            return True

        def add_items(self, items: Any) -> int:
            raise StoreError("duplicate key")

    assert cli.main(["--dsn", "d", "--file", str(rows)], store=FailingStore()) == 1  # type: ignore[arg-type]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "error: load failed: duplicate key\n"


def test_loader_empty_rows_message() -> None:
    class UnusedStore:
        def ping(self) -> bool:
            return True

        def add_items(self, items: Any) -> int:
            raise AssertionError("must not write")

    with pytest.raises(ValidationError) as caught:
        Loader(UnusedStore()).load([])
    assert str(caught.value) == "no rows to load"


def test_loader_propagates_store_error() -> None:
    class FailingStore:
        def ping(self) -> bool:
            return True

        def add_items(self, items: Any) -> int:
            raise StoreError("boom")

    with pytest.raises(StoreError) as caught:
        Loader(FailingStore()).load([{"name": "Ada", "ingest_run_id": 1}])
    assert str(caught.value) == "boom"


class _Cursor:
    def __init__(self, calls: list[tuple[str, Any]]) -> None:
        self.calls = calls

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def executemany(self, sql: str, rows: Any) -> None:
        self.calls.append(("executemany", (sql, list(rows))))


class _Conn:
    def __init__(self, calls: list[tuple[str, Any]]) -> None:
        self.calls = calls

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> _Cursor:
        self.calls.append(("execute", (sql, params)))
        return _Cursor(self.calls)

    def transaction(self) -> _Conn:
        self.calls.append(("transaction", None))
        return self

    def cursor(self) -> _Cursor:
        return _Cursor(self.calls)


def test_postgres_ping_pins_connect_timeout_and_select(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Any]] = []
    seen: list[tuple[str, dict[str, Any]]] = []

    def fake_connect(dsn: str, **kwargs: Any) -> _Conn:
        seen.append((dsn, kwargs))
        return _Conn(calls)

    monkeypatch.setattr(psycopg, "connect", fake_connect)
    assert PostgresStore("dsn").ping() is True
    assert seen == [("dsn", {"connect_timeout": 3})]
    assert calls == [("execute", ("SELECT 1", None))]


def test_postgres_add_items_pins_timeout_sql_and_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Any]] = []
    seen: list[tuple[str, dict[str, Any]]] = []

    def fake_connect(dsn: str, **kwargs: Any) -> _Conn:
        seen.append((dsn, kwargs))
        return _Conn(calls)

    monkeypatch.setattr(psycopg, "connect", fake_connect)
    items = [Item(ingest_run_id=7, name="Ada"), Item(ingest_run_id=7, name="Zoé")]
    assert PostgresStore("dsn").add_items(items) == 2
    assert seen == [("dsn", {"connect_timeout": 3})]
    assert calls == [
        ("transaction", None),
        (
            "executemany",
            (
                "INSERT INTO sample_item (ingest_run_id, name) VALUES (%s, %s)",
                [(7, "Ada"), (7, "Zoé")],
            ),
        ),
    ]


def test_postgres_add_items_wraps_error_text(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_connect(dsn: str, **kwargs: Any) -> _Conn:
        raise psycopg.OperationalError("server closed the connection")

    monkeypatch.setattr(psycopg, "connect", failing_connect)
    with pytest.raises(StoreError) as caught:
        PostgresStore("dsn").add_items([Item(ingest_run_id=1, name="Ada")])
    assert str(caught.value) == "server closed the connection"
