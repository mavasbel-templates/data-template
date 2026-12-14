-- migration 0001: sample domain tables
CREATE TABLE IF NOT EXISTS ingest_run (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at timestamptz NOT NULL DEFAULT now(),
    source_ref text NOT NULL CHECK (length(btrim(source_ref)) > 0)
);

CREATE TABLE IF NOT EXISTS sample_item (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ingest_run_id bigint NOT NULL REFERENCES ingest_run (id) ON DELETE RESTRICT,
    name text NOT NULL CHECK (length(btrim(name)) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (ingest_run_id, name)
);
