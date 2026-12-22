"""SQLModel repository/adapter implementing PersistencePort."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

import psycopg
from sqlalchemy import Engine, create_engine, event, make_url
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from data_template.core.errors import BadInput, Missing
from data_template.core.secrets import Secret
from data_template.persistence.models import IngestRunModel, SampleItemModel
from data_template.ports.persistence_port import IngestRunRecord, SampleItemRecord


def sqlite_engine(path: str) -> Engine:
    """Create a SQLAlchemy engine for a SQLite file with foreign keys enforced."""
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: sqlite3.Connection, _record: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    return engine


def postgres_engine(dsn: str, password: Secret) -> Engine:
    """Create a SQLAlchemy engine for a password-free DSN plus a masked Secret."""
    url = make_url(dsn).set(
        drivername="postgresql+psycopg",
        password=password.reveal(),
    )
    return create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 3})


def _run_record(row: IngestRunModel) -> IngestRunRecord:
    return IngestRunRecord(source_ref=row.source_ref, id=row.id)


def _item_record(row: SampleItemModel) -> SampleItemRecord:
    return SampleItemRecord(
        ingest_run_id=row.ingest_run_id,
        name=row.name,
        id=row.id,
    )


def _original(error: SQLAlchemyError) -> str:
    return str(getattr(error, "orig", error))


def _is_unreachable(error: OperationalError) -> bool:
    return isinstance(error.orig, psycopg.OperationalError) or "unable to open database file" in (
        _original(error)
    )


def map_error(error: SQLAlchemyError) -> BadInput | Missing:
    """Map SQLAlchemy errors to the CLI error contract without leaking credentials."""
    if isinstance(error, OperationalError) and _is_unreachable(error):
        return Missing("database unreachable")
    return BadInput(f"sql error: {_original(error)}")


class SqlModelPersistence:
    """SQLModel-backed persistence adapter behind PersistencePort."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create_run(self, source_ref: str) -> IngestRunRecord:
        row = IngestRunModel(source_ref=source_ref)
        try:
            with Session(self._engine) as session:
                session.add(row)
                session.commit()
                session.refresh(row)
        except SQLAlchemyError as error:
            raise map_error(error) from error
        return _run_record(row)

    def save_items(self, items: Sequence[SampleItemRecord]) -> int:
        rows = [SampleItemModel(ingest_run_id=item.ingest_run_id, name=item.name) for item in items]
        try:
            with Session(self._engine) as session:
                session.add_all(rows)
                session.commit()
        except SQLAlchemyError as error:
            raise map_error(error) from error
        return len(rows)

    def list_items(self, ingest_run_id: int | None = None) -> list[SampleItemRecord]:
        statement = select(SampleItemModel).order_by(SampleItemModel.id)  # type: ignore[arg-type]
        if ingest_run_id is not None:
            statement = statement.where(SampleItemModel.ingest_run_id == ingest_run_id)
        try:
            with Session(self._engine) as session:
                rows = session.exec(statement).all()
        except SQLAlchemyError as error:
            raise map_error(error) from error
        return [_item_record(row) for row in rows]
