-- seed: synthetic placeholder rows only
INSERT INTO ingest_run (source_ref)
SELECT 'seed:example'
WHERE NOT EXISTS (SELECT 1 FROM ingest_run WHERE source_ref = 'seed:example');

INSERT INTO sample_item (ingest_run_id, name)
SELECT i.id, 'example-item'
FROM ingest_run AS i
WHERE i.source_ref = 'seed:example'
  AND NOT EXISTS (SELECT 1 FROM sample_item WHERE name = 'example-item');
