# Data Template

Gated data starter: digest-pinned Postgres compose, tracked idempotent migrations, seed,
read-only role, a JSONL loader, temp-only papermill, and a hexagonal Python package with
four outbound ports (SQL, key-value store, secrets, object store). Standard library plus
`psycopg` only.

## Quickstart

```sh
uv sync --locked
bash init-db.sh                      # compose up, migrations (once each), roles, seed
printf 'PG_PASSWORD=template_admin\n' > .env   # local placeholder; .env is gitignored
export SECRETS_BACKEND=envfile SECRETS_FILE=.env PG_PASSWORD_SECRET=PG_PASSWORD
export SQL_BACKEND=postgres DATABASE_URL=postgresql://template_admin@localhost:55432/template_db
uv run dataload load --file sample/rows.jsonl
uv run dataload sql query 'SELECT 1 AS one'
uv run dataload secret check PG_PASSWORD     # prints the masked value only
bash scripts/run_papermill.sh                # executes to a temp dir only
```

The compose credentials are fabricated local-only placeholders; replace them before any
shared use. `DATABASE_URL` never carries a password: the Postgres password always comes
through the SecretsPort (`PG_PASSWORD_SECRET` names it). The reader role
`template_reader` (password `template_reader`) can only SELECT.

Without Docker, use SQLite and file backends:

```sh
mkdir -p var/store var/objects
export SQL_BACKEND=sqlite SQLITE_PATH=var/data.sqlite3
export STORE_BACKEND=file STORE_ROOT=var/store OBJECT_BACKEND=file OBJECT_ROOT=var/objects
uv run dataload sql execute 'CREATE TABLE ingest_run (id INTEGER PRIMARY KEY)'
uv run dataload sql execute 'CREATE TABLE sample_item (ingest_run_id INTEGER NOT NULL REFERENCES ingest_run (id), name TEXT NOT NULL, UNIQUE (ingest_run_id, name))'
uv run dataload sql execute 'INSERT INTO ingest_run (id) VALUES (?)' 1
uv run dataload object put rows-bucket rows.jsonl sample/rows.jsonl
uv run dataload load --object rows-bucket rows.jsonl
uv run dataload store put notes/a 'hello' && uv run dataload store list notes/
```

## Commands and exit codes

| Command | Port |
|---|---|
| `load --file F` / `load --object BUCKET KEY` | SqlPort (+ ObjectStorePort) |
| `sql execute SQL [PARAM ...]` / `sql query SQL [PARAM ...]` (`?` placeholders) | SqlPort |
| `store put KEY VALUE` / `get KEY` / `delete KEY` / `list [PREFIX]` | StorePort |
| `secret check NAME` (vault-shape names are `path#key`) | SecretsPort |
| `object put BUCKET KEY FILE [--content-type T]` / `object get BUCKET KEY OUT` | ObjectStorePort |

Exit codes: `0` success; `2` bad input (invalid row, key, bucket, secret name, malformed
secrets file, SQL error, usage error); `3` missing resource (file, key, object, secret,
setting, store root, unreachable database); `4` compliance (vault-shape path not in
`SECRETS_ALLOWED_PATHS`, with one stderr line `audit event=secret-denied path=<path>`).
Messages never contain a secret value.

Settings (all read only by `composition.py`): see `.env.example`. Every setting a command
needs must be set; there are no hidden defaults.

## Architecture

| Layer | Files | Rule |
|---|---|---|
| core | `src/data_template/core/` — `errors.py`, `rows.py` (validation, single-statement insert plan), `keys.py` (key and bucket grammar, etag), `secrets.py` (masked `Secret`, env-file and vault-shape parsers) | standard library and core only; no I/O |
| ports | `src/data_template/ports/` — `sql_port.py`, `store_port.py`, `secrets_port.py`, `object_store_port.py` | `typing.Protocol` only; import core only |
| adapters | `src/data_template/adapters/` — `postgres_sql.py`, `sqlite_sql.py`, `file_store.py`, `memory_store.py`, `env_file_secrets.py`, `vault_shape_secrets.py`, `file_object_store.py`, `memory_object_store.py`, inbound `cli.py` | one port each; never import another adapter |
| composition | `src/data_template/composition.py` (`dataload` entry point) | the only module that reads the environment |

`init-db.sh` wires the database side (compose, migration ledger, roles, seed);
`schemas/` and `migrations/` hold the DDL. `scripts/check_arch.py` enforces the layer rules.

Non-goal: internationalisation. The template has no user-facing runtime strings beyond
CLI diagnostics, so it ships no locale bundles or LocalePort.

## Tests and gates

Scenario IDs `UC-DATA-01`/`-N1` and `UC-DATA-<PORT>-01`/`-N1` (PORT: SQL, STORE, SECRETS,
OBJ) appear in every tier that covers them.

```sh
uv run pytest tests/unit         # unit: core, ports, adapters (tmp_path files, fake psycopg)
uv run pytest tests/component    # component: one scenario per use case, fakes at the ports
uv run pytest tests/live         # live: real files, SQLite, compose Postgres (run init-db.sh first)
uv run pytest tests/e2e          # e2e: real composition root in process + console-script smoke
```

Whole gate:

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests scripts
uv run coverage run --omit='*/composition.py' -m pytest tests/unit
uv run coverage report --omit='*/composition.py'          # 100 % line + branch
uv run coverage run --omit='*/postgres_sql.py' -m pytest tests/e2e
uv run coverage report --omit='*/postgres_sql.py'         # 100 % line + branch
bash init-db.sh && bash init-db.sh                        # idempotent migrations
uv run pytest tests/component tests/live
bash scripts/run_papermill.sh
uv run python scripts/mutation_gate.py                    # 100 % mutation, unit + component
uv run python scripts/check_arch.py
bash scripts/check_secrets.sh                             # secrets, paths, e-mails, IPs
```

Boundary between the tiers: mutation tests kill mutants with the unit and component suites
together over the package minus `composition.py`. `composition.py` is the e2e tier's
subject at 100 % line and branch coverage and is excluded from mutation
(`do_not_mutate`). `postgres_sql.py` is outside the e2e coverage scope because it needs the
compose database; it is mutation-tested with the unit and component suites through the
fake driver, and the live tier runs it against real Postgres. E2e is covered by line and
branch coverage only; mutation is not run with the e2e tier. `scripts/mutation_gate.py`
runs mutmut in a temp copy outside the repository with the unit and component test
selection; any status other than killed or timeout (including `suspicious`) fails the
gate. `tests/conftest.py` gives every pytest process its own temporary root so parallel
mutmut workers never share pytest's temp directories.
