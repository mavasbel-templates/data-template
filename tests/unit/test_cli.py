from __future__ import annotations

import json

import pytest

from data_template.cli import main, parse_args, read_rows
from data_template.core import Item


class FakeStore:
    def ping(self) -> bool:
        return True

    def add_items(self, items: list[Item]) -> int:
        return len(items)


def test_read_rows_rejects_missing_file(tmp_path: object) -> None:
    from pathlib import Path

    missing = Path(str(tmp_path)) / "nope.jsonl"
    with pytest.raises(ValueError, match="cannot read rows"):
        read_rows(str(missing))


def test_read_rows_rejects_bad_json(tmp_path: object) -> None:
    from pathlib import Path

    bad = Path(str(tmp_path)) / "bad.jsonl"
    bad.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read rows"):
        read_rows(str(bad))


def test_parse_args_requires_dsn_and_file() -> None:
    with pytest.raises(SystemExit):
        parse_args([])


def test_main_success(tmp_path: object) -> None:
    from pathlib import Path

    rows = Path(str(tmp_path)) / "rows.jsonl"
    rows.write_text(json.dumps({"name": "Ada", "ingest_run_id": 1}) + "\n", encoding="utf-8")
    assert main(["--dsn", "ignored", "--file", str(rows)], store=FakeStore()) == 0  # type: ignore[arg-type]


def test_main_validation_error(tmp_path: object) -> None:
    from pathlib import Path

    rows = Path(str(tmp_path)) / "rows.jsonl"
    rows.write_text(json.dumps({"name": "", "ingest_run_id": 1}) + "\n", encoding="utf-8")
    assert main(["--dsn", "ignored", "--file", str(rows)], store=FakeStore()) == 2  # type: ignore[arg-type]


def test_main_store_error(tmp_path: object) -> None:
    from pathlib import Path

    from data_template.port import StoreError

    class FailingStore(FakeStore):
        def add_items(self, items: list[Item]) -> int:
            raise StoreError("duplicate key")

    rows = Path(str(tmp_path)) / "rows.jsonl"
    rows.write_text(json.dumps({"name": "Ada", "ingest_run_id": 1}) + "\n", encoding="utf-8")
    assert main(["--dsn", "ignored", "--file", str(rows)], store=FailingStore()) == 1  # type: ignore[arg-type]
