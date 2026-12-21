"""PersistencePort: ORM-neutral persistence contract for ingest runs and sample items."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class IngestRunRecord:
    """Persistence abstraction type for one ingest run; no ORM or framework fields."""

    source_ref: str
    id: int | None = None


@dataclass(frozen=True)
class SampleItemRecord:
    """Persistence abstraction type for one sample item; no ORM or framework fields."""

    ingest_run_id: int
    name: str
    id: int | None = None


class PersistencePort(Protocol):
    """Outbound persistence port implemented by ORM adapters and test fakes."""

    def create_run(self, source_ref: str) -> IngestRunRecord:
        """Insert one ingest run and return it with the assigned id."""

    def save_items(self, items: Sequence[SampleItemRecord]) -> int:
        """Insert every item in one transaction and return the saved count."""

    def list_items(self, ingest_run_id: int | None = None) -> list[SampleItemRecord]:
        """Return items ordered by id, optionally filtered by ingest run."""
