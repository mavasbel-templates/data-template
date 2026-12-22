"""Composition root: the only module that reads the environment; wires adapters into the CLI."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

from sqlalchemy import Engine

from data_template.adapters.cli import Deps, run
from data_template.adapters.env_file_secrets import EnvFileSecrets
from data_template.adapters.file_object_store import FileObjectStore
from data_template.adapters.file_store import FileStore
from data_template.adapters.memory_object_store import MemoryObjectStore
from data_template.adapters.memory_store import MemoryStore
from data_template.adapters.postgres_sql import PostgresSql
from data_template.adapters.sqlite_sql import SqliteSql
from data_template.adapters.vault_shape_secrets import VaultShapeSecrets
from data_template.core.errors import BadInput, Missing
from data_template.persistence.alembic_runner import check_schema, migrate
from data_template.persistence.sqlmodel_persistence import (
    SqlModelPersistence,
    postgres_engine,
    sqlite_engine,
)
from data_template.ports.object_store_port import ObjectStorePort
from data_template.ports.persistence_port import PersistencePort
from data_template.ports.secrets_port import SecretsPort
from data_template.ports.sql_port import SqlPort
from data_template.ports.store_port import StorePort


def _setting(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not value:
        raise Missing(f"setting missing: {name}")
    return value


def _backend(env: Mapping[str, str], name: str, choices: tuple[str, ...]) -> str:
    value = _setting(env, name)
    if value not in choices:
        raise BadInput(f"{name} must be one of: {', '.join(choices)}")
    return value


def build(env: Mapping[str, str]) -> Deps:
    """Wire one process: the memory backends live as long as the returned Deps."""
    memory_store = MemoryStore()
    memory_objects = MemoryObjectStore()

    def store() -> StorePort:
        if _backend(env, "STORE_BACKEND", ("file", "memory")) == "memory":
            return memory_store
        return FileStore(_setting(env, "STORE_ROOT"))

    def secrets() -> SecretsPort:
        backend = _backend(env, "SECRETS_BACKEND", ("envfile", "vault-shape"))
        path = _setting(env, "SECRETS_FILE")
        if backend == "envfile":
            return EnvFileSecrets(path)
        allowed = env.get("SECRETS_ALLOWED_PATHS", "").split(",")
        return VaultShapeSecrets(path, [item.strip() for item in allowed if item.strip()])

    def engine() -> Engine:
        if _backend(env, "SQL_BACKEND", ("postgres", "sqlite")) == "sqlite":
            return sqlite_engine(_setting(env, "SQLITE_PATH"))
        password = secrets().get(_setting(env, "PG_PASSWORD_SECRET"))
        return postgres_engine(_setting(env, "DATABASE_URL"), password)

    def sql() -> SqlPort:
        if _backend(env, "SQL_BACKEND", ("postgres", "sqlite")) == "sqlite":
            return SqliteSql(_setting(env, "SQLITE_PATH"))
        password = secrets().get(_setting(env, "PG_PASSWORD_SECRET"))
        return PostgresSql(_setting(env, "DATABASE_URL"), password)

    def persistence() -> PersistencePort:
        return SqlModelPersistence(engine())

    def migrate_to(revision: str, downgrade: bool) -> None:
        active = engine()
        try:
            migrate(active, revision, downgrade=downgrade)
        finally:
            active.dispose()

    def validate_schema() -> None:
        active = engine()
        try:
            check_schema(active)
        finally:
            active.dispose()

    def objects() -> ObjectStorePort:
        if _backend(env, "OBJECT_BACKEND", ("file", "memory")) == "memory":
            return memory_objects
        return FileObjectStore(_setting(env, "OBJECT_ROOT"))

    return Deps(
        store=store,
        secrets=secrets,
        sql=sql,
        objects=objects,
        persistence=persistence,
        migrate=migrate_to,
        check_schema=validate_schema,
    )


def main(argv: Sequence[str] | None = None) -> int:
    return run(argv, build(os.environ))
