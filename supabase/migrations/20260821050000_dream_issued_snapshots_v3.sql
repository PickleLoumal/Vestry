-- Dream tool contract v3: persist generation-time evidence; gate writes by Profile only.

BEGIN;

CREATE TABLE IF NOT EXISTS public.rag_dream_consolidation_snapshots (
    user_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    base_revision_id UUID,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '30 days'),
    PRIMARY KEY (user_id, snapshot_id),
    CHECK (snapshot_id ~ '^[a-f0-9]{64}$'),
    CHECK (jsonb_typeof(payload) = 'object'),
    CONSTRAINT dream_consolidation_snapshots_base_revision_fkey
        FOREIGN KEY (user_id, base_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id)
);

ALTER TABLE public.rag_dream_consolidation_snapshots
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ
        NOT NULL DEFAULT (NOW() + INTERVAL '30 days');

CREATE INDEX IF NOT EXISTS idx_dream_snapshots_owner_expires
    ON public.rag_dream_consolidation_snapshots (user_id, expires_at);

CREATE OR REPLACE FUNCTION public.prevent_dream_snapshot_update()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Dream consolidation snapshots are immutable';
END
$$;

DROP TRIGGER IF EXISTS trg_dream_snapshot_immutable
    ON public.rag_dream_consolidation_snapshots;
CREATE TRIGGER trg_dream_snapshot_immutable
BEFORE UPDATE ON public.rag_dream_consolidation_snapshots
FOR EACH ROW EXECUTE FUNCTION public.prevent_dream_snapshot_update();

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'dream_profile_evaluations_snapshot_fkey'
          AND conrelid = 'public.rag_dream_profile_evaluations'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_evaluations
            ADD CONSTRAINT dream_profile_evaluations_snapshot_fkey
            FOREIGN KEY (user_id, snapshot_id)
            REFERENCES public.rag_dream_consolidation_snapshots (user_id, snapshot_id)
            NOT VALID;
    END IF;
END
$$;

ALTER TABLE public.rag_dream_consolidation_snapshots ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rag_dream_consolidation_snapshots_owner_all
    ON public.rag_dream_consolidation_snapshots;
DROP POLICY IF EXISTS rag_dream_consolidation_snapshots_owner_select
    ON public.rag_dream_consolidation_snapshots;
DROP POLICY IF EXISTS rag_dream_consolidation_snapshots_owner_insert
    ON public.rag_dream_consolidation_snapshots;
DROP POLICY IF EXISTS rag_dream_consolidation_snapshots_owner_delete
    ON public.rag_dream_consolidation_snapshots;

CREATE POLICY rag_dream_consolidation_snapshots_owner_select
ON public.rag_dream_consolidation_snapshots
FOR SELECT
USING (user_id = current_memory_user_id());

CREATE POLICY rag_dream_consolidation_snapshots_owner_insert
ON public.rag_dream_consolidation_snapshots
FOR INSERT
WITH CHECK (user_id = current_memory_user_id());

CREATE POLICY rag_dream_consolidation_snapshots_owner_delete
ON public.rag_dream_consolidation_snapshots
FOR DELETE
USING (user_id = current_memory_user_id());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vestry_memory') THEN
        REVOKE UPDATE ON public.rag_dream_consolidation_snapshots
            FROM vestry_memory;
        GRANT SELECT, INSERT, DELETE ON public.rag_dream_consolidation_snapshots
            TO vestry_memory;
    END IF;
END
$$;

COMMIT;
