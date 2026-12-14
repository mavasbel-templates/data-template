-- migration 0002: read path index
CREATE INDEX IF NOT EXISTS sample_item_ingest_run_id_idx ON sample_item (ingest_run_id);
