ALTER TABLE memory.automation_runs
ADD COLUMN IF NOT EXISTS result JSONB;

ALTER TABLE memory.automation_runs
DROP CONSTRAINT IF EXISTS automation_runs_result_object;

ALTER TABLE memory.automation_runs
ADD CONSTRAINT automation_runs_result_object
CHECK (result IS NULL OR jsonb_typeof(result) = 'object');

UPDATE memory.automation_runs
SET result = (result - 'title' - 'summary' - 'verified') || jsonb_build_object(
    'schema_version', 2,
    'title', NULL,
    'summary', NULL,
    'publication_availability', 'unavailable',
    'publication_verification_status', 'unavailable',
    'source', 'verified_answer_output'
)
WHERE result IS NOT NULL
  AND result ? 'verified';
