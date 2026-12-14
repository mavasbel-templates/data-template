#!/usr/bin/env bash
# Execute the sample notebook temp-only; prove no output lands in the repo.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${TMPDIR:-/tmp}/data-template-papermill"
mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/sample.executed.ipynb"
uv run --project "$ROOT" papermill "$ROOT/notebooks/sample.ipynb" "$OUT" --no-progress-bar
test -s "$OUT"
if [ -e "$ROOT/notebooks/sample.executed.ipynb" ]; then
  echo "papermill wrote inside the repository" >&2
  exit 1
fi
echo "papermill temp-only: ok ($OUT)"
