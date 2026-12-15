"""Give every pytest process its own temporary root.

mutmut runs many pytest sessions in parallel; pytest's shared numbered
`pytest-of-<user>` directories and their clean-up would race between them.
"""

from __future__ import annotations

import shutil
import tempfile

import pytest

_OWNED: list[str] = []


def pytest_configure(config: pytest.Config) -> None:
    if config.option.basetemp is None:
        config.option.basetemp = tempfile.mkdtemp(prefix="pytest-run-")
        _OWNED.append(config.option.basetemp)


def pytest_unconfigure(config: pytest.Config) -> None:
    for path in _OWNED:
        shutil.rmtree(path, ignore_errors=True)
