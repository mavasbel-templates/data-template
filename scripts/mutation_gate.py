"""Mutation gate: copy the project to a temp dir, run mutmut, require 100 %.

Usage: uv run python scripts/mutation_gate.py

The unit and component suites kill the mutants together over the package minus
composition.py. score = (killed + timeout) / (killed + timeout + survived + no
tests); every other status (suspicious, segfault, not checked, ...) also fails
the gate; there is no retry.
"""

from __future__ import annotations

import collections
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# composition.py is covered by the end-to-end suite only and has no mutation gate. The unit and
# component suites mutate everything else, including postgres_sql.py through the fake driver,
# the persistence layer (SQLModel entities, adapter, Alembic runner and migration versions)
# against SQLite in unit tests, and adapters/cli.py through fakes; the live tier runs the
# persistence adapter and migrations against real SQLite and compose Postgres.
DO_NOT_MUTATE = '["src/data_template/composition.py"]'
SELECTION = '["tests/unit", "tests/component"]'
GOOD = {"killed", "timeout"}


def mutmut_table() -> str:
    return (
        "[tool.mutmut]\n"
        'source_paths = ["src/data_template"]\n'
        f"do_not_mutate = {DO_NOT_MUTATE}\n"
        f"pytest_add_cli_args_test_selection = {SELECTION}\n"
    )


def results(command: list[str], work: Path) -> str:
    return subprocess.run(  # noqa: S603
        [*command, "results", "--all", "true"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def main(argv: list[str]) -> int:
    if argv:
        print("usage: mutation_gate.py", file=sys.stderr)
        return 2
    work = Path(tempfile.gettempdir()) / "data-template-mutmut"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    shutil.copytree(ROOT / "src", work / "src")
    shutil.copytree(ROOT / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    head = pyproject[: pyproject.index("[tool.mutmut]")]
    (work / "pyproject.toml").write_text(head + mutmut_table(), encoding="utf-8")
    command = [sys.executable, "-m", "mutmut"]
    subprocess.run([*command, "run"], cwd=work, check=True)  # noqa: S603
    listing = results(command, work)
    statuses = collections.Counter(
        line.rsplit(": ", 1)[1].strip() for line in listing.splitlines() if ": " in line
    )
    bad = {status: count for status, count in statuses.items() if status not in GOOD}
    good = sum(statuses[status] for status in GOOD)
    total = sum(statuses.values())
    for line in listing.splitlines():
        if ": " in line and line.rsplit(": ", 1)[1].strip() not in GOOD:
            print(line.strip())
    print(f"mutation: {dict(statuses)} score {good}/{total}")
    if total and not bad:
        shutil.rmtree(work)
        return 0
    print(f"survivors kept for inspection: cd {work} && mutmut show <name>", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
