-- Durable, owner-scoped organization state for the chat session list.
-- Archive is a reversible soft state; pinning only applies to active sessions.

ALTER TABLE public.rag_session_meta
    ADD COLUMN IF NOT EXISTS is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_session_meta_owner_archive
    ON public.rag_session_meta (user_id, archived_at);

CREATE INDEX IF NOT EXISTS idx_session_meta_owner_pinned
    ON public.rag_session_meta (user_id, updated_at DESC)
    WHERE is_pinned = TRUE AND archived_at IS NULL;
