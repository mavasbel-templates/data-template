"""Unit tier: SQLModel persistence adapter, mappings and Alembic schema checks on SQLite."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import BigInteger, Engine, Identity, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel

from data_template.core.errors import BadInput, Missing
from data_template.core.secrets import Secret
from data_template.persistence import alembic_runner, sqlmodel_persistence
from data_template.persistence.alembic_runner import (
    ALEMBIC_INI,
    _config,
    _significant,
    check_schema,
    include_object,
    migrate,
)
from data_template.persistence.migrations.versions import (
    v0001_initial_schema,
    v0002_sample_item_index,
)
from data_template.persistence.sqlmodel_persistence import (
    SqlModelPersistence,
    map_error,
    postgres_engine,
    sqlite_engine,
)
from data_template.ports.persistence_port import IngestRunRecord, SampleItemRecord


def _persistence(tmp_path: Path) -> tuple[SqlModelPersistence, Path]:
    path = tmp_path / "unit.sqlite3"
    engine = sqlite_engine(str(path))
    migrate(engine, "head")
    return SqlModelPersistence(engine), path


def test_uc_data_orm_01_create_run_save_list_and_filter(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: SQLModel adapter persists runs and items behind PersistencePort."""
    persistence, _ = _persistence(tmp_path)
    first = persistence.create_run("unit-first")
    second = persistence.create_run("unit-second")
    assert first == IngestRunRecord(source_ref="unit-first", id=1)
    assert second.id == 2
    assert (
        persistence.save_items(
            [
                SampleItemRecord(ingest_run_id=1, name="alpha"),
                SampleItemRecord(ingest_run_id=2, name="beta"),
            ]
        )
        == 2
    )
    assert persistence.list_items() == [
        SampleItemRecord(ingest_run_id=1, name="alpha", id=1),
        SampleItemRecord(ingest_run_id=2, name="beta", id=2),
    ]
    assert persistence.list_items(1) == [SampleItemRecord(ingest_run_id=1, name="alpha", id=1)]
    assert persistence.list_items(99) == []


def test_uc_data_orm_n1_validation_and_integrity_errors(tmp_path: Path) -> None:
    """UC-DATA-ORM-N1: blank, duplicate and orphan rows raise BadInput with no partial write."""
    persistence, _ = _persistence(tmp_path)
    persistence.create_run("unit-run")
    with pytest.raises(BadInput, match="CHECK constraint failed"):
        persistence.create_run("   ")
    with pytest.raises(BadInput, match="FOREIGN KEY constraint failed"):
        persistence.save_items([SampleItemRecord(ingest_run_id=999, name="orphan")])
    assert persistence.save_items([SampleItemRecord(ingest_run_id=1, name="dup")]) == 1
    with pytest.raises(BadInput, match="UNIQUE constraint failed"):
        persistence.save_items(
            [
                SampleItemRecord(ingest_run_id=1, name="new"),
                SampleItemRecord(ingest_run_id=1, name="dup"),
            ]
        )
    assert persistence.list_items() == [SampleItemRecord(ingest_run_id=1, name="dup", id=1)]
    with pytest.raises(BadInput, match="sql error: "):
        persistence.save_items([SampleItemRecord(ingest_run_id=1, name="   ")])


def test_uc_data_orm_n1_unreachable_database_is_missing(tmp_path: Path) -> None:
    """UC-DATA-ORM-N1: an SQLite path without parent directory maps to Missing."""
    absent = tmp_path / "no-dir" / "x.sqlite3"
    persistence = SqlModelPersistence(sqlite_engine(str(absent)))
    for call in (
        lambda: persistence.create_run("x"),
        lambda: persistence.save_items([SampleItemRecord(ingest_run_id=1, name="x")]),
        lambda: persistence.list_items(),
        lambda: migrate(sqlite_engine(str(absent)), "head"),
        lambda: check_schema(sqlite_engine(str(absent))),
    ):
        with pytest.raises(Missing) as caught:
            call()
        assert str(caught.value) == "database unreachable"


def test_uc_data_orm_n1_migration_errors_are_mapped(tmp_path: Path) -> None:
    """UC-DATA-ORM-N1: invalid revisions map to BadInput."""
    engine = sqlite_engine(str(tmp_path / "err.sqlite3"))
    with pytest.raises(BadInput) as invalid:
        migrate(engine, "no-such-revision")
    assert str(invalid.value) == (
        "migration error: Can't locate revision identified by 'no-such-revision'"
    )
    migrate(engine, "head")
    with pytest.raises(BadInput, match="migration error: "):
        migrate(engine, "no-such-revision", downgrade=True)


def test_uc_data_orm_n1_schema_drift_is_detected(tmp_path: Path) -> None:
    """UC-DATA-ORM-N1: dropping the index or a table is schema drift."""
    path = tmp_path / "drift.sqlite3"
    engine = sqlite_engine(str(path))
    migrate(engine, "head")
    check_schema(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP INDEX sample_item_ingest_run_id_idx")
    with pytest.raises(BadInput) as caught:
        check_schema(engine)
    assert str(caught.value) == "schema drift detected"
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE sample_item")
    with pytest.raises(BadInput):
        check_schema(engine)


def test_uc_data_orm_01_migrations_apply_fresh_downgrade_and_readopt(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: fresh migrate, downgrade to base, and migrate over raw tables."""
    path = tmp_path / "migrate.sqlite3"
    engine = sqlite_engine(str(path))
    migrate(engine, "head")
    check_schema(engine)
    inspector = inspect(engine)
    assert sorted(inspector.get_table_names()) == ["alembic_version", "ingest_run", "sample_item"]
    assert inspector.get_indexes("sample_item")[0]["name"] == "sample_item_ingest_run_id_idx"
    migrate(engine, "base", downgrade=True)
    assert sorted(inspect(engine).get_table_names()) == ["alembic_version"]
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMP)"
        )
    migrate(engine, "head")
    check_schema(engine)


def test_uc_data_orm_01_raw_sql_tables_are_adopted(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: Alembic adopts tables created by the legacy raw SQL schema."""
    engine = sqlite_engine(str(tmp_path / "raw.sqlite3"))
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE ingest_run (id INTEGER PRIMARY KEY, started_at DATETIME NOT NULL "
            "DEFAULT CURRENT_TIMESTAMP, source_ref TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE sample_item (id INTEGER PRIMARY KEY, ingest_run_id INTEGER NOT NULL "
            "REFERENCES ingest_run (id) ON DELETE RESTRICT, name TEXT NOT NULL, "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.exec_driver_sql(
            "CREATE INDEX sample_item_ingest_run_id_idx ON sample_item (ingest_run_id)"
        )
    migrate(engine, "head")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").all() == [
            ("0002_sample_item_index",)
        ]
    assert inspector_columns(engine, "sample_item") == ["id", "ingest_run_id", "name", "created_at"]


def inspector_columns(engine: Engine, table: str) -> list[str]:
    return [column["name"] for column in inspect(engine).get_columns(table)]


def test_include_object_filters_only_the_legacy_ledger() -> None:
    """UC-DATA-ORM-01: checks, indexes and tables other than the legacy ledger are compared."""
    assert include_object(None, "schema_migrations", "table", True, None) is False
    assert include_object(None, "schema_migrations", "table", False, None) is True
    assert include_object(None, "other", "table", True, None) is True
    assert include_object(None, "schema_migrations", "index", True, None) is True
    assert include_object(None, "schema_migrations", "table", True, object()) is True


def test_uc_data_orm_01_model_metadata_matches_schema() -> None:
    """UC-DATA-ORM-01: ORM entities carry identity keys, checks, defaults and index."""
    tables = SQLModel.metadata.tables
    ingest = tables["ingest_run"]
    item = tables["sample_item"]
    ingest_id = ingest.c.id
    item_id = item.c.id
    assert isinstance(ingest_id.server_default, Identity)
    assert ingest_id.server_default.always is True
    assert isinstance(item_id.server_default, Identity)
    assert item_id.server_default.always is True
    assert ingest.c.id.primary_key is True
    assert item.c.id.primary_key is True
    assert item.c.ingest_run_id.primary_key is False
    assert item.c.ingest_run_id.foreign_keys
    assert all(column.nullable is False for column in item.columns if column.name != "id")
    assert {c.name for c in ingest.columns} == {"id", "started_at", "source_ref"}
    assert {c.name for c in item.columns} == {"id", "ingest_run_id", "name", "created_at"}
    assert [index.name for index in item.indexes] == ["sample_item_ingest_run_id_idx"]


def test_postgres_engine_keeps_password_masked_in_url_str(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UC-DATA-ORM-01: postgres engine receives password, NullPool and a timeout."""
    captured: dict[str, Any] = {}
    sentinel = object()

    def fake_create_engine(url: URL, **kwargs: Any) -> Any:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return sentinel

    monkeypatch.setattr(sqlmodel_persistence, "create_engine", fake_create_engine)
    secret = Secret("example-token-not-real")
    assert postgres_engine("postgresql://user@localhost/db", secret) is sentinel
    url: URL = captured["url"]
    assert url.drivername == "postgresql+psycopg"
    assert url.password == secret.reveal()
    assert secret.reveal() not in str(url)
    assert captured["kwargs"] == {"poolclass": NullPool, "connect_args": {"connect_timeout": 3}}
    monkeypatch.undo()
    real = postgres_engine("postgresql://user@localhost/db", secret)
    assert isinstance(real.pool, NullPool)
    real.dispose()


def test_uc_data_orm_01_migration_config_and_default_revision(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: Alembic config pins ini and script dir; default revision is head."""
    engine = sqlite_engine(str(tmp_path / "default.sqlite3"))
    config = _config(engine)
    assert config.config_file_name == str(ALEMBIC_INI)
    assert (
        Path(config.get_main_option("script_location") or "") == ALEMBIC_INI.parent / "migrations"
    )
    migrate(engine)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").all() == [
            ("0002_sample_item_index",)
        ]


def test_significant_filters_only_sqlite_identity_defaults() -> None:
    """UC-DATA-ORM-01: only SQLite identity-only default diffs are ignored."""
    identity: tuple[Any, ...] = (
        "modify_default",
        None,
        "ingest_run",
        "id",
        {},
        None,
        Identity(always=True),
    )
    other: tuple[Any, ...] = ("modify_type", None, "sample_item", "name", {}, None, None)
    assert _significant([[identity]], "sqlite") == []
    assert _significant([[other]], "sqlite") == [[other]]
    assert _significant([[identity]], "postgresql") == [[identity]]
    assert _significant([[other], [identity]], "sqlite") == [[other]]
    assert _significant([[identity], [other]], "postgresql") == [[identity], [other]]
    assert _significant([other], "sqlite") == [[other]]


def test_uc_data_orm_n1_schema_drift_detects_type_and_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """UC-DATA-ORM-N1: schema checks compare types, server defaults and legacy ledger."""
    engine = sqlite_engine(str(tmp_path / "opts.sqlite3"))
    seen: dict[str, Any] = {}

    def fake_compare(context: MigrationContext, _metadata: object) -> list[object]:
        seen.update(context.opts)
        return []

    monkeypatch.setattr(alembic_runner, "compare_metadata", fake_compare)
    check_schema(engine)
    assert seen["compare_type"] is True
    assert seen["compare_server_default"] is True
    assert seen["include_object"] is include_object


class _MigrationModule(Protocol):
    def upgrade(self) -> None: ...

    def downgrade(self) -> None: ...


def _apply(engine: Engine, module: _MigrationModule, direction: str) -> None:
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            if direction == "upgrade":
                module.upgrade()
            else:
                module.downgrade()


def test_uc_data_orm_01_migration_versions_direct_upgrade_and_downgrade(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: each version upgrade and downgrade creates and drops exact schema."""
    assert v0001_initial_schema.revision == "0001_initial_schema"
    assert v0001_initial_schema.down_revision is None
    assert v0001_initial_schema.branch_labels is None
    assert v0001_initial_schema.depends_on is None
    assert v0002_sample_item_index.revision == "0002_sample_item_index"
    assert v0002_sample_item_index.down_revision == "0001_initial_schema"
    assert v0002_sample_item_index.branch_labels is None
    assert v0002_sample_item_index.depends_on is None
    assert isinstance(v0001_initial_schema.PRIMARY_KEY, BigInteger)
    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    assert v0001_initial_schema.PRIMARY_KEY.compile(dialect=dialect) == "BIGINT"
    assert isinstance(v0001_initial_schema.IDENTITY, Identity)
    assert v0001_initial_schema.IDENTITY.always is True

    engine = sqlite_engine(str(tmp_path / "direct.sqlite3"))
    _apply(engine, v0001_initial_schema, "upgrade")
    _apply(engine, v0001_initial_schema, "upgrade")
    inspector = inspect(engine)
    assert sorted(inspector.get_table_names()) == ["ingest_run", "sample_item"]
    assert [column["name"] for column in inspector.get_columns("ingest_run")] == [
        "id",
        "started_at",
        "source_ref",
    ]
    assert [column["name"] for column in inspector.get_columns("sample_item")] == [
        "id",
        "ingest_run_id",
        "name",
        "created_at",
    ]
    checks = {check["sqltext"] for check in inspector.get_check_constraints("ingest_run")}
    assert checks == {"length(trim(source_ref)) > 0"}
    item_checks = {check["sqltext"] for check in inspector.get_check_constraints("sample_item")}
    assert item_checks == {"length(trim(name)) > 0"}
    unique = inspector.get_unique_constraints("sample_item")
    assert [item["column_names"] for item in unique] == [["ingest_run_id", "name"]]
    fks = inspector.get_foreign_keys("sample_item")
    assert len(fks) == 1
    assert fks[0]["constrained_columns"] == ["ingest_run_id"]
    assert fks[0]["referred_table"] == "ingest_run"
    assert fks[0]["referred_columns"] == ["id"]
    assert fks[0]["options"] == {"ondelete": "RESTRICT"}
    assert inspector.get_pk_constraint("sample_item")["constrained_columns"] == ["id"]
    assert inspector.get_pk_constraint("ingest_run")["constrained_columns"] == ["id"]
    defaults = {column["name"]: column["default"] for column in inspector.get_columns("ingest_run")}
    assert defaults["started_at"] == "CURRENT_TIMESTAMP"
    item_defaults = {
        column["name"]: column["default"] for column in inspector.get_columns("sample_item")
    }
    assert item_defaults["created_at"] == "CURRENT_TIMESTAMP"
    assert inspector.get_indexes("sample_item") == []

    _apply(engine, v0002_sample_item_index, "upgrade")
    _apply(engine, v0002_sample_item_index, "upgrade")
    indexes = inspect(engine).get_indexes("sample_item")
    assert len(indexes) == 1
    assert indexes[0]["name"] == "sample_item_ingest_run_id_idx"
    assert indexes[0]["column_names"] == ["ingest_run_id"]
    assert indexes[0]["unique"] == 0

    _apply(engine, v0002_sample_item_index, "downgrade")
    assert inspect(engine).get_indexes("sample_item") == []
    _apply(engine, v0001_initial_schema, "downgrade")
    assert sorted(inspect(engine).get_table_names()) == []


def test_uc_data_orm_01_migration_version_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    """UC-DATA-ORM-01: each migration version issues the exact operations and arguments."""
    calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    class Recorder:
        def __getattr__(self, name: str) -> Any:
            def record(*args: Any, **kwargs: Any) -> None:
                calls.append((name, args, kwargs))

            return record

    monkeypatch.setattr(v0001_initial_schema, "op", Recorder())
    monkeypatch.setattr(v0002_sample_item_index, "op", Recorder())
    v0001_initial_schema.upgrade()

    ingest, sample = calls[0], calls[1]
    assert ingest[0] == "create_table"
    assert ingest[1][0] == "ingest_run"
    assert ingest[2] == {"if_not_exists": True}
    assert sample[0] == "create_table"
    assert sample[1][0] == "sample_item"
    assert sample[2] == {"if_not_exists": True}

    def description(call: tuple[str, tuple[Any, ...], dict[str, Any]]) -> dict[str, Any]:
        assert call[0] == "create_table"
        columns: dict[str, Any] = {}
        constraints: list[Any] = []
        for item in call[1][1:]:
            if isinstance(item, sa.Column):
                identity = (
                    item.server_default if isinstance(item.server_default, Identity) else None
                )
                default = None
                if item.server_default is not None and identity is None:
                    default = str(getattr(item.server_default, "arg", None))
                dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
                columns[item.name] = {
                    "type": str(item.type.compile(dialect=dialect)),
                    "timezone": getattr(item.type, "timezone", None),
                    "nullable": item.nullable,
                    "primary_key": item.primary_key,
                    "identity": identity is not None and identity.always,
                    "identity_object": identity is v0001_initial_schema.IDENTITY,
                    "default": default,
                    "foreign_keys": [fk.target_fullname for fk in item.foreign_keys],
                    "ondelete": [fk.ondelete for fk in item.foreign_keys],
                }
            elif isinstance(item, sa.CheckConstraint):
                constraints.append(("check", str(item.sqltext)))
            elif isinstance(item, sa.UniqueConstraint):
                constraints.append(("unique", list(getattr(item, "_pending_colargs", []))))
            else:
                raise AssertionError(f"unexpected table item: {item!r}")
        return {"columns": columns, "constraints": constraints}

    assert description(ingest) == {
        "columns": {
            "id": {
                "type": "BIGINT",
                "timezone": None,
                "nullable": False,
                "primary_key": True,
                "identity": True,
                "identity_object": True,
                "default": None,
                "foreign_keys": [],
                "ondelete": [],
            },
            "started_at": {
                "type": "TIMESTAMP WITH TIME ZONE",
                "timezone": True,
                "nullable": False,
                "primary_key": False,
                "identity": False,
                "identity_object": False,
                "default": "now()",
                "foreign_keys": [],
                "ondelete": [],
            },
            "source_ref": {
                "type": "TEXT",
                "timezone": None,
                "nullable": False,
                "primary_key": False,
                "identity": False,
                "identity_object": False,
                "default": None,
                "foreign_keys": [],
                "ondelete": [],
            },
        },
        "constraints": [("check", "length(trim(source_ref)) > 0")],
    }
    assert description(sample) == {
        "columns": {
            "id": {
                "type": "BIGINT",
                "timezone": None,
                "nullable": False,
                "primary_key": True,
                "identity": True,
                "identity_object": True,
                "default": None,
                "foreign_keys": [],
                "ondelete": [],
            },
            "ingest_run_id": {
                "type": "BIGINT",
                "timezone": None,
                "nullable": False,
                "primary_key": False,
                "identity": False,
                "identity_object": False,
                "default": None,
                "foreign_keys": ["ingest_run.id"],
                "ondelete": ["RESTRICT"],
            },
            "name": {
                "type": "TEXT",
                "timezone": None,
                "nullable": False,
                "primary_key": False,
                "identity": False,
                "identity_object": False,
                "default": None,
                "foreign_keys": [],
                "ondelete": [],
            },
            "created_at": {
                "type": "TIMESTAMP WITH TIME ZONE",
                "timezone": True,
                "nullable": False,
                "primary_key": False,
                "identity": False,
                "identity_object": False,
                "default": "now()",
                "foreign_keys": [],
                "ondelete": [],
            },
        },
        "constraints": [
            ("check", "length(trim(name)) > 0"),
            ("unique", ["ingest_run_id", "name"]),
        ],
    }

    calls.clear()
    v0002_sample_item_index.upgrade()
    assert calls == [
        (
            "create_index",
            ("sample_item_ingest_run_id_idx", "sample_item", ["ingest_run_id"]),
            {"unique": False, "if_not_exists": True},
        )
    ]
    calls.clear()
    v0002_sample_item_index.downgrade()
    assert calls == [
        ("drop_index", ("sample_item_ingest_run_id_idx",), {"table_name": "sample_item"})
    ]
    calls.clear()
    v0001_initial_schema.downgrade()
    assert calls == [("drop_table", ("sample_item",), {}), ("drop_table", ("ingest_run",), {})]


def test_map_error_flags_unreachable_sqlalchemy_error() -> None:
    """UC-DATA-ORM-N1: non-operational SQL errors map to BadInput; bare errors keep text."""
    error = IntegrityError("stmt", {}, Exception("duplicate"))
    mapped = map_error(error)
    assert isinstance(mapped, BadInput)
    assert str(mapped) == "sql error: duplicate"
    operational = OperationalError("stmt", {}, Exception("syntax problem"))
    assert str(map_error(operational)) == "sql error: syntax problem"
    bare = sa.exc.SQLAlchemyError("bare failure")
    assert str(map_error(bare)) == "sql error: bare failure"


def test_list_items_orders_by_id_in_sql(tmp_path: Path) -> None:
    """UC-DATA-ORM-01: list_items issues ORDER BY sample_item.id."""
    path = tmp_path / "order.sqlite3"
    engine = sqlite_engine(str(path))
    migrate(engine, "head")
    statements: list[str] = []

    @sa.event.listens_for(engine, "before_cursor_execute")
    def capture(
        _conn: object, _cursor: object, statement: str, _params: object, _ctx: object, _many: bool
    ) -> None:
        statements.append(statement)

    persistence = SqlModelPersistence(engine)
    assert persistence.list_items() == []
    assert persistence.list_items(1) == []
    assert any("ORDER BY sample_item.id" in statement for statement in statements)
