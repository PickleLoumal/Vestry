ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS meta jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE memory.automations
    DROP CONSTRAINT IF EXISTS automations_meta_object;

ALTER TABLE memory.automations
    ADD CONSTRAINT automations_meta_object
    CHECK (jsonb_typeof(meta) = 'object');
