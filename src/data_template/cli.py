"""data-composition: CLI wiring for the seed loader."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from .core import ValidationError
from .loader import Loader
from .port import StoreError
from .postgres import PostgresStore


def read_rows(path: str) -> list[dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as handle:  # pragma: no mutate (UTF-8 locale)
            return [json.loads(line) for line in handle if line.strip()]
    except (OSError, json.JSONDecodeError) as error:
        raise ValidationError(f"cannot read rows: {error}") from error


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="dataload")
    parser.add_argument("--dsn", required=True, help="Postgres connection string")
    parser.add_argument("--file", required=True, help="JSONL rows to load")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None, store: PostgresStore | None = None) -> int:
    args = parse_args(
        sys.argv[1:] if argv is None else argv  # pragma: no mutate (None reads sys.argv)
    )
    loader = Loader(store if store is not None else PostgresStore(args.dsn))
    try:
        count = loader.load(read_rows(args.file))
    except ValidationError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except StoreError as error:
        print(f"error: load failed: {error}", file=sys.stderr)
        return 1
    print(f"loaded {count} rows")
    return 0
