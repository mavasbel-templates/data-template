"""Unit tier: SecretsPort adapters on files under tmp_path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data_template.adapters.env_file_secrets import EnvFileSecrets
from data_template.adapters.vault_shape_secrets import VaultShapeSecrets
from data_template.core.errors import BadInput, Denied, Missing
from data_template.ports.secrets_port import SecretsPort

VAULT = {"db/app": {"data": {"data": {"password": "example-token-not-real"}}}}


def test_uc_data_secrets_01_env_file(tmp_path: Path) -> None:
    """UC-DATA-SECRETS-01: EnvFileSecrets returns a masked Secret."""
    path = tmp_path / "secrets.env"
    path.write_text("export PG_PASSWORD='example-token-not-real'\n", encoding="utf-8")
    secrets: SecretsPort = EnvFileSecrets(str(path))
    secret = secrets.get("PG_PASSWORD")
    assert secret.reveal() == "example-token-not-real"
    assert str(secret) == "exam****"


def test_uc_data_secrets_n1_env_file(tmp_path: Path) -> None:
    """UC-DATA-SECRETS-N1: missing file or key is missing; malformed line is bad input."""
    absent = tmp_path / "absent.env"
    with pytest.raises(Missing) as caught:
        EnvFileSecrets(str(absent)).get("A")
    assert str(caught.value) == f"secrets file missing: {absent}"
    path = tmp_path / "secrets.env"
    path.write_text("A=1\n", encoding="utf-8")
    with pytest.raises(Missing) as missing_key:
        EnvFileSecrets(str(path)).get("B")
    assert str(missing_key.value) == "secret not found: B"
    path.write_text("A=1\nbroken line\n", encoding="utf-8")
    with pytest.raises(BadInput) as bad:
        EnvFileSecrets(str(path)).get("A")
    assert str(bad.value) == "malformed secrets file: line 2"


def test_uc_data_secrets_01_vault_shape(tmp_path: Path) -> None:
    """UC-DATA-SECRETS-01: VaultShapeSecrets reads an allowed path#key."""
    path = tmp_path / "vault.json"
    path.write_text(json.dumps(VAULT), encoding="utf-8")
    secret = VaultShapeSecrets(str(path), ["other", "db/app"]).get("db/app#password")
    assert secret.reveal() == "example-token-not-real"


def test_uc_data_secrets_n1_vault_shape(tmp_path: Path) -> None:
    """UC-DATA-SECRETS-N1: denied path 4, missing file/path/key 3, malformed 2."""
    path = tmp_path / "vault.json"
    path.write_text(json.dumps(VAULT), encoding="utf-8")
    store = VaultShapeSecrets(str(path), ["db/app", "db/other"])
    with pytest.raises(Denied) as denied:
        VaultShapeSecrets(str(tmp_path / "absent.json"), []).get("db/app#password")
    assert str(denied.value) == "secret-denied path=db/app"
    with pytest.raises(BadInput) as bad_name:
        store.get("no-hash")
    assert str(bad_name.value) == "invalid secret name: 'no-hash'"
    with pytest.raises(Missing) as missing_path:
        store.get("db/other#password")
    assert str(missing_path.value) == "secret path not found: db/other"
    with pytest.raises(Missing) as missing_key:
        store.get("db/app#user")
    assert str(missing_key.value) == "secret not found: db/app#user"
    absent = tmp_path / "absent.json"
    with pytest.raises(Missing) as missing_file:
        VaultShapeSecrets(str(absent), ["db/app"]).get("db/app#password")
    assert str(missing_file.value) == f"secrets file missing: {absent}"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(BadInput) as malformed:
        store.get("db/app#password")
    assert str(malformed.value) == "malformed vault-shape file: invalid JSON"
