#!/usr/bin/env bash
# Secret-scan + path/PII gate: zero findings required.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
fail=0
if grep -rEn '(ghp_|gho_|github_pat_|sk-|AKIA|xox[bap]-|-----BEGIN [A-Z ]*PRIVATE KEY-----)' \
	--include='*.py' --include='*.sql' --include='*.sh' --include='*.md' --include='*.example' \
	--include='*.yml' --include='*.ipynb' --include='*.toml' \
	--exclude=check_secrets.sh --exclude-dir=.git --exclude-dir=.venv \
	src tests schemas migrations seed notebooks scripts compose.yaml pyproject.toml README.md .env.example .github 2>/dev/null; then
	echo "SECRET FINDINGS PRESENT" >&2
	fail=1
fi
if grep -rEn '/Users/|/private/|/home/' \
	--include='*.py' --include='*.sql' --include='*.sh' --include='*.md' --include='*.example' \
	--include='*.yml' --include='*.ipynb' --include='*.toml' \
	--exclude=check_secrets.sh --exclude=check_arch.py --exclude-dir=.git --exclude-dir=.venv \
	src tests schemas migrations seed notebooks scripts compose.yaml pyproject.toml README.md .env.example .github 2>/dev/null |
	grep -v Binary; then
	echo "ABSOLUTE-PATH FINDINGS PRESENT" >&2
	fail=1
fi
# Anonymization: no e-mail addresses and no IPv4 addresses other than loopback/any.
if grep -rEn '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}|\b([0-9]{1,3}\.){3}[0-9]{1,3}\b' \
	--include='*.py' --include='*.sql' --include='*.sh' --include='*.md' --include='*.example' \
	--include='*.yml' --include='*.ipynb' --include='*.toml' --include='*.jsonl' \
	--exclude=check_secrets.sh --exclude-dir=.git --exclude-dir=.venv \
	src tests schemas migrations seed sample notebooks scripts compose.yaml pyproject.toml README.md .env.example .github 2>/dev/null |
	grep -vE '\b(127\.0\.0\.1|0\.0\.0\.0)\b'; then
	echo "ANONYMIZATION FINDINGS PRESENT" >&2
	fail=1
fi
if [ "$fail" -eq 0 ]; then
	echo "secrets check: ok"
fi
exit "$fail"
