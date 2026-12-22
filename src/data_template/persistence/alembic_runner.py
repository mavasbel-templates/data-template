"""Alembic migration runner and schema validator built on the persistence engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.util.exc import CommandError
from sqlalchemy import Engine, Identity
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import SQLModel

from data_template.core.errors import BadInput
from data_template.persistence.models import IngestRunModel, SampleItemModel  # noqa: F401
from data_template.persistence.sqlmodel_persistence import map_error

ALEMBIC_INI = Path(__file__).with_name("alembic.ini")


def _config(engine: Engine) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["connection"] = engine
    return config


def include_object(_object: Any, name: Any, type_: Any, reflected: bool, compare_to: Any) -> bool:
    """Ignore the legacy raw-SQL migration ledger table during comparison."""
    return not (
        type_ == "table" and reflected and compare_to is None and name == "schema_migrations"
    )


def migrate(engine: Engine, revision: str = "head", *, downgrade: bool = False) -> None:
    """Apply upgrade or downgrade to *revision* on *engine*."""
    config = _config(engine)
    try:
        if downgrade:
            command.downgrade(config, revision)
        else:
            command.upgrade(config, revision)
    except CommandError as error:
        raise BadInput(f"migration error: {error}") from error
    except SQLAlchemyError as error:
        raise map_error(error) from error


def _sqlite_identity_diff(diff: object, dialect: str) -> bool:
    """SQLite has no IDENTITY clause; ignore identity-only default differences there."""
    return (
        dialect == "sqlite"
        and isinstance(diff, tuple)
        and bool(diff)
        and diff[0] == "modify_default"
        and any(isinstance(part, Identity) for part in diff)
    )


def _significant(diffs: list[Any], dialect: str) -> list[list[Any]]:
    groups: list[list[Any]] = []
    for item in diffs:
        group = item if isinstance(item, list) else [item]
        remaining = [diff for diff in group if not _sqlite_identity_diff(diff, dialect)]
        if remaining:
            groups.append(remaining)
    return groups


def check_schema(engine: Engine) -> None:
    """Raise BadInput when the migrated database differs from SQLModel metadata."""
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "compare_server_default": True,
                    "include_object": include_object,
                },
            )
            diffs = compare_metadata(context, SQLModel.metadata)
            dialect = connection.dialect.name
    except SQLAlchemyError as error:
        raise map_error(error) from error
    if _significant(diffs, dialect):
        raise BadInput("schema drift detected")
