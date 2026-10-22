-- User Automations and internal product insights share one durable runtime.
ALTER TABLE memory.automations
    ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'user'
        CHECK (kind IN ('user', 'system'));
