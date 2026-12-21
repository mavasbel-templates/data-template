# Data Template

Gated data starter: digest-pinned Postgres compose, tracked migration scripts, seed,
read-only role, a JSONL loader, temp-only papermill, and a hexagonal Python package with
five outbound ports (SQL, key-value store, secrets, object store, persistence). Persistence
uses SQLModel entities with an Alembic migration history while `SqlPort` keeps raw SQL for
SQL-specific use cases.

## Overview

What this template gives you:

- A four-layer package: framework-free `core` and `ports`, inbound/outbound `adapters`,
  and a `persistence` layer that owns SQLModel entities and Alembic migrations.
- `PersistencePort` for ingest runs and sample items, implemented by `SqlModelPersistence`
  over SQLite or Postgres, with credentials read only through `SecretsPort`.
- Existing `SqlPort`, `StorePort`, `ObjectStorePort` and `SecretsPort` adapters, preserved
  for raw SQL, key-value, object and secret use cases.
- A CLI (`dataload`) for loading JSONL rows, creating runs, listing items, running
  migrations and checking schema drift, plus the existing store/object/secret/sql commands.
- Local Postgres compose (`init-db.sh`), PowerShell-free bash scripts, papermill notebook
  execution in a temp directory, and CI gates on `ubuntu-26.04`.

Stack: Python 3.15, standard library plus `psycopg`, SQLModel, SQLAlchemy, Alembic and
Pydantic (through SQLModel). `pyproject.toml` pins direct dependencies; `uv.lock` locks
the full graph. Current persistence versions: `sqlmodel==0.0.51`, `sqlalchemy==2.1.10`,
`alembic==1.20.1`.

Boundaries:

- `core/` has no I/O, no framework and no ORM imports.
- `ports/` defines protocols and abstraction records only, importing core only.
- `adapters/` implements outbound ports and the CLI inbound adapter; no adapter imports
  another adapter or the persistence layer.
- `persistence/` contains SQLModel entities, the repository/adapter, the Alembic runner and
  migration history; it never imports adapters or composition.
- `composition.py` is the only module that reads environment variables.

Non-goal: internationalisation. The template has no user-facing runtime strings beyond
CLI diagnostics, so it ships no locale bundles or LocalePort.

## Architecture

![Class: data-template persistence architecture](docs/diagrams/architecture.drawio.svg)

The architecture diagram shows the real modules and types:

- `Composition` (`composition.py`) builds `Deps`, creates the SQLAlchemy engine from
  `SQL_BACKEND` and secrets, wires the persistence adapter and the SQL/secrets adapters.
- `PersistencePort` is the ORM-neutral contract with `IngestRunRecord` and
  `SampleItemRecord`; `SqlModelPersistence` implements it and maps rows to/from
  `IngestRunModel` (`ingest_run`) and `SampleItemModel` (`sample_item`).
- `alembic_runner` runs Alembic against the supplied engine and checks schema drift with
  `compare_metadata`; `migrations/` holds `env.py` and versioned revisions
  `v0001_initial_schema` and `v0002_sample_item_index`.
- `SqlPort`, `StorePort`, `ObjectStorePort` and `SecretsPort` remain separate ports; raw SQL
  adapters stay available for SQL-specific commands.

`schemas/` and `migrations/` hold the original DDL used by `init-db.sh`; the Alembic
history in `src/data_template/persistence/migrations/` mirrors that schema and adopts
existing tables with idempotent version operations. `scripts/check_arch.py` enforces the
layer rules and forbids `sqlmodel`, `sqlalchemy` and `alembic` in core, ports and adapters.

## Request and data flow

![Sequence: data-loader load with SQLModel persistence](docs/diagrams/sequence-load.drawio.svg)

The primary flow is `dataload load --file rows.jsonl` (or `--object BUCKET KEY`):

1. `composition.main` reads the environment, constructs `Deps`, and resolves the
   `PersistencePort` adapter. Postgres passwords are fetched from `SecretsPort` by the
   name in `PG_PASSWORD_SECRET`; `DATABASE_URL` stays password-free.
2. `CLI` reads the JSONL bytes, validates every row in `core.rows.parse_items`, and sends
   `SampleItemRecord` values to `PersistencePort.save_items`.
3. `SqlModelPersistence` inserts all rows in one `Session` transaction and returns the
   count; CLI prints `loaded N rows` and exits `0`.
4. Error path the diagram's `alt/else` shows: invalid/blank rows raise `BadInput`, SQL
   constraint errors map through `map_error` to `BadInput`, unreachable databases map to
   `Missing`; no partial load is committed, and CLI prints one diagnostic and exits `2`
   or `3`.

Other persistence commands follow the same pattern: `runs create SOURCE_REF` calls
`create_run`; `items list [--ingest-run ID]` calls `list_items`; `migrate --to REV` calls
`alembic_runner.migrate`; `migrate --check` calls `check_schema` and fails with exit `2`
on drift. `sql`, `store`, `secret` and `object` commands continue to use their original
ports.

## Quickstart

Prerequisites: `uv`, Python 3.15 (uv reads `.python-version`/requires-python), Docker
Compose for the Postgres live path, and `bash`.

```sh
uv sync --locked
bash init-db.sh                      # compose up, raw-SQL schema, roles, seed
printf 'PG_PASSWORD=template_admin\n' > .env   # local placeholder; .env is gitignored
export SECRETS_BACKEND=envfile SECRETS_FILE=.env PG_PASSWORD_SECRET=PG_PASSWORD
export SQL_BACKEND=postgres DATABASE_URL=postgresql://template_admin@localhost:55432/template_db
uv run dataload migrate --check      # schema ok (Alembic adopts the existing schema)
uv run dataload migrate --to head    # records Alembic revision head on the same schema
uv run dataload runs create sample-source
uv run dataload load --file sample/rows.jsonl
uv run dataload items list
uv run dataload sql query 'SELECT 1 AS one'
uv run dataload secret check PG_PASSWORD     # prints the masked value only
bash scripts/run_papermill.sh                # executes to a temp dir only
```

The compose credentials are fabricated local-only placeholders; replace them before any
shared use. `DATABASE_URL` never carries a password: the Postgres password always comes
through the `SecretsPort` (`PG_PASSWORD_SECRET` names it). The reader role
`template_reader` (password `template_reader`) can only SELECT.

Without Docker, use SQLite and file backends:

```sh
mkdir -p var/store var/objects
export SQL_BACKEND=sqlite SQLITE_PATH=var/data.sqlite3
export STORE_BACKEND=file STORE_ROOT=var/store OBJECT_BACKEND=file OBJECT_ROOT=var/objects
uv run dataload migrate --to head
uv run dataload runs create local-source
uv run dataload load --file sample/rows.jsonl
uv run dataload items list --ingest-run 1
uv run dataload object put rows-bucket rows.jsonl sample/rows.jsonl
uv run dataload load --object rows-bucket rows.jsonl
uv run dataload store put notes/a 'hello' && uv run dataload store list notes/
uv run dataload migrate --to base --downgrade   # rollback all Alembic versions
uv run dataload migrate --to head               # re-apply fresh
```

Migrations and database behaviour:

- `alembic.ini` lives in `src/data_template/persistence/`; `migrations/env.py` targets
  `SQLModel.metadata` and runs online on the engine supplied by `alembic_runner`.
- `v0001_initial_schema` creates `ingest_run` and `sample_item` with identity primary
  keys, check constraints, the `ON DELETE RESTRICT` foreign key, unique
  `(ingest_run_id, name)`, and timestamp defaults. `v0002_sample_item_index` creates
  `sample_item_ingest_run_id_idx`.
- Version operations use `IF NOT EXISTS` where supported, so the first Alembic upgrade
  adopts an existing raw-SQL Postgres schema created by `init-db.sh`. `check_schema`
  ignores the legacy `schema_migrations` ledger table and compares types and server
  defaults. SQLite identity-only default differences are ignored because SQLite has no
  `IDENTITY` clause.
- `migrate --to base --downgrade` drops the index and tables; `migrate --to head`
  recreates them.

## Commands and exit codes

| Command | Port / subsystem |
|---|---|
| `load --file F` / `load --object BUCKET KEY` | PersistencePort (+ ObjectStorePort) |
| `runs create SOURCE_REF` | PersistencePort |
| `items list [--ingest-run ID]` | PersistencePort |
| `migrate [--to REV] [--downgrade] [--check]` | alembic_runner + SQLAlchemy engine |
| `sql execute SQL [PARAM ...]` / `sql query SQL [PARAM ...]` (`?` placeholders) | SqlPort |
| `store put KEY VALUE` / `get KEY` / `delete KEY` / `list [PREFIX]` | StorePort |
| `secret check NAME` (vault-shape names are `path#key`) | SecretsPort |
| `object put BUCKET KEY FILE [--content-type T]` / `object get BUCKET KEY OUT` | ObjectStorePort |

Exit codes: `0` success; `2` bad input (invalid row, key, bucket, secret name, malformed
secrets file, SQL error, schema drift, migration error, usage error); `3` missing resource
(file, key, object, secret, setting, store root, unreachable database); `4` compliance
(vault-shape path not in `SECRETS_ALLOWED_PATHS`, with one stderr line
`audit event=secret-denied path=<path>`). Messages never contain a secret value.

## Configuration

Settings are read only by `composition.py`; `.env.example` lists every name. Every setting
a command needs must be set; there are no hidden defaults.

| Variable | Values / meaning |
|---|---|
| `SQL_BACKEND` | `postgres` or `sqlite` |
| `SQLITE_PATH` | SQLite database file path when `SQL_BACKEND=sqlite` |
| `DATABASE_URL` | password-free Postgres DSN when `SQL_BACKEND=postgres` |
| `PG_PASSWORD_SECRET` | secret name passed to `SecretsPort.get` for the Postgres password |
| `SECRETS_BACKEND` | `envfile` or `vault-shape` |
| `SECRETS_FILE` | path to the env file or vault-shape JSON file |
| `SECRETS_ALLOWED_PATHS` | comma-separated vault-shape paths that may be read |
| `OBJECT_BACKEND` | `file` or `memory` |
| `OBJECT_ROOT` | directory for `FileObjectStore` |
| `STORE_BACKEND` | `file` or `memory` |
| `STORE_ROOT` | directory for `FileStore` |

Credentials belong in a gitignored `.env` (described by tracked `.env.example`); never put
a password in `DATABASE_URL`, source files, README or diagrams.

## Tests and gates

Scenario IDs `UC-DATA-01`/`-N1`, `UC-DATA-<PORT>-01`/`-N1` (PORT: SQL, STORE, SECRETS,
OBJ) and `UC-DATA-ORM-01`/`-N1` appear in every tier that covers them.

```sh
uv run pytest tests/unit         # unit: core, ports, adapters, SQLModel, Alembic on SQLite
uv run pytest tests/component    # component: one scenario per use case, fakes at the ports
uv run pytest tests/live         # live: real files, SQLite, compose Postgres (run init-db.sh first)
uv run pytest tests/e2e          # e2e: real composition root in process + console-script smoke
```

Whole gate (same order as CI):

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests scripts
uv run python scripts/check_arch.py
bash scripts/check_secrets.sh
uv run coverage run --omit='*/composition.py' -m pytest tests/unit
uv run coverage report --omit='*/composition.py'          # 100 % line + branch
uv run coverage run --omit='*/postgres_sql.py' -m pytest tests/e2e
uv run coverage report --omit='*/postgres_sql.py'         # 100 % line + branch
bash init-db.sh && bash init-db.sh                        # idempotent raw-SQL migrations
uv run pytest tests/component tests/live                  # includes compose Postgres live path
bash scripts/run_papermill.sh
uv run python scripts/mutation_gate.py                    # 100 % mutation, unit + component
```

CI runs on `ubuntu-26.04` after `uv sync --locked` and tears down compose with
`docker compose down -v` in an always step. Expected results: ruff/format/mypy/architecture/
secrets report no issues; unit and e2e coverage are 100 % line and branch; component and
live tests pass, including Alembic apply/downgrade/re-apply and SQLModel persistence on
SQLite and compose Postgres; papermill exits `0`; mutation score is 100 % over the package
minus `composition.py` with unit and component tests killing every mutant.

Boundary between the tiers: mutation tests kill mutants with the unit and component suites
together over the package minus `composition.py`. `composition.py` is the e2e tier's
subject at 100 % line and branch coverage and is excluded from mutation
(`do_not_mutate`). `postgres_sql.py` is outside the e2e coverage scope because it needs
the compose database; it is mutation-tested with the unit and component suites through the
fake driver, and the live tier runs it against real Postgres. E2e is covered by line and
branch coverage only; mutation is not run with the e2e tier. `scripts/mutation_gate.py`
runs mutmut in a temp copy outside the repository with the unit and component test
selection; any status other than killed or timeout (including `suspicious`) fails the
gate. The persistence files are part of the mutation scope: SQLModel entities, adapter,
Alembic runner and migration versions are mutated and killed against SQLite in unit tests,
while live tests run them against real SQLite and compose Postgres. `tests/conftest.py`
gives every pytest process its own temporary root so parallel mutmut workers never share
pytest's temp directories.

Diagram gate (run from the repository root after editing a diagram):

```sh
drawio -x -f svg -e --normalize -o docs/diagrams/architecture.drawio.svg docs/diagrams/architecture.drawio
drawio -x -f svg -e --normalize -o docs/diagrams/sequence-load.drawio.svg docs/diagrams/sequence-load.drawio
python3 "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/coding-diagrams/scripts/box_check.py" docs/diagrams/architecture.drawio
python3 "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills/coding-diagrams/scripts/box_check.py" docs/diagrams/sequence-load.drawio
```

Each box check prints `ok` (one page, 1–15 boxes, no nested boxes). Keep the SVG exports
fresh and committed beside their `.drawio` sources.

## Extension recipe

Add a new persistence use case end to end:

1. Add the abstraction record and protocol method in
   `src/data_template/ports/persistence_port.py` (no ORM imports).
2. Add or update the SQLModel entity in `src/data_template/persistence/models.py`, then
   map it in `src/data_template/persistence/sqlmodel_persistence.py`.
3. Add an Alembic revision under `src/data_template/persistence/migrations/versions/`
   with the next revision id and `down_revision` pointing at the previous head; keep
   `upgrade` and `downgrade` symmetric.
4. Implement the fake in the component test helpers and the real adapter call in
   `SqlModelPersistence`; extend `tests/unit`, `tests/component`, `tests/live` and
   `tests/e2e` with positive and negative cases.
5. Wire any new CLI command in `src/data_template/adapters/cli.py` and `Deps` in
   `composition.py`; update `README` and diagrams when the public surface changes.

Add another ORM or database provider: implement `PersistencePort` in a new module under
`persistence/` or `adapters/` that maps its entities to `IngestRunRecord` and
`SampleItemRecord`, keep credentials through `SecretsPort`, and wire the choice in
`composition.py`. Do not import the persistence package from `adapters/` or ORM packages
from `core/`/`ports/`; `scripts/check_arch.py` enforces this.

Add a new port/adapter: define the protocol in `ports/`, implement one adapter module per
file in `adapters/` (or `persistence/` for ORM-backed storage), add the composition
factory function and `Deps` field, then add unit, component, live and e2e tests with
scenario IDs.

Add a SQL-specific use case: keep using `SqlPort` (`sql execute`/`sql query`) without
routing it through SQLModel; reserve `PersistencePort` for mapped entities.

## Use recommendations

Use this template when you need a small, gated Python data loader with an explicit
hexagonal boundary, SQLModel persistence, and both SQLite and compose Postgres paths.
Choose another template when you need a full HTTP API, multi-tenant auth, or an ORM
migration workflow that already dictates its own project layout.

Recommended workflow order:

1. `uv sync --locked`.
2. Set configuration from `.env.example`; keep secrets in a gitignored `.env`.
3. For SQLite run `dataload migrate --to head`; for compose Postgres run `init-db.sh`
   then `dataload migrate --to head` and `dataload migrate --check`.
4. Validate input with `dataload load --file ...` before wiring orchestration; check
   `items list` and `migrate --check`.
5. Run the whole gate before committing or changing migrations.

Do:

- Keep `core/` and `ports/` free of SQLModel, SQLAlchemy, Alembic and adapter imports.
- Keep passwords out of DSNs and output; use `SecretsPort` and masked `Secret`.
- Add a revision for every schema change and test both upgrade and downgrade.
- Use one transaction per `save_items` call so a failing row leaves no partial load.
- Keep JSONL rows non-blank and unique per ingest run.

Don't:

- Don't edit an applied migration revision; add a new revision instead.
- Don't call `create_all` in production paths; run Alembic migrations and `migrate --check`.
- Don't put ORM entities in `ports/` or return SQLAlchemy types from `PersistencePort`.
- Don't commit `.env`, credentials, or local database files under `var/`.

Persistence and migration advice: treat `src/data_template/persistence/migrations` as the
authoritative Alembic history; the root `migrations/*.sql` files remain the idempotent
raw-SQL bootstrap used by `init-db.sh` and the compose live tier. Run `migrate --check`
after deploying to catch drift early.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `setting missing: <NAME>` (exit `3`) | Required environment variable is unset; compare with `.env.example` and export it before running the CLI. |
| `database unreachable` (exit `3`) | Postgres is not running, wrong port, or wrong password; run `docker compose up -d --wait` / `bash init-db.sh`, then verify `PG_PASSWORD_SECRET` resolves through `SECRETS_FILE`. |
| `schema drift detected` (exit `2`) | Database schema differs from SQLModel metadata; inspect with `dataload migrate --to head`, apply missing revisions, or restore expected constraints/indexes. |
| `migration error: ...` (exit `2`) | Invalid revision, missing migration file, or irreversible downgrade; check `dataload migrate --to head`, verify `versions/` filenames and `down_revision`. |
| `no such table` on SQLite | Schema not migrated; run `dataload migrate --to head` against the same `SQLITE_PATH`. |
| Postgres live tests fail with `permission denied` on setup | Compose database not initialized; run `bash init-db.sh` (idempotent) before `uv run pytest tests/live`. |
| JSONL load exits `2` | Blank/invalid row, duplicate `(ingest_run_id, name)`, missing parent run, or SQL constraint failure; fix input rows or create the run first with `dataload runs create`. |
| `SECRETS_BACKEND=vault-shape` exits `4` with `audit event=secret-denied` | Requested path is missing from `SECRETS_ALLOWED_PATHS`; add the exact path or use an allowed secret. |
| Architecture gate reports ORM import in core/ports/adapters | Move SQLModel/SQLAlchemy/Alembic imports into `persistence/` or `composition.py`; ports must stay protocol-only. |
| Mutation gate reports survivors | Add a unit or component test that kills each reported mutant; do not weaken `mutation_gate.py` or exclude new source files without an equivalent proof. |
| Diagram gate prints `ok` but SVG is stale | Re-export after every `.drawio` edit with `drawio -x -f svg -e --normalize -o <file>.drawio.svg <file>.drawio`. |
| `uv sync --locked` fails | `uv.lock` no longer matches `pyproject.toml`; run `uv lock` and verify the resolved versions remain Python 3.15 compatible. |

## License

Apache-2.0. See [LICENSE](LICENSE).
