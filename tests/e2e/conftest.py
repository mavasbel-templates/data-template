"""e2e fixtures: the real composition root on temp dirs with sqlite and file backends."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from data_template.adapters.cli import Deps, run
from data_template.composition import build

SETTINGS = (
    "STORE_BACKEND",
    "STORE_ROOT",
    "SECRETS_BACKEND",
    "SECRETS_FILE",
    "SECRETS_ALLOWED_PATHS",
    "SQL_BACKEND",
    "SQLITE_PATH",
    "DATABASE_URL",
    "PG_PASSWORD_SECRET",
    "OBJECT_BACKEND",
    "OBJECT_ROOT",
)


@dataclass
class App:
    """Runs dataload argv through build(env) and run; one Deps per App, like one process."""

    root: Path
    capsys: pytest.CaptureFixture[str]
    env: dict[str, str] = field(default_factory=dict)
    _deps: Deps | None = None

    def __call__(self, *argv: str) -> tuple[int, str, str]:
        if self._deps is None:
            self._deps = build(self.env)
        code = run(list(argv), self._deps)
        out, err = self.capsys.readouterr()
        return code, out, err

    def fresh(self, **changes: str) -> App:
        """A new process with changed settings (an empty value removes the setting)."""
        env = {**self.env, **changes}
        return App(self.root, self.capsys, {k: v for k, v in env.items() if v})


@pytest.fixture
def app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Iterator[App]:
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "store").mkdir()
    (tmp_path / "objects").mkdir()
    secrets = tmp_path / "secrets.env"
    secrets.write_text("TOKEN=example-token-not-real\n", encoding="utf-8")
    env = {
        "STORE_BACKEND": "file",
        "STORE_ROOT": str(tmp_path / "store"),
        "SECRETS_BACKEND": "envfile",
        "SECRETS_FILE": str(secrets),
        "SQL_BACKEND": "sqlite",
        "SQLITE_PATH": str(tmp_path / "data.sqlite3"),
        "OBJECT_BACKEND": "file",
        "OBJECT_ROOT": str(tmp_path / "objects"),
    }
    yield App(tmp_path, capsys, env)
