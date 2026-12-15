"""Composition root: the only module that reads the environment; wires adapters into the CLI."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence

from .adapters.cli import Deps, run
from .adapters.env_file_secrets import EnvFileSecrets
from .adapters.file_object_store import FileObjectStore
from .adapters.file_store import FileStore
from .adapters.memory_object_store import MemoryObjectStore
from .adapters.memory_store import MemoryStore
from .adapters.postgres_sql import PostgresSql
from .adapters.sqlite_sql import SqliteSql
from .adapters.vault_shape_secrets import VaultShapeSecrets
from .core.errors import BadInput, Missing
from .ports.object_store_port import ObjectStorePort
from .ports.secrets_port import SecretsPort
from .ports.sql_port import SqlPort
from .ports.store_port import StorePort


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

    def sql() -> SqlPort:
        if _backend(env, "SQL_BACKEND", ("postgres", "sqlite")) == "sqlite":
            return SqliteSql(_setting(env, "SQLITE_PATH"))
        password = secrets().get(_setting(env, "PG_PASSWORD_SECRET"))
        return PostgresSql(_setting(env, "DATABASE_URL"), password)

    def objects() -> ObjectStorePort:
        if _backend(env, "OBJECT_BACKEND", ("file", "memory")) == "memory":
            return memory_objects
        return FileObjectStore(_setting(env, "OBJECT_ROOT"))

    return Deps(store=store, secrets=secrets, sql=sql, objects=objects)


def main(argv: Sequence[str] | None = None) -> int:
    return run(argv, build(os.environ))
