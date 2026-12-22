"""Masked secret value and the pure parsers for the secrets file formats."""

from __future__ import annotations

import json
import re

from data_template.core.errors import BadInput

ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
EXPORT_PREFIX = "export "


class Secret:
    """Masks itself in str, repr, f-strings, logs and ``json.dumps(..., default=str)``."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def masked(self) -> str:
        if len(self._value) > 8:
            return self._value[:4] + "****"
        return "****"

    def __str__(self) -> str:
        return self.masked()

    __repr__ = __str__


def _unquote(value: str, number: int) -> str:
    for quote in ("'", '"'):
        if value.startswith(quote):
            if len(value) < 2 or not value.endswith(quote):
                raise BadInput(f"malformed secrets file: line {number}")
            return value[1:-1]
    return value


def parse_env(data: bytes) -> dict[str, str]:
    """KEY=VALUE lines, optional ``export ``, # comments, quotes, no interpolation."""
    try:
        text = data.decode()
    except UnicodeDecodeError as error:
        raise BadInput("malformed secrets file: not UTF-8") from error
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.removeprefix(EXPORT_PREFIX).partition("=")
        key = key.strip()
        if not sep or ENV_KEY.fullmatch(key) is None:
            raise BadInput(f"malformed secrets file: line {number}")
        values[key] = _unquote(value.strip(), number)
    return values


def split_name(name: str) -> tuple[str, str]:
    """A vault-shape secret name is ``<path>#<key>``."""
    path, sep, key = name.partition("#")
    if not sep or not path or not key or "#" in key:
        raise BadInput(f"invalid secret name: {name!r}")
    return path, key


def _string_map(value: object) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    if not all(isinstance(item, str) for item in value.values()):
        return None
    return value


def parse_vault(data: bytes) -> dict[str, dict[str, str]]:
    """KV-v2 read-response shape per path: {path: {"data": {"data": {key: value}}}}."""
    try:
        document = json.loads(data)
    except ValueError as error:
        raise BadInput("malformed vault-shape file: invalid JSON") from error
    if not isinstance(document, dict):
        raise BadInput("malformed vault-shape file: top level must be an object")
    paths: dict[str, dict[str, str]] = {}
    for path, entry in document.items():
        outer = entry.get("data") if isinstance(entry, dict) else None
        inner = _string_map(outer.get("data")) if isinstance(outer, dict) else None
        if inner is None:
            raise BadInput(f"malformed vault-shape file: path {path!r}")
        paths[path] = inner
    return paths
