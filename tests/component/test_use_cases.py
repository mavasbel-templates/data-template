"""Component tier: one scenario per use case through the CLI, with fakes at every port."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from data_template.adapters.cli import Deps, run
from data_template.core.errors import BadInput, Denied, Missing
from data_template.core.keys import StoredObject, etag
from data_template.core.secrets import Secret
from data_template.ports.persistence_port import IngestRunRecord, SampleItemRecord


class FakeStore:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.data.get(key)

    def put(self, key: str, value: bytes) -> None:
        if key.startswith(".."):
            raise BadInput(f"invalid key: {key!r}")
        self.data[key] = value

    def delete(self, key: str) -> bool:
        return self.data.pop(key, None) is not None

    def list(self, prefix: str) -> list[str]:
        return sorted(k for k in self.data if k.startswith(prefix))


class FakeSecrets:
    def get(self, name: str) -> Secret:
        if name.startswith("denied/"):
            raise Denied("secret-denied path=denied")
        if name == "TOKEN":
            return Secret("example-token-not-real")
        raise Missing(f"secret not found: {name}")


class FakeSql:
    def __init__(self, unreachable: bool = False) -> None:
        self.unreachable = unreachable
        self.executed: list[tuple[str, list[object]]] = []

    def execute(self, sql: str, params: Sequence[object]) -> int:
        if self.unreachable:
            raise Missing("database unreachable")
        self.executed.append((sql, list(params)))
        return len(params) // 2

    def query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]:
        if self.unreachable:
            raise Missing("database unreachable")
        return [{"one": 1}]


class FakeObjects:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> str:
        self.objects[(bucket, key)] = (body, content_type)
        return etag(body)

    def get_object(self, bucket: str, key: str) -> StoredObject:
        if (bucket, key) not in self.objects:
            raise Missing(f"object not found: {bucket}/{key}")
        body, content_type = self.objects[(bucket, key)]
        return StoredObject(body, content_type, etag(body))


class FakePersistence:
    def __init__(self, unreachable: bool = False) -> None:
        self.unreachable = unreachable
        self.runs: list[IngestRunRecord] = []
        self.items: list[SampleItemRecord] = []

    def create_run(self, source_ref: str) -> IngestRunRecord:
        if self.unreachable:
            raise Missing("database unreachable")
        record = IngestRunRecord(source_ref=source_ref, id=len(self.runs) + 1)
        self.runs.append(record)
        return record

    def save_items(self, items: Sequence[SampleItemRecord]) -> int:
        if self.unreachable:
            raise Missing("database unreachable")
        if any(item.name == "dup" for item in items) and any(
            item.name == "dup" for item in self.items
        ):
            raise BadInput("sql error: duplicate key value violates unique constraint")
        self.items.extend(items)
        return len(items)

    def list_items(self, ingest_run_id: int | None = None) -> list[SampleItemRecord]:
        if ingest_run_id is None:
            return list(self.items)
        return [item for item in self.items if item.ingest_run_id == ingest_run_id]


class FakeMigrations:
    def __init__(self, unreachable: bool = False) -> None:
        self.unreachable = unreachable
        self.applied: list[tuple[str, bool]] = []
        self.checked = 0

    def migrate(self, revision: str, downgrade: bool) -> None:
        if self.unreachable:
            raise Missing("database unreachable")
        self.applied.append((revision, downgrade))

    def check_schema(self) -> None:
        if self.unreachable:
            raise Missing("database unreachable")
        self.checked += 1


class World:
    def __init__(self, unreachable: bool = False) -> None:
        self.store = FakeStore()
        self.sql = FakeSql(unreachable)
        self.objects = FakeObjects()
        self.persistence = FakePersistence(unreachable)
        self.migrations = FakeMigrations(unreachable)
        self.deps = Deps(
            store=lambda: self.store,
            secrets=FakeSecrets,
            sql=lambda: self.sql,
            objects=lambda: self.objects,
            persistence=lambda: self.persistence,
            migrate=self.migrations.migrate,
            check_schema=self.migrations.check_schema,
        )


ROWS = b'{"ingest_run_id": 1, "name": "placeholder-alpha"}\n'


def test_uc_data_01_load_from_object(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-01: rows read from an object are validated and saved through PersistencePort."""
    world = World()
    world.objects.put_object("rows-bucket", "rows.jsonl", ROWS, "application/x-ndjson")
    assert run(["load", "--object", "rows-bucket", "rows.jsonl"], world.deps) == 0
    assert world.persistence.items == [SampleItemRecord(ingest_run_id=1, name="placeholder-alpha")]
    assert world.sql.executed == []
    assert capsys.readouterr().out == "loaded 1 rows\n"


def test_uc_data_orm_01_component_runs_items_migrations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """UC-DATA-ORM-01: component scenario through the CLI with fake persistence and migrations."""
    world = World()
    assert run(["runs", "create", "component-run"], world.deps) == 0
    assert world.persistence.runs == [IngestRunRecord(source_ref="component-run", id=1)]
    assert run(["migrate"], world.deps) == 0
    assert run(["migrate", "--to", "base", "--downgrade"], world.deps) == 0
    assert run(["migrate", "--check"], world.deps) == 0
    assert world.migrations.applied == [("head", False), ("base", True)]
    assert world.migrations.checked == 1
    assert capsys.readouterr().out == (
        "created run 1\nmigrated to head\nmigrated to base\nschema ok\n"
    )


def test_uc_data_orm_n1_component_persistence_failures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """UC-DATA-ORM-N1: unreachable persistence and duplicate rows exit 3 and 2; nothing partial."""
    world = World()
    assert run(["runs", "create", "component-run"], world.deps) == 0
    rows = tmp_path / "rows.jsonl"
    rows.write_bytes(b'{"ingest_run_id": 1, "name": "dup"}\n')
    assert run(["load", "--file", str(rows)], world.deps) == 0
    assert run(["load", "--file", str(rows)], world.deps) == 2
    assert capsys.readouterr().err == (
        "error: sql error: duplicate key value violates unique constraint\n"
    )
    assert run(["runs", "create", "x"], World(unreachable=True).deps) == 3
    assert run(["migrate"], World(unreachable=True).deps) == 3
    assert run(["migrate", "--check"], World(unreachable=True).deps) == 3
    assert capsys.readouterr().err == (
        "error: database unreachable\nerror: database unreachable\nerror: database unreachable\n"
    )


def test_uc_data_n1_invalid_row_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """UC-DATA-N1: one invalid row rejects the whole file; unreachable database exits 3."""
    world = World()
    rows = tmp_path / "rows.jsonl"
    rows.write_bytes(ROWS + b'{"ingest_run_id": 1, "name": ""}\n')
    assert run(["load", "--file", str(rows)], world.deps) == 2
    assert world.persistence.items == []
    rows.write_bytes(ROWS)
    assert run(["load", "--file", str(rows)], World(unreachable=True).deps) == 3
    assert capsys.readouterr().err == (
        "error: name must not be empty or blank\nerror: database unreachable\n"
    )


def test_uc_data_store_01(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-STORE-01: put then get through the StorePort."""
    world = World()
    assert run(["store", "put", "k", "v"], world.deps) == 0
    assert run(["store", "get", "k"], world.deps) == 0
    assert capsys.readouterr().out == "stored k\nv\n"


def test_uc_data_store_n1(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-STORE-N1: invalid key 2; missing key 3."""
    world = World()
    assert run(["store", "put", "../k", "v"], world.deps) == 2
    assert run(["store", "get", "absent"], world.deps) == 3
    assert capsys.readouterr().err == ("error: invalid key: '../k'\nerror: key not found: absent\n")


def test_uc_data_secrets_01(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SECRETS-01: the CLI prints the masked secret only."""
    assert run(["secret", "check", "TOKEN"], World().deps) == 0
    assert capsys.readouterr().out == "TOKEN=exam****\n"


def test_uc_data_secrets_n1(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SECRETS-N1: denied path 4 with an audit line; missing secret 3."""
    world = World()
    assert run(["secret", "check", "denied/x#k"], world.deps) == 4
    assert run(["secret", "check", "ABSENT"], world.deps) == 3
    assert capsys.readouterr().err == (
        "audit event=secret-denied path=denied\nerror: secret not found: ABSENT\n"
    )


def test_uc_data_obj_01(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-OBJ-01: object put prints the etag; get writes the body."""
    world = World()
    source = tmp_path / "in"
    source.write_bytes(b"abc")
    out = tmp_path / "out"
    assert run(["object", "put", "abc", "k", str(source)], world.deps) == 0
    assert run(["object", "get", "abc", "k", str(out)], world.deps) == 0
    assert capsys.readouterr().out == f"{etag(b'abc')}\napplication/octet-stream {etag(b'abc')}\n"
    assert out.read_bytes() == b"abc"


def test_uc_data_obj_n1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-OBJ-N1: a missing object exits 3."""
    assert run(["object", "get", "abc", "k", str(tmp_path / "o")], World().deps) == 3
    assert capsys.readouterr().err == "error: object not found: abc/k\n"


def test_uc_data_sql_01(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SQL-01: query prints JSON row maps."""
    assert run(["sql", "query", "SELECT 1 AS one"], World().deps) == 0
    assert capsys.readouterr().out == '[{"one": 1}]\n'


def test_uc_data_sql_n1(capsys: pytest.CaptureFixture[str]) -> None:
    """UC-DATA-SQL-N1: an unreachable database exits 3."""
    assert run(["sql", "execute", "SELECT 1"], World(unreachable=True).deps) == 3
    assert capsys.readouterr().err == "error: database unreachable\n"
