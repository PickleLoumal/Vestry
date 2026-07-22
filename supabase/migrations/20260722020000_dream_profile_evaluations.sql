-- Evidence-grounded Dream evaluations and revision provenance.

BEGIN;

ALTER TABLE public.rag_dream_profile_revisions
    ADD COLUMN IF NOT EXISTS evaluation_id UUID;

CREATE TABLE IF NOT EXISTS public.rag_dream_profile_evaluations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    base_revision_id UUID,
    base_revision_no BIGINT NOT NULL CHECK (base_revision_no >= 0),
    decision TEXT NOT NULL CHECK (decision IN ('update', 'no_change', 'blocked')),
    status TEXT NOT NULL CHECK (status IN ('planned', 'recorded', 'committed')),
    candidate_title TEXT,
    candidate_content_markdown TEXT,
    evaluated_claims JSONB NOT NULL DEFAULT '[]'::jsonb,
    conflicts JSONB NOT NULL DEFAULT '[]'::jsonb,
    stale_claims JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
    context_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    snapshot_id TEXT,
    change_set_hash TEXT,
    operations JSONB NOT NULL DEFAULT '[]'::jsonb,
    automation_id TEXT,
    automation_run_id TEXT,
    automation_attempt_id TEXT,
    committed_revision_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    committed_at TIMESTAMPTZ,
    CHECK (jsonb_typeof(evaluated_claims) = 'array'),
    CHECK (jsonb_typeof(conflicts) = 'array'),
    CHECK (jsonb_typeof(stale_claims) = 'array'),
    CHECK (jsonb_typeof(evidence_refs) = 'array'),
    CHECK (jsonb_typeof(context_snapshot) = 'object'),
    CONSTRAINT dream_profile_evaluations_operations_array
        CHECK (jsonb_typeof(operations) = 'array'),
    CHECK (
        (decision = 'update' AND candidate_title IS NOT NULL
            AND candidate_content_markdown IS NOT NULL)
        OR decision IN ('no_change', 'blocked')
    ),
    CONSTRAINT dream_profile_evaluations_base_revision_fkey
        FOREIGN KEY (user_id, base_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_evaluations_owner_id
    ON public.rag_dream_profile_evaluations (user_id, id);

CREATE INDEX IF NOT EXISTS idx_dream_profile_evaluations_owner_created
    ON public.rag_dream_profile_evaluations (user_id, created_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_evaluations_change_set
    ON public.rag_dream_profile_evaluations (user_id, change_set_hash)
    WHERE change_set_hash IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'dream_profile_revisions_evaluation_fkey'
          AND conrelid = 'public.rag_dream_profile_revisions'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_revisions
        ADD CONSTRAINT dream_profile_revisions_evaluation_fkey
        FOREIGN KEY (user_id, evaluation_id)
        REFERENCES public.rag_dream_profile_evaluations (user_id, id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'dream_profile_evaluations_committed_revision_fkey'
          AND conrelid = 'public.rag_dream_profile_evaluations'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_evaluations
        ADD CONSTRAINT dream_profile_evaluations_committed_revision_fkey
        FOREIGN KEY (user_id, committed_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id);
    END IF;
END
$$;

ALTER TABLE public.rag_dream_profile_evaluations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rag_dream_profile_evaluations_owner_all
    ON public.rag_dream_profile_evaluations;

CREATE POLICY rag_dream_profile_evaluations_owner_all
ON public.rag_dream_profile_evaluations
FOR ALL
USING (user_id = current_memory_user_id())
WITH CHECK (user_id = current_memory_user_id());

COMMIT;
