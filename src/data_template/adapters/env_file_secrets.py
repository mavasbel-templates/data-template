"""EnvFileSecrets: SecretsPort over a KEY=VALUE file."""

from __future__ import annotations

from pathlib import Path

from data_template.core.errors import Missing
from data_template.core.secrets import Secret, parse_env


class EnvFileSecrets:
    def __init__(self, path: str) -> None:
        self._path = Path(path)

    def get(self, name: str) -> Secret:
        try:
            data = self._path.read_bytes()
        except OSError as error:
            raise Missing(f"secrets file missing: {self._path}") from error
        values = parse_env(data)
        if name not in values:
            raise Missing(f"secret not found: {name}")
        return Secret(values[name])
