"""data-core: pure validation. No external imports."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


class ValidationError(ValueError):
    """A row violates the sample domain contract (UC-DATA-N1)."""


@dataclass(frozen=True)
class Item:
    ingest_run_id: int
    name: str


def validate_row(raw: Mapping[str, object]) -> Item:
    name = raw.get("name")
    if not isinstance(name, str):
        raise ValidationError("name must be a string")
    trimmed = name.strip()
    if not trimmed:
        raise ValidationError("name must not be empty or blank")

    run_id = raw.get("ingest_run_id")
    if isinstance(run_id, bool) or not isinstance(run_id, int):
        raise ValidationError("ingest_run_id must be an integer")
    if run_id <= 0:
        raise ValidationError("ingest_run_id must be positive")

    return Item(ingest_run_id=run_id, name=trimmed)
