#!/usr/bin/env bash
# data-composition: bring up Postgres, apply migrations, roles, then seed.
# Idempotent: run it twice and every migration is applied once. Prints no credentials.
# Set COMPOSE_PROJECT_NAME to isolate the compose project.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

psql_exec() {
  docker compose exec -T db psql -v ON_ERROR_STOP=1 -U template_admin -d template_db "$@"
}

docker compose up -d --wait

# Migration ledger; each migration applies at most once.
psql_exec -c "CREATE TABLE IF NOT EXISTS schema_migrations (filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());"

for migration in migrations/*.sql; do
  name="$(basename "$migration")"
  applied="$(psql_exec -tAc "SELECT 1 FROM schema_migrations WHERE filename = '$name'")"
  if [ "$applied" = "1" ]; then
    printf 'migration %s already applied\n' "$name"
    continue
  fi
  psql_exec -f - <"$migration"
  psql_exec -c "INSERT INTO schema_migrations (filename) VALUES ('$name');"
  printf 'migration %s applied\n' "$name"
done

# Read-only role for the app and tests: SELECT only, no writes.
psql_exec -c "DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'template_reader') THEN
    CREATE ROLE template_reader LOGIN PASSWORD 'template_reader';
  END IF;
END \$\$;"
psql_exec -c "GRANT CONNECT ON DATABASE template_db TO template_reader;"
psql_exec -c "GRANT USAGE ON SCHEMA public TO template_reader;"
psql_exec -c "GRANT SELECT ON ALL TABLES IN SCHEMA public TO template_reader;"
psql_exec -c "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO template_reader;"

psql_exec -f - <seed/seed.sql
printf 'database ready\n'
