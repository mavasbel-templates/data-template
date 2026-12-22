"""FileStore: StorePort on a directory, one file per key, atomic writes."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from data_template.core.errors import BadInput, Missing
from data_template.core.keys import validate_key


def _atomic_write(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
    except OSError:
        os.unlink(temp)
        raise


class FileStore:
    def __init__(self, root: str) -> None:
        self._root = Path(root)

    def _existing_root(self) -> Path:
        if not self._root.is_dir():
            raise Missing(f"store root missing: {self._root}")
        return self._root

    def _path(self, key: str) -> Path:
        validate_key(key)
        return self._existing_root() / key

    def get(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def put(self, key: str, value: bytes) -> None:
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(path, value)
        except OSError as error:
            raise BadInput(f"cannot write key: {key!r}") from error

    def delete(self, key: str) -> bool:
        path = self._path(key)
        if not path.is_file():
            return False
        path.unlink()
        return True

    def list(self, prefix: str) -> list[str]:
        root = self._existing_root()
        keys = (path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
        return sorted(key for key in keys if key.startswith(prefix))
