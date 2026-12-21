"""Alembic environment: runs migrations online on the engine supplied by the runner."""

from __future__ import annotations

from alembic import context
from sqlalchemy import Engine
from sqlmodel import SQLModel

from data_template.persistence.alembic_runner import include_object
from data_template.persistence.models import IngestRunModel, SampleItemModel  # noqa: F401

config = context.config
target_metadata = SQLModel.metadata
connection: Engine = config.attributes["connection"]

with connection.connect() as sync_connection:
    context.configure(
        connection=sync_connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()
