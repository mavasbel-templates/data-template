"""Live tier: real file system, real SQLite and the compose Postgres (run init-db.sh first)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from data_template.adapters.env_file_secrets import EnvFileSecrets
from data_template.adapters.file_object_store import FileObjectStore
from data_template.adapters.file_store import FileStore
from data_template.adapters.postgres_sql import PostgresSql
from data_template.adapters.sqlite_sql import SqliteSql
from data_template.adapters.vault_shape_secrets import VaultShapeSecrets
from data_template.composition import main
from data_template.core.errors import BadInput, Denied, Missing
from data_template.core.secrets import Secret
from data_template.persistence.alembic_runner import check_schema, migrate
from data_template.persistence.sqlmodel_persistence import (
    SqlModelPersistence,
    postgres_engine,
    sqlite_engine,
)
from data_template.ports.persistence_port import SampleItemRecord

pytestmark = pytest.mark.live

ROOT = Path(__file__).resolve().parents[2]
# Password-free DSNs; the passwords come through SecretsPort. The compose values are
# fabricated local-only placeholders (compose.yaml, init-db.sh).
DATABASE_URL = os.environ.get(
    "LIVE_DATABASE_URL", "postgresql://template_admin@localhost:55432/template_db"
)
READONLY_URL = os.environ.get(
    "LIVE_READONLY_URL", "postgresql://template_reader@localhost:55432/template_db"
)
LIVE_SECRETS = "PG_PASSWORD=template_admin\nPG_READER_PASSWORD=template_reader\n"


@pytest.fixture
def secrets_file(tmp_path: Path) -> Path:
    path = tmp_path / "live.env"
    path.write_text(LIVE_SECRETS, encoding="utf-8")
    return path


def _admin(secrets_file: Path) -> PostgresSql:
    return PostgresSql(DATABASE_URL, EnvFileSecrets(str(secrets_file)).get("PG_PASSWORD"))


def _run_id(sql: PostgresSql, source: str) -> int:
    rows = sql.query("INSERT INTO ingest_run (source_ref) VALUES (?) RETURNING id", [source])
    return int(str(rows[0]["id"]))


# --- UC-DATA-STORE / UC-DATA-OBJ on the real file system --------------------------------


def test_uc_data_store_01_real_fs(tmp_path: Path) -> None:
    """UC-DATA-STORE-01: FileStore writes atomically and lists real files only."""
    store = FileStore(str(tmp_path))
    store.put("a/b", b"v")
    store.put("a/b", b"w")
    assert store.get("a/b") == b"w"
    assert store.list("a") == ["a/b"]
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["a", "b"]


def test_uc_data_store_n1_real_fs(tmp_path: Path) -> None:
    """UC-DATA-STORE-N1: missing root 3; traversal key 2."""
    with pytest.raises(Missing):
        FileStore(str(tmp_path / "absent")).list("")
    with pytest.raises(BadInput):
        FileStore(str(tmp_path)).put("../escape", b"v")
    assert list(tmp_path.parent.glob("escape")) == []


def test_uc_data_obj_01_real_fs(tmp_path: Path) -> None:
    """UC-DATA-OBJ-01: FileObjectStore round trip with a sidecar content type."""
    store = FileObjectStore(str(tmp_path))
    tag = store.put_object("rows-bucket", "in/rows.jsonl", b"{}\n", "application/x-ndjson")
    assert store.get_object("rows-bucket", "in/rows.jsonl") == (
        b"{}\n",
        "application/x-ndjson",
        tag,
    )


def test_uc_data_obj_n1_real_fs(tmp_path: Path) -> None:
    """UC-DATA-OBJ-N1: missing object 3; invalid bucket 2."""
    store = FileObjectStore(str(tmp_path))
    with pytest.raises(Missing):
        store.get_object("rows-bucket", "absent")
    with pytest.raises(BadInput):
        store.put_object("No_Bucket", "k", b"", "text/plain")


# --- UC-DATA-SECRETS on real files --------------------------------------------------------


def test_uc_data_secrets_01_real_files(tmp_path: Path, secrets_file: Path) -> None:
    """UC-DATA-SECRETS-01: env-file and vault-shape files read from disk, masked."""
    assert str(EnvFileSecrets(str(secrets_file)).get("PG_READER_PASSWORD")) == "temp****"
    vault = tmp_path / "vault.json"
    vault.write_text(
        json.dumps({"db/app": {"data": {"data": {"password": "example-token-not-real"}}}}),
        encoding="utf-8",
    )
    secret = VaultShapeSecrets(str(vault), ["db/app"]).get("db/app#password")
    assert secret.reveal() == "example-token-not-real"


def test_uc_data_secrets_n1_real_files(tmp_path: Path) -> None:
    """UC-DATA-SECRETS-N1: missing file 3; denied path 4 before the file is read."""
    with pytest.raises(Missing):
        EnvFileSecrets(str(tmp_path / "absent.env")).get("A")
    with pytest.raises(Denied):
        VaultShapeSecrets(str(tmp_path / "absent.json"), []).get("db/app#password")


# --- UC-DATA-SQL on real SQLite ------------------------------------------------------------


def test_uc_data_sql_01_real_sqlite(tmp_path: Path) -> None:
    """UC-DATA-SQL-01: SqliteSql on a real database file persists across connections."""
    sql = SqliteSql(str(tmp_path / "live.sqlite3"))
    sql.execute("CREATE TABLE t (k TEXT PRIMARY KEY, v INTEGER)", [])
    assert sql.execute("INSERT INTO t VALUES (?, ?), (?, ?)", ["a", 1, "b", 2]) == 2
    assert SqliteSql(str(tmp_path / "live.sqlite3")).query("SELECT * FROM t ORDER BY k", []) == [
        {"k": "a", "v": 1},
        {"k": "b", "v": 2},
    ]


def test_uc_data_sql_n1_real_sqlite(tmp_path: Path) -> None:
    """UC-DATA-SQL-N1: constraint violation 2 with no partial write; missing directory 3."""
    sql = SqliteSql(str(tmp_path / "live.sqlite3"))
    sql.execute("CREATE TABLE t (k TEXT PRIMARY KEY)", [])
    with pytest.raises(BadInput):
        sql.execute("INSERT INTO t VALUES (?), (?)", ["a", "a"])
    assert sql.query("SELECT count(*) AS n FROM t", []) == [{"n": 0}]
    with pytest.raises(Missing):
        SqliteSql(str(tmp_path / "absent" / "x.sqlite3")).query("SELECT 1", [])


# --- UC-DATA-01 and UC-DATA-SQL on the compose Postgres -----------------------------------


def test_uc_data_01_migrations_applied_once_and_select_one(secrets_file: Path) -> None:
    """UC-DATA-01: every migration is recorded exactly once; SELECT 1 answers."""
    sql = _admin(secrets_file)
    assert sql.query("SELECT 1 AS one", []) == [{"one": 1}]
    applied = sql.query("SELECT filename FROM schema_migrations ORDER BY filename", [])
    assert [row["filename"] for row in applied] == sorted(
        p.name for p in (ROOT / "migrations").glob("*.sql")
    )


def test_uc_data_sql_01_postgres_insert_and_readonly_role(secrets_file: Path) -> None:
    """UC-DATA-SQL-01: the admin writes through SqlPort; the reader role reads only."""
    sql = _admin(secrets_file)
    run_id = _run_id(sql, "live-test")
    unique = f"live-item-{uuid4().hex}"
    insert = "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?)"
    assert sql.execute(insert, [run_id, unique]) == 1
    reader = PostgresSql(READONLY_URL, EnvFileSecrets(str(secrets_file)).get("PG_READER_PASSWORD"))
    found = reader.query("SELECT count(*) AS n FROM sample_item WHERE name = ?", [unique])
    assert found == [{"n": 1}]
    with pytest.raises(BadInput, match="permission denied"):
        reader.execute(insert, [run_id, "denied"])


def test_uc_data_sql_n1_postgres_rejects_without_partial_write(secrets_file: Path) -> None:
    """UC-DATA-SQL-N1: duplicate, orphan and blank rows are bad input; nothing partial lands."""
    sql = _admin(secrets_file)
    run_id = _run_id(sql, "negative-test")
    tag = uuid4().hex
    insert = "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)"
    sql.execute(
        "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?)", [run_id, f"dup-{tag}"]
    )
    for params in (
        [run_id, f"new-{tag}", run_id, f"dup-{tag}"],
        [run_id, f"new-{tag}", 999_999_999, f"orphan-{tag}"],
        [run_id, f"new-{tag}", run_id, "   "],
    ):
        with pytest.raises(BadInput):
            sql.execute(insert, params)
    names = sql.query("SELECT name FROM sample_item WHERE name LIKE ?", [f"%-{tag}"])
    assert names == [{"name": f"dup-{tag}"}]


def test_uc_data_sql_n1_postgres_unreachable_and_wrong_password(secrets_file: Path) -> None:
    """UC-DATA-SQL-N1: unreachable server or rejected password exits as missing (3)."""
    with pytest.raises(Missing):
        PostgresSql("postgresql://nobody@127.0.0.1:1/none", Secret("x")).query("SELECT 1", [])
    with pytest.raises(Missing) as caught:
        PostgresSql(DATABASE_URL, Secret("wrong-password-not-real")).query("SELECT 1", [])
    assert "wrong-password-not-real" not in str(caught.value)


# --- UC-DATA-ORM on real SQLite and compose Postgres --------------------------------------


def test_uc_data_orm_01_real_sqlite_migrations_and_persistence(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: Alembic applies fresh SQLite schema; SQLModel adapter round trips."""
    engine = sqlite_engine(str(tmp_path / "orm.sqlite3"))
    migrate(engine, "head")
    check_schema(engine)
    persistence = SqlModelPersistence(engine)
    run = persistence.create_run("live-sqlite")
    assert run.id == 1
    assert persistence.save_items([SampleItemRecord(ingest_run_id=1, name="alpha")]) == 1
    assert persistence.list_items(1) == [SampleItemRecord(ingest_run_id=1, name="alpha", id=1)]
    with pytest.raises(BadInput, match="UNIQUE constraint failed"):
        persistence.save_items(
            [
                SampleItemRecord(ingest_run_id=1, name="alpha"),
                SampleItemRecord(ingest_run_id=1, name="beta"),
            ]
        )
    assert len(persistence.list_items()) == 1
    migrate(engine, "base", downgrade=True)
    with pytest.raises(BadInput, match="no such table"):
        persistence.list_items()
    migrate(engine, "head")
    check_schema(engine)


def test_uc_data_orm_01_postgres_adopts_raw_schema_and_persists(secrets_file: Path) -> None:
    """UC-DATA-ORM-01: Alembic adopts raw-SQL compose schema; adapter writes/reads rows."""
    password = EnvFileSecrets(str(secrets_file)).get("PG_PASSWORD")
    engine = postgres_engine(DATABASE_URL, password)
    migrate(engine, "head")
    check_schema(engine)
    persistence = SqlModelPersistence(engine)
    source = f"live-orm-{uuid4().hex}"
    run = persistence.create_run(source)
    assert run.id is not None and run.id > 0
    unique = f"live-orm-item-{uuid4().hex}"
    assert persistence.save_items([SampleItemRecord(ingest_run_id=run.id, name=unique)]) == 1
    found = persistence.list_items(run.id)
    assert [record.name for record in found] == [unique]
    with pytest.raises(BadInput, match="duplicate key value violates unique constraint"):
        persistence.save_items(
            [
                SampleItemRecord(ingest_run_id=run.id, name=unique),
                SampleItemRecord(ingest_run_id=run.id, name=f"{unique}-second"),
            ]
        )
    with pytest.raises(BadInput, match="violates check constraint"):
        persistence.save_items([SampleItemRecord(ingest_run_id=run.id, name="   ")])
    with pytest.raises(Missing):
        SqlModelPersistence(
            postgres_engine("postgresql://template_admin@127.0.0.1:1/none", Secret("x"))
        ).list_items()
    engine.dispose()


def test_uc_data_orm_01_postgres_fresh_database_migrate_and_rollback(secrets_file: Path) -> None:
    """UC-DATA-ORM-01: fresh Postgres database migrates to head, validates and downgrades."""
    password = EnvFileSecrets(str(secrets_file)).get("PG_PASSWORD")
    admin_url = make_url(DATABASE_URL).set(database="postgres")
    admin = create_engine(
        admin_url.set(drivername="postgresql+psycopg", password=password.reveal()),
        isolation_level="AUTOCOMMIT",
    )
    name = f"orm_{uuid4().hex}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    fresh_url = make_url(DATABASE_URL).set(database=name)
    dsn = fresh_url.render_as_string(hide_password=True)
    engine = postgres_engine(dsn, password)
    try:
        migrate(engine, "head")
        check_schema(engine)
        persistence = SqlModelPersistence(engine)
        run = persistence.create_run("fresh-postgres")
        assert run.id == 1
        migrate(engine, "base", downgrade=True)
        with pytest.raises(BadInput):
            check_schema(engine)
        migrate(engine, "head")
        check_schema(engine)
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()


def test_uc_data_01_load_through_composition_into_postgres(
    tmp_path: Path,
    secrets_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """UC-DATA-01: dataload load with SQL_BACKEND=postgres and the password from SecretsPort."""
    run_id = _run_id(_admin(secrets_file), "live-composition")
    rows = tmp_path / "rows.jsonl"
    rows.write_text(
        json.dumps({"ingest_run_id": run_id, "name": "placeholder-alpha"})
        + "\n"
        + json.dumps({"ingest_run_id": run_id, "name": "placeholder-beta"})
        + "\n",
        encoding="utf-8",
    )
    for name, value in {
        "SQL_BACKEND": "postgres",
        "DATABASE_URL": DATABASE_URL,
        "SECRETS_BACKEND": "envfile",
        "SECRETS_FILE": str(secrets_file),
        "PG_PASSWORD_SECRET": "PG_PASSWORD",
    }.items():
        monkeypatch.setenv(name, value)
    assert main(["load", "--file", str(rows)]) == 0
    assert main(["load", "--file", str(rows)]) == 2
    out, err = capsys.readouterr()
    assert out == "loaded 2 rows\n"
    assert err.startswith("error: sql error: duplicate key value violates unique constraint")
    assert "template_admin" not in out + err
