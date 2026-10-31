-- Producer captures are immutable entities shared by call proofs.
SET search_path = public;
-- source-captures:core:start
CREATE TABLE IF NOT EXISTS rag_tool_result_sources (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    capture_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, capture_id)
);
-- source-captures:core:end
-- Shared capture storage has the same service boundary as call proof storage.
ALTER TABLE public.rag_tool_result_sources ENABLE ROW LEVEL SECURITY;
CREATE POLICY rag_tool_result_sources_service_role
    ON public.rag_tool_result_sources FOR ALL TO service_role
    USING (true) WITH CHECK (true);
