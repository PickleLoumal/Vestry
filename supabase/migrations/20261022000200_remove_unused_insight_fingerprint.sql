-- This hash was neither compared nor exposed. Keep persisted insight results
-- on the same title/text contract as the executor.
UPDATE memory.automation_runs
SET result = result - 'source_fingerprint'
WHERE result->>'schema_version' = '3' AND result ? 'source_fingerprint';
