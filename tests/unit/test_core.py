from __future__ import annotations

import pytest

from data_template.core import Item, ValidationError, validate_row


def test_valid_row_is_trimmed() -> None:
    assert validate_row({"name": "  Ada  ", "ingest_run_id": 3}) == Item(
        ingest_run_id=3, name="Ada"
    )


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"ingest_run_id": 1}, "name must be a string"),
        ({"name": "", "ingest_run_id": 1}, "name must not be empty or blank"),
        ({"name": "   ", "ingest_run_id": 1}, "name must not be empty or blank"),
        ({"name": "Ada"}, "ingest_run_id must be an integer"),
        ({"name": "Ada", "ingest_run_id": True}, "ingest_run_id must be an integer"),
        ({"name": "Ada", "ingest_run_id": "1"}, "ingest_run_id must be an integer"),
        ({"name": "Ada", "ingest_run_id": 0}, "ingest_run_id must be positive"),
        ({"name": "Ada", "ingest_run_id": -1}, "ingest_run_id must be positive"),
    ],
)
def test_invalid_rows_raise_validation_error(row: object, message: str) -> None:
    with pytest.raises(ValidationError) as caught:
        validate_row(row)  # type: ignore[arg-type]
    assert str(caught.value) == message
