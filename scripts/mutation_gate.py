"""Mutation gate for one test tier: copy the project to a temp dir, run mutmut, require 100 %.

Usage: uv run python scripts/mutation_gate.py unit|e2e

score = (killed + timeout) / (killed + timeout + survived + no tests); every other
status (suspicious, segfault, not checked, ...) also fails the gate; there is no retry.
"""

from __future__ import annotations

import collections
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIERS = {
    # Unit tier mutates core, ports and adapters; composition is covered by e2e only.
    "unit": ('["src/data_template/composition.py"]', '["tests/unit"]'),
    # e2e mutates the whole source except the Postgres adapter, which needs the compose
    # database and is mutation-tested by the unit tier (fake driver) and checked by live tests.
    "e2e": ('["src/data_template/adapters/postgres_sql.py"]', '["tests/e2e"]'),
}
GOOD = {"killed", "timeout"}


def mutmut_table(tier: str) -> str:
    do_not_mutate, selection = TIERS[tier]
    return (
        "[tool.mutmut]\n"
        'source_paths = ["src/data_template"]\n'
        f"do_not_mutate = {do_not_mutate}\n"
        f"pytest_add_cli_args_test_selection = {selection}\n"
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
    if len(argv) != 1 or argv[0] not in TIERS:
        print("usage: mutation_gate.py unit|e2e", file=sys.stderr)
        return 2
    tier = argv[0]
    work = Path(tempfile.gettempdir()) / f"data-template-mutmut-{tier}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    shutil.copytree(ROOT / "src", work / "src")
    shutil.copytree(ROOT / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    head = pyproject[: pyproject.index("[tool.mutmut]")]
    (work / "pyproject.toml").write_text(head + mutmut_table(tier), encoding="utf-8")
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
    print(f"mutation {tier}: {dict(statuses)} score {good}/{total}")
    if total and not bad:
        shutil.rmtree(work)
        return 0
    print(f"survivors kept for inspection: cd {work} && mutmut show <name>", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
