CREATE SCHEMA IF NOT EXISTS memory;
CREATE TABLE IF NOT EXISTS memory.chat_suggestions (
    user_id TEXT PRIMARY KEY,
    desired_fingerprint TEXT NOT NULL DEFAULT '',
    published_fingerprint TEXT NOT NULL DEFAULT '',
    due_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_id UUID,
    lease_expires_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    items JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(items) = 'array'),
    used_prompts JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(used_prompts) = 'array'),
    research JSONB,
    generated_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((lease_id IS NULL) = (lease_expires_at IS NULL))
);
ALTER TABLE memory.chat_suggestions ENABLE ROW LEVEL SECURITY;
ALTER TABLE memory.chat_suggestions FORCE ROW LEVEL SECURITY;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'memory'
                   AND tablename = 'chat_suggestions'
                   AND policyname = 'owner_scope') THEN
        CREATE POLICY owner_scope ON memory.chat_suggestions
        USING (user_id = current_setting('app.current_user_id', true))
        WITH CHECK (user_id = current_setting('app.current_user_id', true));
    END IF;
END $$;
