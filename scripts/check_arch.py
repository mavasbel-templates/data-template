"""Architecture gate for the hexagonal layout of src/data_template.

Rules:
- core imports only the standard library and other core modules;
- ports import only the standard library and core;
- adapters import the standard library, third-party packages, core and ports, never
  another adapter or the persistence layer;
- persistence imports the standard library, third-party ORM/migration packages, core
  and ports, never an adapter or composition;
- ORM and migration packages (sqlmodel, sqlalchemy, alembic) are forbidden in core,
  ports and adapters;
- composition wires every layer;
- only composition.py reads the environment (os.environ, os.getenv, environ);
- no absolute home or temp path literals anywhere in the package.
"""

from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = "data_template"
SRC = ROOT / "src" / PACKAGE
ALLOWED = {
    "core": {"core"},
    "ports": {"core"},
    "adapters": {"core", "ports"},
    "persistence": {"core", "ports"},
    "composition": {"core", "ports", "adapters", "persistence"},
}
ORM_PACKAGES = {"sqlmodel", "sqlalchemy", "alembic"}
ORM_FORBIDDEN_LAYERS = {"core", "ports", "adapters"}


def layer_of(path: pathlib.Path) -> str:
    parts = path.relative_to(SRC).parts
    return parts[0] if len(parts) > 1 else path.stem


def imported(path: pathlib.Path, tree: ast.AST) -> list[tuple[int, str]]:
    """Absolute module names imported by the file, with relative imports resolved."""
    package = (PACKAGE, *path.relative_to(SRC).parent.parts)
    names: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - node.level + 1]
                module = ".".join((*base, node.module) if node.module else base)
            else:
                module = node.module or ""
            names.append((node.lineno, module))
    return names


def check(path: pathlib.Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    layer = layer_of(path)
    name = path.relative_to(SRC).as_posix()
    failures: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            failures.append(f"{name}:{node.lineno}: relative import (use data_template.*)")
    for lineno, module in imported(path, tree):
        top = module.split(".")[0]
        if top == "__future__":
            continue
        if top == PACKAGE:
            target = module.split(".")[1] if "." in module else ""
            if layer == "adapters" and target == "adapters":
                failures.append(f"{name}:{lineno}: adapter imports another adapter ({module})")
            elif target not in ALLOWED.get(layer, set()) and target != layer:
                failures.append(f"{name}:{lineno}: {layer} must not import {module}")
        elif top in ORM_PACKAGES and layer in ORM_FORBIDDEN_LAYERS:
            failures.append(f"{name}:{lineno}: ORM/framework package {module} forbidden in {layer}")
        elif top not in sys.stdlib_module_names and layer in ("core", "ports"):
            failures.append(f"{name}:{lineno}: {layer} imports non-stdlib {module}")
    if layer != "composition":
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr in ("environ", "getenv")) or (
                isinstance(node, ast.Name) and node.id in ("environ", "getenv")
            ):
                failures.append(f"{name}:{node.lineno}: only composition reads the environment")
    for lineno, line in enumerate(source.splitlines(), 1):
        if "/Users/" in line or "/private/" in line or "/home/" in line:
            failures.append(f"{name}:{lineno}: absolute path literal")
    return failures


def main() -> int:
    failures = [failure for path in sorted(SRC.rglob("*.py")) for failure in check(path)]
    for failure in failures:
        print(f"ARCH VIOLATION: {failure}", file=sys.stderr)
    if failures:
        return 1
    print("arch check: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
