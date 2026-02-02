-- Dedicated table for CFO/Financial Knowledge
-- Separate from rag_documents (tools) for cleaner organization

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_knowledge (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL,           -- 'cfo', 'tax', 'investing', etc.
    source TEXT NOT NULL,             -- 'charlie', 'user', 'curated'
    title TEXT NOT NULL,              -- Section title for display
    content TEXT NOT NULL,            -- Full text content
    tags TEXT[] DEFAULT '{}',         -- Searchable tags
    metadata JSONB DEFAULT '{}',      -- Additional structured data
    embedding vector(1024),           -- Voyage AI embedding
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_knowledge_category ON rag_knowledge (category);
CREATE INDEX IF NOT EXISTS idx_knowledge_source ON rag_knowledge (source);
CREATE INDEX IF NOT EXISTS idx_knowledge_tags ON rag_knowledge USING GIN (tags);
CREATE INDEX IF NOT EXISTS idx_knowledge_embedding
    ON rag_knowledge USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);

-- Verify setup
SELECT 'rag_knowledge table created' AS status
WHERE EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rag_knowledge');
