"""Unit tier: CLI inbound adapter over in-process fakes at every port."""

from __future__ import annotations

import datetime
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from data_template.adapters.cli import Deps, build_parser, run
from data_template.adapters.memory_object_store import MemoryObjectStore
from data_template.adapters.memory_store import MemoryStore
from data_template.core.errors import BadInput, Denied, Missing
from data_template.core.keys import etag
from data_template.core.secrets import Secret


class FakeSecrets:
    def get(self, name: str) -> Secret:
        if name == "DENIED":
            raise Denied("secret-denied path=denied")
        if name != "TOKEN":
            raise Missing(f"secret not found: {name}")
        return Secret("example-token-not-real")


class FakeSql:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, list[object]]] = []

    def execute(self, sql: str, params: Sequence[object]) -> int:
        if sql == "FAIL":
            raise BadInput("sql error: boom")
        self.calls.append(("execute", sql, list(params)))
        return len(params) // 2

    def query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]:
        self.calls.append(("query", sql, list(params)))
        return [{"n": 1, "at": datetime.date(2026, 1, 2)}]


class World:
    def __init__(self) -> None:
        self.store = MemoryStore()
        self.objects = MemoryObjectStore()
        self.sql = FakeSql()
        self.deps = Deps(
            store=lambda: self.store,
            secrets=FakeSecrets,
            sql=lambda: self.sql,
            objects=lambda: self.objects,
        )


ROWS = b'{"ingest_run_id": 1, "name": "placeholder-alpha"}\n{"ingest_run_id": 1, "name": "b"}\n'
INSERT = "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)"


def test_uc_data_01_load_file_and_object(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """UC-DATA-01: rows from a file or an object are validated, then inserted once."""
    world = World()
    rows = tmp_path / "rows.jsonl"
    rows.write_bytes(ROWS)
    assert run(["load", "--file", str(rows)], world.deps) == 0
    world.objects.put_object("bucket-1", "rows.jsonl", ROWS, "application/x-ndjson")
    assert run(["load", "--object", "bucket-1", "rows.jsonl"], world.deps) == 0
    params: list[object] = [1, "placeholder-alpha", 1, "b"]
    assert world.sql.calls == [("execute", INSERT, params)] * 2
    assert capsys.readouterr() == ("loaded 2 rows\nloaded 2 rows\n", "")


def test_uc_data_n1_load_failures(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-N1: invalid rows 2, missing file 3, missing object 3; nothing written."""
    world = World()
    bad = tmp_path / "bad.jsonl"
    bad.write_bytes(b'{"ingest_run_id": 1, "name": "x"}\n{"ingest_run_id": 0, "name": "y"}\n')
    assert run(["load", "--file", str(bad)], world.deps) == 2
    assert capsys.readouterr().err == "error: ingest_run_id must be positive\n"
    absent = tmp_path / "absent.jsonl"
    assert run(["load", "--file", str(absent)], world.deps) == 3
    assert capsys.readouterr().err == f"error: file missing: {absent}\n"
    assert run(["load", "--object", "bucket-1", "absent"], world.deps) == 3
    assert capsys.readouterr() == ("", "error: object not found: bucket-1/absent\n")
    assert world.sql.calls == []


def test_uc_data_store_01_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-STORE-01: store put/get/list/delete through the CLI."""
    world = World()
    assert run(["store", "put", "a/b", "value-é"], world.deps) == 0
    assert run(["store", "put", "c", "v"], world.deps) == 0
    assert run(["store", "get", "a/b"], world.deps) == 0
    assert run(["store", "list"], world.deps) == 0
    assert run(["store", "list", "a/"], world.deps) == 0
    assert run(["store", "delete", "c"], world.deps) == 0
    assert capsys.readouterr() == (
        "stored a/b\nstored c\nvalue-é\na/b\nc\na/b\ndeleted c\n",
        "",
    )
    assert world.store.get("a/b") == "value-é".encode()


def test_uc_data_store_n1_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-STORE-N1: invalid key 2, missing key 3, non-text value 2."""
    world = World()
    assert run(["store", "put", "../x", "v"], world.deps) == 2
    assert capsys.readouterr() == ("", "error: invalid key: '../x'\n")
    assert run(["store", "get", "absent"], world.deps) == 3
    assert capsys.readouterr() == ("", "error: key not found: absent\n")
    assert run(["store", "delete", "absent"], world.deps) == 3
    assert capsys.readouterr() == ("", "error: key not found: absent\n")
    world.store.put("bin", b"\xff")
    assert run(["store", "get", "bin"], world.deps) == 2
    assert capsys.readouterr() == ("", "error: value is not UTF-8 text: bin\n")


def test_uc_data_secrets_01_cli_prints_masked_only(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SECRETS-01: secret check prints the masked value only."""
    assert run(["secret", "check", "TOKEN"], World().deps) == 0
    out, err = capsys.readouterr()
    assert (out, err) == ("TOKEN=exam****\n", "")
    assert "example-token-not-real" not in out


def test_uc_data_secrets_n1_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SECRETS-N1: missing secret 3; denied path 4 with one audit line."""
    world = World()
    assert run(["secret", "check", "ABSENT"], world.deps) == 3
    assert capsys.readouterr() == ("", "error: secret not found: ABSENT\n")
    assert run(["secret", "check", "DENIED"], world.deps) == 4
    assert capsys.readouterr() == ("", "audit event=secret-denied path=denied\n")


def test_uc_data_obj_01_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-OBJ-01: object put prints the etag; get writes the body and prints the type."""
    world = World()
    source = tmp_path / "in.bin"
    source.write_bytes(b"body")
    out = tmp_path / "out.bin"
    assert run(["object", "put", "bucket-1", "k", str(source)], world.deps) == 0
    assert run(["object", "get", "bucket-1", "k", str(out)], world.deps) == 0
    assert (
        run(
            ["object", "put", "bucket-1", "t", str(source), "--content-type", "text/plain"],
            world.deps,
        )
        == 0
    )
    assert run(["object", "get", "bucket-1", "t", str(out)], world.deps) == 0
    digest = etag(b"body")
    assert capsys.readouterr() == (
        f"{digest}\napplication/octet-stream {digest}\n{digest}\ntext/plain {digest}\n",
        "",
    )
    assert out.read_bytes() == b"body"


def test_uc_data_obj_n1_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-OBJ-N1: invalid bucket 2, missing source 3, missing object 3, unwritable out 3."""
    world = World()
    source = tmp_path / "in.bin"
    source.write_bytes(b"body")
    assert run(["object", "put", "Bad_Bucket", "k", str(source)], world.deps) == 2
    assert capsys.readouterr() == ("", "error: invalid bucket: 'Bad_Bucket'\n")
    absent = tmp_path / "absent"
    assert run(["object", "put", "bucket-1", "k", str(absent)], world.deps) == 3
    assert capsys.readouterr() == ("", f"error: file missing: {absent}\n")
    assert run(["object", "get", "bucket-1", "k", str(tmp_path / "o")], world.deps) == 3
    assert capsys.readouterr() == ("", "error: object not found: bucket-1/k\n")
    world.objects.put_object("bucket-1", "k", b"x", "text/plain")
    target = tmp_path / "no-dir" / "o"
    assert run(["object", "get", "bucket-1", "k", str(target)], world.deps) == 3
    assert capsys.readouterr() == ("", f"error: cannot write file: {target}\n")


def test_uc_data_sql_01_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SQL-01: sql execute prints the rowcount; query prints JSON rows."""
    world = World()
    assert run(["sql", "execute", "INSERT ?", "a", "b"], world.deps) == 0
    assert run(["sql", "query", "SELECT ?", "x"], world.deps) == 0
    assert run(["sql", "query", "SELECT 1"], world.deps) == 0
    rows = json.dumps([{"n": 1, "at": "2026-01-02"}])
    assert capsys.readouterr() == (f"1\n{rows}\n{rows}\n", "")
    assert world.sql.calls == [
        ("execute", "INSERT ?", ["a", "b"]),
        ("query", "SELECT ?", ["x"]),
        ("query", "SELECT 1", []),
    ]


def test_uc_data_sql_n1_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SQL-N1: an SQL error exits 2 with the message."""
    assert run(["sql", "execute", "FAIL"], World().deps) == 2
    assert capsys.readouterr() == ("", "error: sql error: boom\n")


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ([], "the following arguments are required: command"),
        (["store"], "the following arguments are required: op"),
        (["secret"], "the following arguments are required: op"),
        (["object"], "the following arguments are required: op"),
        (["sql"], "the following arguments are required: op"),
        (["load"], "one of the arguments --file --object is required"),
        (["load", "--object", "b"], "argument --object: expected 2 arguments"),
        (["load", "--file", "f", "--object", "b", "k"], "not allowed with argument"),
    ],
)
def test_cli_usage_errors_exit_2(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        run(argv, World().deps)
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("usage: dataload")
    assert message in err


def test_parser_program_name() -> None:
    assert build_parser().prog == "dataload"
