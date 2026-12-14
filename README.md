# Data Template

Gated Postgres data starter: digest-pinned compose, tracked migrations, seed,
read-only role, JSONL loader, temp-only papermill, 100% pytest.

## Quickstart

```sh
uv sync --locked
bash init-db.sh                       # compose up, migrate, roles, seed
uv run dataload --dsn "$DATABASE_URL" --file sample/rows.jsonl
docker compose exec -T db psql -U template_admin -d template_db -c 'SELECT 1'
bash scripts/run_papermill.sh         # executes to a temp dir only
```

`DATABASE_URL` default: `postgresql://template_admin:template_admin@localhost:55432/template_db`.
The compose credentials are fabricated local-only placeholders; replace them before any shared use.
Reader DSN: `postgresql://template_reader:template_reader@localhost:55432/template_db` (SELECT only).

## Gates

```sh
docker compose up -d --wait
uv run coverage run -m pytest && uv run coverage report   # 100% line + branch
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests
uv run mutmut run                                         # 100% unit mutation
bash scripts/run_papermill.sh
bash scripts/check_secrets.sh
```

`tests/live/` needs the compose database; `tests/unit/` and `tests/component/` need no I/O.

Tier commands:

```sh
uv run pytest tests/unit tests/component   # unit + component
uv run pytest tests/live                   # live (compose database)
```

## Layout

- `schemas/` + `migrations/` — `data-core` DDL rules, applied once via `schema_migrations`
- `seed/seed.sql` — synthetic placeholder rows, idempotent
- `src/data_template/core.py` — pure row validation (`UC-DATA-N1` negatives)
- `src/data_template/port.py` + `loader.py` — outbound contract + load use case
- `src/data_template/postgres.py` — `data-loader` adapter (psycopg, single transaction)
- `src/data_template/cli.py` — `dataload` composition root
- `init-db.sh` — `data-composition` wiring (compose, migrations, roles, seed)
