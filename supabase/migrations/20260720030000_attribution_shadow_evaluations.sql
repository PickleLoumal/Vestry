BEGIN;

CREATE TABLE IF NOT EXISTS public.rag_attribution_evaluations (
    result_id TEXT PRIMARY KEY,
    graph_id TEXT NOT NULL,
    graph_hash TEXT NOT NULL,
    run_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    document_revision INTEGER NOT NULL CHECK (document_revision >= 1),
    evaluator_version TEXT NOT NULL,
    checker_version TEXT,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rag_attribution_evaluations_payload_shape CHECK (
        payload @> '{"schema_version": 1}'::jsonb
        AND payload->>'result_id' = result_id
        AND payload->>'graph_id' = graph_id
        AND payload->>'graph_hash' = graph_hash
        AND payload->>'run_id' = run_id
        AND payload->>'session_id' = session_id
        AND payload->>'document_id' = document_id
    )
);

CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_run
    ON public.rag_attribution_evaluations (run_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_graph
    ON public.rag_attribution_evaluations (graph_hash, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_attribution_evaluations_session
    ON public.rag_attribution_evaluations (session_id, created_at DESC);

ALTER TABLE public.rag_attribution_evaluations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rag_attribution_evaluations_service_role
    ON public.rag_attribution_evaluations;
CREATE POLICY rag_attribution_evaluations_service_role
    ON public.rag_attribution_evaluations
    FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

COMMIT;
