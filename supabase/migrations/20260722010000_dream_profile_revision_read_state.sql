-- Durable Dream profile revision ordering and owner-scoped read cursors.

BEGIN;

ALTER TABLE public.rag_dream_profile_blocks
    ADD COLUMN IF NOT EXISTS current_revision_no BIGINT;

ALTER TABLE public.rag_dream_profile_revisions
    ADD COLUMN IF NOT EXISTS revision_no BIGINT,
    ADD COLUMN IF NOT EXISTS title_before TEXT;

WITH ranked AS (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY user_id ORDER BY created_at, id
           ) AS revision_no
    FROM public.rag_dream_profile_revisions
)
UPDATE public.rag_dream_profile_revisions AS revision
SET revision_no = ranked.revision_no
FROM ranked
WHERE revision.id = ranked.id
  AND revision.revision_no IS NULL;

UPDATE public.rag_dream_profile_revisions AS revision
SET title_before = COALESCE(base.title, 'Dream financial profile')
FROM public.rag_dream_profile_revisions AS candidate
LEFT JOIN public.rag_dream_profile_revisions AS base
  ON base.user_id = candidate.user_id
 AND base.id = candidate.base_revision_id
WHERE revision.id = candidate.id
  AND revision.title_before IS NULL;

UPDATE public.rag_dream_profile_blocks AS block
SET current_revision_no = revision.revision_no
FROM public.rag_dream_profile_revisions AS revision
WHERE revision.user_id = block.user_id
  AND revision.id = block.current_revision_id
  AND block.current_revision_no IS NULL;

ALTER TABLE public.rag_dream_profile_revisions
    ALTER COLUMN revision_no SET NOT NULL,
    ALTER COLUMN title_before SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_revisions_owner_id
    ON public.rag_dream_profile_revisions (user_id, id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dream_profile_revisions_owner_no
    ON public.rag_dream_profile_revisions (user_id, revision_no);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'dream_profile_blocks_current_revision_fkey'
          AND conrelid = 'public.rag_dream_profile_blocks'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_blocks
        ADD CONSTRAINT dream_profile_blocks_current_revision_fkey
        FOREIGN KEY (user_id, current_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id);
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'dream_profile_revisions_base_revision_fkey'
          AND conrelid = 'public.rag_dream_profile_revisions'::regclass
    ) THEN
        ALTER TABLE public.rag_dream_profile_revisions
        ADD CONSTRAINT dream_profile_revisions_base_revision_fkey
        FOREIGN KEY (user_id, base_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id);
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.rag_dream_profile_read_cursors (
    user_id TEXT PRIMARY KEY,
    last_seen_revision_id UUID NOT NULL,
    last_seen_revision_no BIGINT NOT NULL CHECK (last_seen_revision_no > 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT dream_profile_read_cursors_revision_fkey
        FOREIGN KEY (user_id, last_seen_revision_id)
        REFERENCES public.rag_dream_profile_revisions (user_id, id)
        ON DELETE CASCADE
);

-- Existing profiles predate this UI state and should not all appear updated
-- immediately after rollout.
INSERT INTO public.rag_dream_profile_read_cursors (
    user_id, last_seen_revision_id, last_seen_revision_no, updated_at
)
SELECT user_id, current_revision_id, current_revision_no, NOW()
FROM public.rag_dream_profile_blocks
WHERE current_revision_id IS NOT NULL
  AND current_revision_no IS NOT NULL
ON CONFLICT (user_id) DO NOTHING;

ALTER TABLE public.rag_dream_profile_read_cursors ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rag_dream_profile_read_cursors_owner_all
    ON public.rag_dream_profile_read_cursors;

CREATE POLICY rag_dream_profile_read_cursors_owner_all
ON public.rag_dream_profile_read_cursors
FOR ALL
USING (user_id = current_memory_user_id())
WITH CHECK (user_id = current_memory_user_id());

COMMIT;
