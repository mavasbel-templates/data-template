"""Row parsing, validation and the single-statement insert plan (UC-DATA-01/N1)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .errors import BadInput

INSERT_PREFIX = "INSERT INTO sample_item (ingest_run_id, name) VALUES "


@dataclass(frozen=True)
class Item:
    ingest_run_id: int
    name: str


def validate_row(raw: Mapping[str, object]) -> Item:
    name = raw.get("name")
    if not isinstance(name, str):
        raise BadInput("name must be a string")
    trimmed = name.strip()
    if not trimmed:
        raise BadInput("name must not be empty or blank")

    run_id = raw.get("ingest_run_id")
    if isinstance(run_id, bool) or not isinstance(run_id, int):
        raise BadInput("ingest_run_id must be an integer")
    if run_id <= 0:
        raise BadInput("ingest_run_id must be positive")

    return Item(ingest_run_id=run_id, name=trimmed)


def parse_jsonl(data: bytes) -> list[dict[str, object]]:
    try:
        text = data.decode()
    except UnicodeDecodeError as error:
        raise BadInput("rows are not UTF-8") from error
    rows: list[dict[str, object]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise BadInput(f"line {number}: invalid JSON") from error
        if not isinstance(row, dict):
            raise BadInput(f"line {number}: row must be a JSON object")
        rows.append(row)
    return rows


def insert_plan(items: Sequence[Item]) -> tuple[str, list[object]]:
    """One INSERT statement for every row, so a failing row leaves no partial load."""
    if not items:
        raise BadInput("no rows to load")
    values = ", ".join("(?, ?)" for _ in items)
    params: list[object] = []
    for item in items:
        params.extend((item.ingest_run_id, item.name))
    return INSERT_PREFIX + values, params


def plan_load(data: bytes) -> tuple[str, list[object]]:
    """Validate every row before any write is planned."""
    return insert_plan([validate_row(row) for row in parse_jsonl(data)])
