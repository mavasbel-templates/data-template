"""CLI inbound adapter: parses argv, calls the core through ports, maps errors to exit codes."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..core.errors import AppError, BadInput, Denied, Missing
from ..core.rows import plan_load
from ..ports.object_store_port import ObjectStorePort
from ..ports.secrets_port import SecretsPort
from ..ports.sql_port import SqlPort
from ..ports.store_port import StorePort


@dataclass(frozen=True)
class Deps:
    """Factories for each outbound port; each is called only by the command that needs it."""

    store: Callable[[], StorePort]
    secrets: Callable[[], SecretsPort]
    sql: Callable[[], SqlPort]
    objects: Callable[[], ObjectStorePort]


def _read(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise Missing(f"file missing: {path}") from error


def _write(path: str, data: bytes) -> None:
    try:
        Path(path).write_bytes(data)
    except OSError as error:
        raise Missing(f"cannot write file: {path}") from error


def _load(args: argparse.Namespace, deps: Deps) -> None:
    if args.file is not None:
        data = _read(args.file)
    else:
        data = deps.objects().get_object(args.object[0], args.object[1]).body
    sql, params = plan_load(data)
    print(f"loaded {deps.sql().execute(sql, params)} rows")


def _store_put(args: argparse.Namespace, deps: Deps) -> None:
    deps.store().put(args.key, args.value.encode())
    print(f"stored {args.key}")


def _store_get(args: argparse.Namespace, deps: Deps) -> None:
    value = deps.store().get(args.key)
    if value is None:
        raise Missing(f"key not found: {args.key}")
    try:
        print(value.decode())
    except UnicodeDecodeError as error:
        raise BadInput(f"value is not UTF-8 text: {args.key}") from error


def _store_delete(args: argparse.Namespace, deps: Deps) -> None:
    if not deps.store().delete(args.key):
        raise Missing(f"key not found: {args.key}")
    print(f"deleted {args.key}")


def _store_list(args: argparse.Namespace, deps: Deps) -> None:
    for key in deps.store().list(args.prefix):
        print(key)


def _secret_check(args: argparse.Namespace, deps: Deps) -> None:
    print(f"{args.name}={deps.secrets().get(args.name)}")


def _object_put(args: argparse.Namespace, deps: Deps) -> None:
    body = _read(args.file)
    print(deps.objects().put_object(args.bucket, args.key, body, args.content_type))


def _object_get(args: argparse.Namespace, deps: Deps) -> None:
    found = deps.objects().get_object(args.bucket, args.key)
    _write(args.out, found.body)
    print(f"{found.content_type} {found.etag}")


def _sql_execute(args: argparse.Namespace, deps: Deps) -> None:
    print(deps.sql().execute(args.sql, args.params))


def _sql_query(args: argparse.Namespace, deps: Deps) -> None:
    print(json.dumps(deps.sql().query(args.sql, args.params), default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dataload")
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser("load")
    source = load.add_mutually_exclusive_group(required=True)
    source.add_argument("--file")
    source.add_argument("--object", nargs=2)
    load.set_defaults(handler=_load)

    store = commands.add_parser("store").add_subparsers(dest="op", required=True)
    store_put = store.add_parser("put")
    store_put.add_argument("key")
    store_put.add_argument("value")
    store_put.set_defaults(handler=_store_put)
    store_get = store.add_parser("get")
    store_get.add_argument("key")
    store_get.set_defaults(handler=_store_get)
    store_delete = store.add_parser("delete")
    store_delete.add_argument("key")
    store_delete.set_defaults(handler=_store_delete)
    store_list = store.add_parser("list")
    store_list.add_argument("prefix", nargs="?", default="")
    store_list.set_defaults(handler=_store_list)

    secret = commands.add_parser("secret").add_subparsers(dest="op", required=True)
    secret_check = secret.add_parser("check")
    secret_check.add_argument("name")
    secret_check.set_defaults(handler=_secret_check)

    objects = commands.add_parser("object").add_subparsers(dest="op", required=True)
    object_put = objects.add_parser("put")
    object_put.add_argument("bucket")
    object_put.add_argument("key")
    object_put.add_argument("file")
    object_put.add_argument("--content-type", default="application/octet-stream")
    object_put.set_defaults(handler=_object_put)
    object_get = objects.add_parser("get")
    object_get.add_argument("bucket")
    object_get.add_argument("key")
    object_get.add_argument("out")
    object_get.set_defaults(handler=_object_get)

    sql = commands.add_parser("sql").add_subparsers(dest="op", required=True)
    sql_execute = sql.add_parser("execute")
    sql_execute.add_argument("sql")
    sql_execute.add_argument("params", nargs="*")
    sql_execute.set_defaults(handler=_sql_execute)
    sql_query = sql.add_parser("query")
    sql_query.add_argument("sql")
    sql_query.add_argument("params", nargs="*")
    sql_query.set_defaults(handler=_sql_query)
    return parser


def run(argv: Sequence[str] | None, deps: Deps) -> int:
    """argv None means sys.argv[1:], as argparse does."""
    args = build_parser().parse_args(argv)
    handler: Callable[[argparse.Namespace, Deps], None] = args.handler
    try:
        handler(args, deps)
    except Denied as error:
        print(f"audit event={error}", file=sys.stderr)
        return error.exit_code
    except AppError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.exit_code
    return 0
