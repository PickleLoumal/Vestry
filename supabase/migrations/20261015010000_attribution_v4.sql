-- Keep stored v3 answers readable while all new answers use the v4 contract.
-- v4 removes per-evidence content digests; source proofs and graph hashes remain.
ALTER TABLE memory.rag_conversations
    DROP CONSTRAINT IF EXISTS rag_conversations_attribution_pair;

ALTER TABLE memory.rag_conversations
    ADD CONSTRAINT rag_conversations_attribution_pair CHECK (
        (document IS NULL) = (attribution IS NULL)
        AND (
            document IS NULL
            OR (
                document @> '{"schema_version": 2}'::jsonb
                AND attribution->>'schema_version' IN ('3', '4')
                AND document->>'document_id' = attribution->>'document_id'
                AND document->>'revision' = attribution->>'revision'
            )
        )
    ) NOT VALID;
