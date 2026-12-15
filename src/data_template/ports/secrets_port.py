"""SecretsPort: named secrets returned masked."""

from __future__ import annotations

from typing import Protocol

from ..core.secrets import Secret


class SecretsPort(Protocol):
    def get(self, name: str) -> Secret: ...
