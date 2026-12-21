"""e2e tier: every use case through the real composition root (sqlite + file backends)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from data_template import composition

from .conftest import App

ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def _migrate(app: App) -> None:
    assert app("migrate", "--to", "head") == (0, "migrated to head\n", "")
    assert app("runs", "create", "seed") == (0, "created run 1\n", "")


def _names(app: App) -> list[dict[str, object]]:
    code, out, _ = app("sql", "query", "SELECT ingest_run_id, name FROM sample_item ORDER BY name")
    assert code == 0
    rows: list[dict[str, object]] = json.loads(out)
    return rows


# --- UC-DATA-01 / UC-DATA-N1: load rows -------------------------------------------------


def test_uc_data_01_load_file_then_object(app: App) -> None:
    """UC-DATA-01: load validates JSONL from a file or an object, inserts in one statement."""
    _migrate(app)
    rows = app.root / "rows.jsonl"
    rows.write_bytes(
        b'{"ingest_run_id": 1, "name": "  placeholder-alpha "}\n\n   \n'
        b'{"ingest_run_id": 1, "name": "placeholder-\xc3\xa9"}\n'
    )
    assert app("load", "--file", str(rows)) == (0, "loaded 2 rows\n", "")
    assert app("object", "put", "rows-bucket", "in/rows.jsonl", str(rows))[0] == 0
    second = app.root / "second.jsonl"
    second.write_bytes(b'{"ingest_run_id": 1, "name": "placeholder-beta"}\n')
    assert app("object", "put", "rows-bucket", "in/second.jsonl", str(second))[0] == 0
    assert app("load", "--object", "rows-bucket", "in/second.jsonl") == (0, "loaded 1 rows\n", "")
    assert _names(app) == [
        {"ingest_run_id": 1, "name": "placeholder-alpha"},
        {"ingest_run_id": 1, "name": "placeholder-beta"},
        {"ingest_run_id": 1, "name": "placeholder-é"},
    ]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b'{"ingest_run_id": 1}\n', "name must be a string"),
        (b'{"ingest_run_id": 1, "name": ""}\n', "name must not be empty or blank"),
        (b'{"ingest_run_id": 1, "name": "  "}\n', "name must not be empty or blank"),
        (b'{"name": "x"}\n', "ingest_run_id must be an integer"),
        (b'{"name": "x", "ingest_run_id": true}\n', "ingest_run_id must be an integer"),
        (b'{"name": "x", "ingest_run_id": "1"}\n', "ingest_run_id must be an integer"),
        (b'{"name": "x", "ingest_run_id": 0}\n', "ingest_run_id must be positive"),
        (b'{"name": "x", "ingest_run_id": -1}\n', "ingest_run_id must be positive"),
        (b"\xff\n", "rows are not UTF-8"),
        (b'{"name": "x", "ingest_run_id": 1}\n\n{nope}\n', "line 3: invalid JSON"),
        (b'{"name": "x", "ingest_run_id": 1}\n[1]\n', "line 2: row must be a JSON object"),
        (b"\n  \n", "no rows to load"),
        (
            b'{"name": "dup", "ingest_run_id": 1}\n{"name": "dup", "ingest_run_id": 1}\n',
            "sql error: UNIQUE constraint failed: sample_item.ingest_run_id, sample_item.name",
        ),
        (
            b'{"name": "ok", "ingest_run_id": 1}\n{"name": "orphan", "ingest_run_id": 9}\n',
            "sql error: FOREIGN KEY constraint failed",
        ),
    ],
)
def test_uc_data_n1_bad_rows_write_nothing(app: App, data: bytes, message: str) -> None:
    """UC-DATA-N1: any bad row exits 2 and leaves no partial load."""
    _migrate(app)
    rows = app.root / "rows.jsonl"
    rows.write_bytes(data)
    assert app("load", "--file", str(rows)) == (2, "", f"error: {message}\n")
    assert _names(app) == []


# --- UC-DATA-ORM: persistence port, SQLModel adapter, Alembic migrations ------------------


def test_uc_data_orm_01_migrate_check_runs_and_items(app: App) -> None:
    """UC-DATA-ORM-01: migrate fresh SQLite, check schema, create run, list items."""
    assert app("migrate", "--to", "head") == (0, "migrated to head\n", "")
    assert app("migrate", "--check") == (0, "schema ok\n", "")
    assert app("runs", "create", "e2e-run") == (0, "created run 1\n", "")
    rows = app.root / "rows.jsonl"
    rows.write_bytes(b'{"ingest_run_id": 1, "name": "alpha"}\n')
    assert app("load", "--file", str(rows)) == (0, "loaded 1 rows\n", "")
    assert app("items", "list") == (
        0,
        '[{"ingest_run_id": 1, "name": "alpha", "id": 1}]\n',
        "",
    )
    assert app("items", "list", "--ingest-run", "1") == (
        0,
        '[{"ingest_run_id": 1, "name": "alpha", "id": 1}]\n',
        "",
    )
    assert app("items", "list", "--ingest-run", "2") == (0, "[]\n", "")


def test_uc_data_orm_01_migrate_downgrade_and_reupgrade(app: App) -> None:
    """UC-DATA-ORM-01: downgrade to base removes tables; upgrade restores them."""
    _migrate(app)
    assert app("migrate", "--to", "base", "--downgrade") == (0, "migrated to base\n", "")
    assert app("sql", "query", "SELECT 1 AS one") == (0, '[{"one": 1}]\n', "")
    assert app("migrate", "--to", "head") == (0, "migrated to head\n", "")
    assert app("migrate", "--check") == (0, "schema ok\n", "")


def test_uc_data_orm_n1_migrations_and_drift_errors(app: App) -> None:
    """UC-DATA-ORM-N1: bad revision 2, schema drift 2, unreachable SQLite 3."""
    _migrate(app)
    assert app("migrate", "--to", "no-such-revision") == (
        2,
        "",
        "error: migration error: Can't locate revision identified by 'no-such-revision'\n",
    )
    app("sql", "execute", "DROP INDEX sample_item_ingest_run_id_idx")
    assert app("migrate", "--check") == (2, "", "error: schema drift detected\n")
    absent = app.root / "no-dir" / "x.sqlite3"
    unreachable = app.fresh(SQLITE_PATH=str(absent))
    assert unreachable("migrate") == (3, "", "error: database unreachable\n")
    assert unreachable("migrate", "--check") == (3, "", "error: database unreachable\n")
    assert unreachable("items", "list") == (3, "", "error: database unreachable\n")


def test_uc_data_orm_n1_postgres_wiring_and_secret_errors(app: App) -> None:
    """UC-DATA-ORM-N1: persist wiring uses SecretsPort; unreachable and missing exit 3."""
    secrets = app.root / "pg-orm.env"
    secrets.write_text("PG_PASSWORD=example-token-not-real\n", encoding="utf-8")
    postgres = app.fresh(
        SQL_BACKEND="postgres",
        SECRETS_FILE=str(secrets),
        PG_PASSWORD_SECRET="PG_PASSWORD",
        DATABASE_URL="postgresql://nobody@127.0.0.1:1/none",
    )
    assert postgres("runs", "create", "x") == (3, "", "error: database unreachable\n")
    assert postgres("migrate") == (3, "", "error: database unreachable\n")
    assert postgres.fresh(PG_PASSWORD_SECRET="ABSENT")("migrate") == (
        3,
        "",
        "error: secret not found: ABSENT\n",
    )
    assert postgres.fresh(DATABASE_URL="")("runs", "create", "x") == (
        3,
        "",
        "error: setting missing: DATABASE_URL\n",
    )


def test_uc_data_n1_missing_sources(app: App) -> None:
    """UC-DATA-N1: a missing rows file or object exits 3."""
    absent = app.root / "absent.jsonl"
    assert app("load", "--file", str(absent)) == (3, "", f"error: file missing: {absent}\n")
    assert app("load", "--object", "rows-bucket", "absent") == (
        3,
        "",
        "error: object not found: rows-bucket/absent\n",
    )


# --- UC-DATA-STORE ------------------------------------------------------------------------


@pytest.mark.parametrize("backend", ["file", "memory"])
def test_uc_data_store_01_round_trip(app: App, backend: str) -> None:
    """UC-DATA-STORE-01: put, overwrite, get, list by prefix and delete in one process."""
    app = app.fresh(
        STORE_BACKEND=backend, STORE_ROOT="" if backend == "memory" else app.env["STORE_ROOT"]
    )
    assert app("store", "get", "a/b/c") == (3, "", "error: key not found: a/b/c\n")
    assert app("store", "put", "a/b/c", "one") == (0, "stored a/b/c\n", "")
    assert app("store", "put", "a/b/c", "two-é") == (0, "stored a/b/c\n", "")
    assert app("store", "put", "a/x", "x") == (0, "stored a/x\n", "")
    assert app("store", "put", "b", "")[0] == 0
    assert app("store", "get", "a/b/c") == (0, "two-é\n", "")
    assert app("store", "get", "b") == (0, "\n", "")
    assert app("store", "list") == (0, "a/b/c\na/x\nb\n", "")
    assert app("store", "list", "a/") == (0, "a/b/c\na/x\n", "")
    assert app("store", "list", "zz") == (0, "", "")
    assert app("store", "delete", "a/x") == (0, "deleted a/x\n", "")
    assert app("store", "delete", "a/x") == (3, "", "error: key not found: a/x\n")
    assert app("store", "list") == (0, "a/b/c\nb\n", "")


@pytest.mark.parametrize("backend", ["file", "memory"])
@pytest.mark.parametrize("key", ["a", "a/b.c", "A-1_z/.hidden/x..y", "..x"])
def test_uc_data_store_01_valid_keys(app: App, backend: str, key: str) -> None:
    """UC-DATA-STORE-01: every key of the grammar is accepted."""
    app = app.fresh(
        STORE_BACKEND=backend, STORE_ROOT="" if backend == "memory" else app.env["STORE_ROOT"]
    )
    assert app("store", "put", key, "v") == (0, f"stored {key}\n", "")
    assert app("store", "get", key) == (0, "v\n", "")


@pytest.mark.parametrize("backend", ["file", "memory"])
@pytest.mark.parametrize(
    "key", ["", ".", "..", "a/./b", "a/../b", "a//b", "/a", "a/", "a b", "é", "../escape"]
)
def test_uc_data_store_n1_invalid_keys(app: App, backend: str, key: str) -> None:
    """UC-DATA-STORE-N1: invalid keys exit 2 on put, get and delete."""
    app = app.fresh(
        STORE_BACKEND=backend, STORE_ROOT="" if backend == "memory" else app.env["STORE_ROOT"]
    )
    for op in (("put", key, "v"), ("get", key), ("delete", key)):
        assert app("store", *op) == (2, "", f"error: invalid key: {key!r}\n")


def test_uc_data_store_n1_root_missing(app: App) -> None:
    """UC-DATA-STORE-N1: a missing store root exits 3 on every operation."""
    absent = app.root / "absent"
    app = app.fresh(STORE_ROOT=str(absent))
    for op in (("put", "k", "v"), ("get", "k"), ("delete", "k"), ("list",)):
        assert app("store", *op) == (3, "", f"error: store root missing: {absent}\n")


def test_uc_data_store_n1_file_conflicts_and_binary(
    app: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    """UC-DATA-STORE-N1: unwritable keys exit 2 and leave no temp file; non-text values exit 2."""
    root = app.root / "store"
    assert app("store", "put", "a", "file")[0] == 0
    assert app("store", "put", "a/b", "v") == (2, "", "error: cannot write key: 'a/b'\n")
    assert app("store", "get", "a/b") == (3, "", "error: key not found: a/b\n")
    assert app("store", "delete", "a/b") == (3, "", "error: key not found: a/b\n")
    assert app("store", "put", "d/e", "v")[0] == 0
    assert app("store", "put", "d", "over a directory") == (2, "", "error: cannot write key: 'd'\n")
    assert sorted(os.listdir(root)) == ["a", "d"]
    assert os.listdir(root / "d") == ["e"]
    assert app("store", "get", "d") == (3, "", "error: key not found: d\n")
    assert app("store", "delete", "d") == (3, "", "error: key not found: d\n")
    (root / "bin").write_bytes(b"\xff")
    assert app("store", "get", "bin") == (2, "", "error: value is not UTF-8 text: bin\n")
    monkeypatch.setattr(tempfile, "tempdir", str(app.root / "no-such-temp-dir"))
    assert app("store", "put", "t/k", "v")[0] == 0
    assert os.listdir(root / "t") == ["k"]


# --- UC-DATA-SECRETS ----------------------------------------------------------------------


def _check(app: App, content: str, name: str) -> tuple[int, str, str]:
    path = app.root / "check.env"
    path.write_text(content, encoding="utf-8")
    return app.fresh(SECRETS_FILE=str(path))("secret", "check", name)


@pytest.mark.parametrize(
    ("content", "name", "masked"),
    [
        ("TOKEN=example-token-not-real\n", "TOKEN", "exam****"),
        ("# c\n\n   # c2\nA=123456789\n", "A", "1234****"),
        ("A=12345678\n", "A", "****"),
        ("A=\n", "A", "****"),
        ("export EXPORTED=exported-value\n", "EXPORTED", "expo****"),
        ("  SPACED = spaced-value  \n", "SPACED", "spac****"),
        ("SINGLE='sq # quoted value'\n", "SINGLE", "sq #****"),
        ('DOUBLE="dq=quoted value"\n', "DOUBLE", "dq=q****"),
        ("NOINTERP=$PLAIN-not-expanded\n", "NOINTERP", "$PLA****"),
        ("EQ=a=bcdefghij\n", "EQ", "a=bc****"),
        ("_U9=abcdefghij\nB=1\n", "_U9", "abcd****"),
    ],
)
def test_uc_data_secrets_01_env_file(app: App, content: str, name: str, masked: str) -> None:
    """UC-DATA-SECRETS-01: secret check prints the masked value only."""
    assert _check(app, content, name) == (0, f"{name}={masked}\n", "")


def test_uc_data_secrets_01_empty_quotes(app: App) -> None:
    """UC-DATA-SECRETS-01: quoted values lose exactly their quotes."""
    assert _check(app, 'A=""\n', "A") == (0, "A=****\n", "")
    assert _check(app, "A='123456789'\n", "A") == (0, "A=1234****\n", "")
    assert _check(app, 'A="123456789"\n', "A") == (0, "A=1234****\n", "")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("A=1\nNOEQUALS\n", "malformed secrets file: line 2"),
        ("A=1\n\n1BAD=x\n", "malformed secrets file: line 3"),
        ("BAD-KEY=x\n", "malformed secrets file: line 1"),
        ("=x\n", "malformed secrets file: line 1"),
        ("A='open\n", "malformed secrets file: line 1"),
        ('A="open\n', "malformed secrets file: line 1"),
        ("A='\n", "malformed secrets file: line 1"),
        ("A=\"mixed'\n", "malformed secrets file: line 1"),
    ],
)
def test_uc_data_secrets_n1_malformed_env(app: App, content: str, message: str) -> None:
    """UC-DATA-SECRETS-N1: malformed env files exit 2 naming the line only."""
    assert _check(app, content, "A") == (2, "", f"error: {message}\n")


def test_uc_data_secrets_n1_env_missing(app: App) -> None:
    """UC-DATA-SECRETS-N1: non-UTF-8 2, missing key 3, missing file 3."""
    path = app.root / "bin.env"
    path.write_bytes(b"A=\xff\n")
    assert app.fresh(SECRETS_FILE=str(path))("secret", "check", "A") == (
        2,
        "",
        "error: malformed secrets file: not UTF-8\n",
    )
    assert app("secret", "check", "ABSENT") == (3, "", "error: secret not found: ABSENT\n")
    absent = app.root / "absent.env"
    assert app.fresh(SECRETS_FILE=str(absent))("secret", "check", "A") == (
        3,
        "",
        f"error: secrets file missing: {absent}\n",
    )


def _vault(app: App, document: object, allowed: str = "db/app") -> App:
    path = app.root / "vault.json"
    text = document if isinstance(document, str) else json.dumps(document)
    path.write_text(text, encoding="utf-8")
    return app.fresh(
        SECRETS_BACKEND="vault-shape", SECRETS_FILE=str(path), SECRETS_ALLOWED_PATHS=allowed
    )


VAULT = {
    "db/app": {
        "data": {"data": {"password": "example-token-not-real"}, "metadata": {"version": 1}}
    },
    "empty": {"data": {"data": {}}},
}


def test_uc_data_secrets_01_vault_shape(app: App) -> None:
    """UC-DATA-SECRETS-01: allowed path#key from the KV-v2 shaped file, masked."""
    vault = _vault(app, VAULT, " other ,db/app, empty")
    assert vault("secret", "check", "db/app#password") == (0, "db/app#password=exam****\n", "")
    assert vault("secret", "check", "empty#k") == (3, "", "error: secret not found: empty#k\n")


def test_uc_data_secrets_n1_vault_denied_and_names(app: App) -> None:
    """UC-DATA-SECRETS-N1: denied path exits 4 with one audit line; bad names exit 2."""
    denied = _vault(app, VAULT, "db/other")
    assert denied("secret", "check", "db/app#password") == (
        4,
        "",
        "audit event=secret-denied path=db/app\n",
    )
    unset = _vault(app, VAULT).fresh(SECRETS_ALLOWED_PATHS="")
    assert unset("secret", "check", "db/app#password")[0] == 4
    assert unset("secret", "check", "XXXX#k") == (4, "", "audit event=secret-denied path=XXXX\n")
    vault = _vault(app, VAULT)
    for name in ("nohash", "#key", "db/app#", "db/app#a#b"):
        assert vault("secret", "check", name) == (2, "", f"error: invalid secret name: {name!r}\n")


def test_uc_data_secrets_n1_vault_missing(app: App) -> None:
    """UC-DATA-SECRETS-N1: missing file, path or key exits 3."""
    vault = _vault(app, VAULT, "db/app,db/other")
    assert vault("secret", "check", "db/other#password") == (
        3,
        "",
        "error: secret path not found: db/other\n",
    )
    assert vault("secret", "check", "db/app#user") == (
        3,
        "",
        "error: secret not found: db/app#user\n",
    )
    absent = app.root / "absent.json"
    assert vault.fresh(SECRETS_FILE=str(absent))("secret", "check", "db/app#password") == (
        3,
        "",
        f"error: secrets file missing: {absent}\n",
    )


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("{not json", "malformed vault-shape file: invalid JSON"),
        ("[]", "malformed vault-shape file: top level must be an object"),
        ('{"p": []}', "malformed vault-shape file: path 'p'"),
        ('{"p": {}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": []}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": []}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": {"k": 1}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": {"k": "v", "j": 1}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"meta": {"data": {"k": "v"}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"meta": {"k": "v"}}}}', "malformed vault-shape file: path 'p'"),
    ],
)
def test_uc_data_secrets_n1_vault_malformed(app: App, document: str, message: str) -> None:
    """UC-DATA-SECRETS-N1: malformed vault-shape JSON or shape exits 2."""
    assert _vault(app, document, "p")("secret", "check", "p#k") == (2, "", f"error: {message}\n")


# --- UC-DATA-OBJ --------------------------------------------------------------------------


@pytest.mark.parametrize("backend", ["file", "memory"])
def test_uc_data_obj_01_put_get(app: App, backend: str) -> None:
    """UC-DATA-OBJ-01: put prints the sha256 etag; get writes the body, prints type and etag."""
    app = app.fresh(
        OBJECT_BACKEND=backend, OBJECT_ROOT="" if backend == "memory" else app.env["OBJECT_ROOT"]
    )
    source = app.root / "in.bin"
    source.write_bytes(b"old")
    out = app.root / "out.bin"
    assert app("object", "put", "abc", "k/v.txt", str(source))[0] == 0
    source.write_bytes(b"abc")
    assert app("object", "put", "abc", "k/v.txt", str(source)) == (0, f"{ABC_SHA256}\n", "")
    assert app("object", "get", "abc", "k/v.txt", str(out)) == (
        0,
        f"application/octet-stream {ABC_SHA256}\n",
        "",
    )
    assert out.read_bytes() == b"abc"
    name = "b" * 63
    assert app("object", "put", name, "t", str(source), "--content-type", "text/plain")[0] == 0
    assert app("object", "get", name, "t", str(out)) == (0, f"text/plain {ABC_SHA256}\n", "")


def test_uc_data_obj_01_file_layout(app: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """UC-DATA-OBJ-01: body and sidecar sit side by side, written beside the target."""
    monkeypatch.setattr(tempfile, "tempdir", str(app.root / "no-such-temp-dir"))
    source = app.root / "in.bin"
    source.write_bytes(b"v")
    assert (
        app("object", "put", "my-bucket.01", "deep/k", str(source), "--content-type", "a/b")[0] == 0
    )
    folder = app.root / "objects" / "my-bucket.01" / "deep"
    assert sorted(os.listdir(folder)) == ["k", "k.meta.json"]
    assert (folder / "k.meta.json").read_bytes() == b'{"content_type": "a/b"}'


@pytest.mark.parametrize("backend", ["file", "memory"])
@pytest.mark.parametrize(
    ("bucket", "key", "message"),
    [
        ("ab", "k", "invalid bucket: 'ab'"),
        ("Abc", "k", "invalid bucket: 'Abc'"),
        ("-ab", "k", "invalid bucket: '-ab'"),
        ("ab-", "k", "invalid bucket: 'ab-'"),
        ("a_b", "k", "invalid bucket: 'a_b'"),
        ("a" * 64, "k", f"invalid bucket: {'a' * 64!r}"),
        ("abc", "../k", "invalid key: '../k'"),
        ("abc", "k.meta.json", "invalid key: 'k.meta.json'"),
        ("abc", "a/b.meta.json", "invalid key: 'a/b.meta.json'"),
    ],
)
def test_uc_data_obj_n1_invalid_names(
    app: App, backend: str, bucket: str, key: str, message: str
) -> None:
    """UC-DATA-OBJ-N1: invalid bucket or key exits 2 on put and get."""
    app = app.fresh(
        OBJECT_BACKEND=backend, OBJECT_ROOT="" if backend == "memory" else app.env["OBJECT_ROOT"]
    )
    source = app.root / "in.bin"
    source.write_bytes(b"v")
    put = ("object", "put", "--", bucket, key, str(source))
    assert app(*put) == (2, "", f"error: {message}\n")
    get = ("object", "get", "--", bucket, key, str(app.root / "o"))
    assert app(*get) == (2, "", f"error: {message}\n")


@pytest.mark.parametrize("backend", ["file", "memory"])
def test_uc_data_obj_n1_missing(app: App, backend: str) -> None:
    """UC-DATA-OBJ-N1: missing object, source file or output directory exits 3."""
    app = app.fresh(
        OBJECT_BACKEND=backend, OBJECT_ROOT="" if backend == "memory" else app.env["OBJECT_ROOT"]
    )
    assert app("object", "get", "abc", "absent", str(app.root / "o")) == (
        3,
        "",
        "error: object not found: abc/absent\n",
    )
    absent = app.root / "absent"
    assert app("object", "put", "abc", "k", str(absent)) == (
        3,
        "",
        f"error: file missing: {absent}\n",
    )
    source = app.root / "in.bin"
    source.write_bytes(b"v")
    assert app("object", "put", "abc", "k", str(source))[0] == 0
    target = app.root / "no-dir" / "o"
    assert app("object", "get", "abc", "k", str(target)) == (
        3,
        "",
        f"error: cannot write file: {target}\n",
    )


def test_uc_data_obj_n1_root_and_conflicts(app: App) -> None:
    """UC-DATA-OBJ-N1: missing root exits 3; unwritable keys exit 2 leaving no temp file."""
    absent = app.root / "absent"
    source = app.root / "in.bin"
    source.write_bytes(b"v")
    missing_root = app.fresh(OBJECT_ROOT=str(absent))
    message = f"error: object root missing: {absent}\n"
    assert missing_root("object", "put", "abc", "k", str(source)) == (3, "", message)
    assert missing_root("object", "get", "abc", "k", str(app.root / "o")) == (3, "", message)
    assert app("object", "put", "abc", "a/b", str(source))[0] == 0
    assert app("object", "put", "abc", "a", str(source)) == (
        2,
        "",
        "error: cannot write object: abc/a\n",
    )
    assert sorted(os.listdir(app.root / "objects" / "abc")) == ["a"]
    (app.root / "objects" / "abc" / "f").write_bytes(b"")
    assert app("object", "put", "abc", "f/x", str(source)) == (
        2,
        "",
        "error: cannot write object: abc/f/x\n",
    )


@pytest.mark.parametrize("meta", [None, b"{bad", b"[]", b"{}", b'{"content_type": 1}'])
def test_uc_data_obj_n1_malformed_metadata(app: App, meta: bytes | None) -> None:
    """UC-DATA-OBJ-N1: a missing or malformed sidecar exits 2."""
    source = app.root / "in.bin"
    source.write_bytes(b"v")
    assert app("object", "put", "abc", "k", str(source))[0] == 0
    sidecar = app.root / "objects" / "abc" / "k.meta.json"
    if meta is None:
        sidecar.unlink()
    else:
        sidecar.write_bytes(meta)
    assert app("object", "get", "abc", "k", str(app.root / "o")) == (
        2,
        "",
        "error: malformed object metadata: abc/k\n",
    )


# --- UC-DATA-SQL --------------------------------------------------------------------------


def test_uc_data_sql_01_execute_and_query(app: App) -> None:
    """UC-DATA-SQL-01: execute prints the rowcount; query prints JSON row maps."""
    _migrate(app)
    insert = "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)"
    assert app("sql", "execute", insert, "1", "a", "1", "b") == (0, "2\n", "")
    assert app(
        "sql", "query", "SELECT name FROM sample_item WHERE name > ? ORDER BY name", "a"
    ) == (
        0,
        '[{"name": "b"}]\n',
        "",
    )
    assert app("sql", "query", "SELECT x'00' AS raw") == (0, '[{"raw": "b\'\\\\x00\'"}]\n', "")


def test_uc_data_sql_n1_errors(app: App) -> None:
    """UC-DATA-SQL-N1: SQL errors exit 2; an unreachable database exits 3."""
    _migrate(app)
    assert app("sql", "query", "SELECT nope FROM sample_item") == (
        2,
        "",
        "error: sql error: no such column: nope\n",
    )
    assert app(
        "sql", "execute", "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?)", "9", "x"
    ) == (
        2,
        "",
        "error: sql error: FOREIGN KEY constraint failed\n",
    )
    absent = app.root / "no-dir" / "x.sqlite3"
    unreachable = app.fresh(SQLITE_PATH=str(absent))
    for op in ("execute", "query"):
        assert unreachable("sql", op, "SELECT 1") == (
            3,
            "",
            f"error: database unreachable: {absent}\n",
        )


def test_uc_data_sql_n1_postgres_wiring(app: App) -> None:
    """UC-DATA-SQL-N1: Postgres password comes from SecretsPort; unreachable exits 3."""
    secrets = app.root / "pg.env"
    secrets.write_text("PG_PASSWORD=example-token-not-real\n", encoding="utf-8")
    postgres = app.fresh(
        SQL_BACKEND="postgres",
        SECRETS_FILE=str(secrets),
        PG_PASSWORD_SECRET="PG_PASSWORD",
        DATABASE_URL="postgresql://nobody@127.0.0.1:1/none",
    )
    code, out, err = postgres("sql", "query", "SELECT 1")
    assert (code, out, err) == (3, "", "error: database unreachable\n")
    assert postgres.fresh(PG_PASSWORD_SECRET="ABSENT")("sql", "query", "SELECT 1") == (
        3,
        "",
        "error: secret not found: ABSENT\n",
    )
    assert postgres.fresh(DATABASE_URL="")("sql", "query", "SELECT 1") == (
        3,
        "",
        "error: setting missing: DATABASE_URL\n",
    )


# --- composition settings and CLI surface -------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "argv"),
    [
        ("STORE_BACKEND", ("store", "list")),
        ("STORE_ROOT", ("store", "list")),
        ("SECRETS_BACKEND", ("secret", "check", "TOKEN")),
        ("SECRETS_FILE", ("secret", "check", "TOKEN")),
        ("SQL_BACKEND", ("sql", "query", "SELECT 1")),
        ("SQLITE_PATH", ("sql", "query", "SELECT 1")),
        ("OBJECT_BACKEND", ("object", "get", "abc", "k", "o")),
        ("OBJECT_ROOT", ("object", "get", "abc", "k", "o")),
    ],
)
def test_missing_setting_exits_3(app: App, setting: str, argv: tuple[str, ...]) -> None:
    assert app.fresh(**{setting: ""})(*argv) == (3, "", f"error: setting missing: {setting}\n")


@pytest.mark.parametrize(
    ("setting", "choices", "argv"),
    [
        ("STORE_BACKEND", "file, memory", ("store", "list")),
        ("SECRETS_BACKEND", "envfile, vault-shape", ("secret", "check", "TOKEN")),
        ("SQL_BACKEND", "postgres, sqlite", ("sql", "query", "SELECT 1")),
        ("OBJECT_BACKEND", "file, memory", ("object", "get", "abc", "k", "o")),
    ],
)
def test_unknown_backend_exits_2(
    app: App, setting: str, choices: str, argv: tuple[str, ...]
) -> None:
    assert app.fresh(**{setting: "FILE"})(*argv) == (
        2,
        "",
        f"error: {setting} must be one of: {choices}\n",
    )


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
def test_usage_errors_exit_2(
    app: App, argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as caught:
        app(*argv)
    assert caught.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("usage: dataload")
    assert message in err


def test_main_reads_environment_and_sys_argv(
    app: App, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """UC-DATA-STORE-01: main() wires os.environ and sys.argv like the console script."""
    for name, value in app.env.items():
        monkeypatch.setenv(name, value)
    assert composition.main(["store", "put", "k", "v"]) == 0
    monkeypatch.setattr(sys, "argv", ["dataload", "store", "get", "k"])
    assert composition.main() == 0
    assert capsys.readouterr() == ("stored k\nv\n", "")


def test_console_script_subprocess_smoke(app: App) -> None:
    """UC-DATA-SECRETS-01: the installed dataload entry point runs as a real process."""
    script = Path(sys.executable).parent / "dataload"
    env = {**os.environ, **app.env}
    result = subprocess.run(  # noqa: S603
        [str(script), "secret", "check", "TOKEN"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "TOKEN=exam****\n", "")
    denied = subprocess.run(  # noqa: S603
        [str(script), "store", "get", "../x"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert (denied.returncode, denied.stderr) == (2, "error: invalid key: '../x'\n")
