BEGIN;

CREATE TABLE IF NOT EXISTS public.rag_tool_result_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    interaction_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    call_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    ledger_id TEXT,
    arguments_hash TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    canonicalization_version TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    payload JSONB NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT rag_tool_result_snapshots_payload_shape CHECK (
        payload @> '{"schema_version": 1}'::jsonb
        AND payload->>'snapshot_id' = snapshot_id
        AND payload->>'interaction_id' = interaction_id
        AND payload->>'user_id' = user_id
        AND payload->>'session_id' = session_id
        AND payload->>'run_id' = run_id
        AND payload->>'call_id' = call_id
        AND payload->>'tool_name' = tool_name
        AND payload->>'arguments_hash' = arguments_hash
        AND payload->>'payload_hash' = payload_hash
        AND payload->>'canonicalization_version' = canonicalization_version
        AND payload->>'extractor_version' = extractor_version
    ),
    CONSTRAINT rag_tool_result_snapshots_run_binding CHECK (
        interaction_id = run_id
    ),
    CONSTRAINT rag_tool_result_snapshots_call_unique UNIQUE (
        user_id, run_id, call_id
    )
);

CREATE INDEX IF NOT EXISTS idx_tool_result_snapshots_interaction
    ON public.rag_tool_result_snapshots (
        user_id, session_id, interaction_id, call_id
    );

CREATE TABLE IF NOT EXISTS public.rag_posthoc_verifications (
    verification_id TEXT PRIMARY KEY,
    interaction_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    graph_id TEXT NOT NULL,
    graph_hash TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    input_digest TEXT NOT NULL,
    payload JSONB NOT NULL,
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rag_posthoc_verifications_payload_shape CHECK (
        payload @> '{"schema_version": 2}'::jsonb
        AND payload->>'verification_id' = verification_id
        AND payload->>'interaction_id' = interaction_id
        AND payload->>'session_id' = session_id
        AND payload->>'graph_id' = graph_id
        AND payload->>'graph_hash' = graph_hash
        AND payload->>'algorithm_version' = algorithm_version
        AND payload->>'input_digest' = input_digest
    )
);

DELETE FROM public.rag_posthoc_verifications
WHERE payload->>'schema_version' IS DISTINCT FROM '2';

ALTER TABLE public.rag_posthoc_verifications
    DROP CONSTRAINT IF EXISTS rag_posthoc_verifications_payload_shape,
    ADD CONSTRAINT rag_posthoc_verifications_payload_shape CHECK (
        payload @> '{"schema_version": 2}'::jsonb
        AND payload->>'verification_id' = verification_id
        AND payload->>'interaction_id' = interaction_id
        AND payload->>'session_id' = session_id
        AND payload->>'graph_id' = graph_id
        AND payload->>'graph_hash' = graph_hash
        AND payload->>'algorithm_version' = algorithm_version
        AND payload->>'input_digest' = input_digest
    );

CREATE UNIQUE INDEX IF NOT EXISTS idx_posthoc_verifications_snapshot
    ON public.rag_posthoc_verifications (
        interaction_id,
        graph_hash,
        algorithm_version,
        input_digest
    );

CREATE INDEX IF NOT EXISTS idx_posthoc_verifications_latest
    ON public.rag_posthoc_verifications (interaction_id, verified_at DESC);

ALTER TABLE public.rag_tool_result_snapshots ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_tool_result_snapshots_service_role
    ON public.rag_tool_result_snapshots;
CREATE POLICY rag_tool_result_snapshots_service_role
    ON public.rag_tool_result_snapshots
    FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

ALTER TABLE public.rag_posthoc_verifications ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rag_posthoc_verifications_service_role
    ON public.rag_posthoc_verifications;
CREATE POLICY rag_posthoc_verifications_service_role
    ON public.rag_posthoc_verifications
    FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

COMMIT;
