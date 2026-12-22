"""VaultShapeSecrets: SecretsPort over a KV-v2 shaped JSON file; no network, no SDK."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from data_template.core.errors import Denied, Missing
from data_template.core.secrets import Secret, parse_vault, split_name


class VaultShapeSecrets:
    def __init__(self, path: str, allowed_paths: Iterable[str]) -> None:
        self._path = Path(path)
        self._allowed = frozenset(allowed_paths)

    def get(self, name: str) -> Secret:
        path, key = split_name(name)
        if path not in self._allowed:
            raise Denied(f"secret-denied path={path}")
        try:
            data = self._path.read_bytes()
        except OSError as error:
            raise Missing(f"secrets file missing: {self._path}") from error
        values = parse_vault(data).get(path)
        if values is None:
            raise Missing(f"secret path not found: {path}")
        if key not in values:
            raise Missing(f"secret not found: {name}")
        return Secret(values[key])
