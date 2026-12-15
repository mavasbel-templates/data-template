"""Unit tier: pure core (rows, keys, secrets parsing). No I/O."""

from __future__ import annotations

import json

import pytest

from data_template.core.errors import AppError, BadInput, Denied, Missing
from data_template.core.keys import (
    StoredObject,
    etag,
    validate_bucket,
    validate_key,
    validate_object_key,
)
from data_template.core.rows import Item, insert_plan, parse_jsonl, plan_load, validate_row
from data_template.core.secrets import Secret, parse_env, parse_vault, split_name


def test_exit_codes_follow_the_contract() -> None:
    assert (BadInput.exit_code, Missing.exit_code, Denied.exit_code) == (2, 3, 4)
    assert issubclass(BadInput, AppError)
    assert issubclass(Missing, AppError)
    assert issubclass(Denied, AppError)


def test_uc_data_01_valid_row_is_trimmed() -> None:
    """UC-DATA-01: a valid row validates and is trimmed."""
    assert validate_row({"name": "  placeholder-alpha  ", "ingest_run_id": 3}) == Item(
        ingest_run_id=3, name="placeholder-alpha"
    )


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"ingest_run_id": 1}, "name must be a string"),
        ({"name": "", "ingest_run_id": 1}, "name must not be empty or blank"),
        ({"name": "   ", "ingest_run_id": 1}, "name must not be empty or blank"),
        ({"name": "x"}, "ingest_run_id must be an integer"),
        ({"name": "x", "ingest_run_id": True}, "ingest_run_id must be an integer"),
        ({"name": "x", "ingest_run_id": "1"}, "ingest_run_id must be an integer"),
        ({"name": "x", "ingest_run_id": 0}, "ingest_run_id must be positive"),
        ({"name": "x", "ingest_run_id": -1}, "ingest_run_id must be positive"),
    ],
)
def test_uc_data_n1_invalid_rows(row: dict[str, object], message: str) -> None:
    """UC-DATA-N1: every invalid row is bad input with an exact message."""
    with pytest.raises(BadInput) as caught:
        validate_row(row)
    assert str(caught.value) == message


def test_parse_jsonl_skips_blank_lines_and_keeps_order() -> None:
    data = b'{"a": 1}\n\n   \n{"b": "\xc3\xa9"}\n'
    assert parse_jsonl(data) == [{"a": 1}, {"b": "é"}]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"\xff", "rows are not UTF-8"),
        (b'{"a": 1}\n\n{nope}\n', "line 3: invalid JSON"),
        (b'{"a": 1}\n[1]\n', "line 2: row must be a JSON object"),
    ],
)
def test_parse_jsonl_rejects_bad_input(data: bytes, message: str) -> None:
    with pytest.raises(BadInput) as caught:
        parse_jsonl(data)
    assert str(caught.value) == message


def test_insert_plan_is_one_parameterised_statement() -> None:
    items = [Item(7, "placeholder-alpha"), Item(8, "placeholder-beta")]
    assert insert_plan(items) == (
        "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?), (?, ?)",
        [7, "placeholder-alpha", 8, "placeholder-beta"],
    )


def test_insert_plan_rejects_empty_input() -> None:
    with pytest.raises(BadInput) as caught:
        insert_plan([])
    assert str(caught.value) == "no rows to load"


def test_plan_load_validates_every_row_before_planning() -> None:
    assert plan_load(b'{"name": " x ", "ingest_run_id": 1}\n') == (
        "INSERT INTO sample_item (ingest_run_id, name) VALUES (?, ?)",
        [1, "x"],
    )
    with pytest.raises(BadInput):
        plan_load(b'{"name": "x", "ingest_run_id": 1}\n{"name": ""}\n')


@pytest.mark.parametrize("key", ["a", "a/b.c", "A-1_z/.hidden/x..y", "..x"])
def test_uc_data_store_01_valid_keys(key: str) -> None:
    """UC-DATA-STORE-01: keys matching the grammar pass unchanged."""
    assert validate_key(key) == key


@pytest.mark.parametrize("key", ["", ".", "..", "a/./b", "a/../b", "a//b", "/a", "a/", "a b", "é"])
def test_uc_data_store_n1_invalid_keys(key: str) -> None:
    """UC-DATA-STORE-N1: keys outside the grammar are bad input."""
    with pytest.raises(BadInput) as caught:
        validate_key(key)
    assert str(caught.value) == f"invalid key: {key!r}"


def test_uc_data_obj_01_object_key_and_bucket() -> None:
    """UC-DATA-OBJ-01: valid bucket and object key pass; etag is sha256 hex."""
    assert validate_object_key("rows/sample.jsonl") == "rows/sample.jsonl"
    assert validate_bucket("my-bucket.01") == "my-bucket.01"
    assert etag(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert StoredObject(b"b", "t", "e") == (b"b", "t", "e")


@pytest.mark.parametrize("bucket", ["ab", "Abc", "-ab", "ab-", "a_b", "a" * 64, ""])
def test_uc_data_obj_n1_invalid_bucket(bucket: str) -> None:
    """UC-DATA-OBJ-N1: buckets outside the S3 rule are bad input."""
    with pytest.raises(BadInput) as caught:
        validate_bucket(bucket)
    assert str(caught.value) == f"invalid bucket: {bucket!r}"


def test_uc_data_obj_n1_reserved_and_invalid_object_keys() -> None:
    """UC-DATA-OBJ-N1: sidecar names and bad keys are rejected."""
    for key in ("x.meta.json", "a/b.meta.json", "a/../b"):
        with pytest.raises(BadInput) as caught:
            validate_object_key(key)
        assert str(caught.value) == f"invalid key: {key!r}"
    assert validate_bucket("a" * 63) == "a" * 63
    assert validate_bucket("abc") == "abc"


@pytest.mark.parametrize(
    ("value", "masked"),
    [("", "****"), ("12345678", "****"), ("123456789", "1234****"), ("example-token", "exam****")],
)
def test_uc_data_secrets_01_secret_masks_everywhere(value: str, masked: str) -> None:
    """UC-DATA-SECRETS-01: Secret masks in str, repr, f-strings and JSON; reveal returns it."""
    secret = Secret(value)
    assert secret.reveal() == value
    assert secret.masked() == masked
    assert str(secret) == masked
    assert f"{secret}" == masked
    assert repr(secret) == masked
    assert f"{secret!r}" == masked
    assert json.dumps({"s": secret}, default=str) == json.dumps({"s": masked})


def test_uc_data_secrets_01_parse_env_formats() -> None:
    """UC-DATA-SECRETS-01: the env-file grammar."""
    data = (
        b"# comment\n"
        b"\n"
        b"   # indented comment\n"
        b"PLAIN=value-1\n"
        b"export EXPORTED=value-2\n"
        b"  SPACED = spaced value  \n"
        b"SINGLE='single # quoted'\n"
        b'DOUBLE="double=quoted"\n'
        b'EMPTYQ=""\n'
        b"EMPTY=\n"
        b"NOINTERP=$PLAIN\n"
        b"EQ=a=b\n"
        b"_U9=x\n"
    )
    assert parse_env(data) == {
        "PLAIN": "value-1",
        "EXPORTED": "value-2",
        "SPACED": "spaced value",
        "SINGLE": "single # quoted",
        "DOUBLE": "double=quoted",
        "EMPTYQ": "",
        "EMPTY": "",
        "NOINTERP": "$PLAIN",
        "EQ": "a=b",
        "_U9": "x",
    }


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"\xff", "malformed secrets file: not UTF-8"),
        (b"A=1\nNOEQUALS\n", "malformed secrets file: line 2"),
        (b"A=1\n\n1BAD=x\n", "malformed secrets file: line 3"),
        (b"BAD-KEY=x\n", "malformed secrets file: line 1"),
        (b"=x\n", "malformed secrets file: line 1"),
        (b"A='open\n", "malformed secrets file: line 1"),
        (b'A="open\n', "malformed secrets file: line 1"),
        (b"A='\n", "malformed secrets file: line 1"),
        (b"A=\"mixed'\n", "malformed secrets file: line 1"),
    ],
)
def test_uc_data_secrets_n1_parse_env_malformed(data: bytes, message: str) -> None:
    """UC-DATA-SECRETS-N1: malformed env files are bad input with the line number only."""
    with pytest.raises(BadInput) as caught:
        parse_env(data)
    assert str(caught.value) == message


def test_split_name() -> None:
    assert split_name("db/app#password") == ("db/app", "password")
    for name in ("nohash", "#key", "path#", "a#b#c", ""):
        with pytest.raises(BadInput) as caught:
            split_name(name)
        assert str(caught.value) == f"invalid secret name: {name!r}"


def test_parse_vault_shape() -> None:
    document = {
        "db/app": {"data": {"data": {"password": "pw-1", "user": "u"}, "metadata": {"version": 1}}},
        "empty": {"data": {"data": {}}},
    }
    assert parse_vault(json.dumps(document).encode()) == {
        "db/app": {"password": "pw-1", "user": "u"},
        "empty": {},
    }


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("{not json", "malformed vault-shape file: invalid JSON"),
        ("[]", "malformed vault-shape file: top level must be an object"),
        ('{"p": []}', "malformed vault-shape file: path 'p'"),
        ('{"p": {}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": []}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": []}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": {"k": 1}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"data": {"k": "v", "j": 1}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"meta": {"data": {"k": "v"}}}}', "malformed vault-shape file: path 'p'"),
        ('{"p": {"data": {"meta": {"k": "v"}}}}', "malformed vault-shape file: path 'p'"),
    ],
)
def test_uc_data_secrets_n1_parse_vault_malformed(document: str, message: str) -> None:
    """UC-DATA-SECRETS-N1: malformed vault-shape JSON or shape is bad input."""
    with pytest.raises(BadInput) as caught:
        parse_vault(document.encode())
    assert str(caught.value) == message
