-- RAG Vector Store Schema for PostgreSQL + pgvector
-- Run this script to set up the RAG database

-- 1. Create the database (run as postgres superuser)
-- CREATE DATABASE vestry_rag;
-- \c vestry_rag

-- 2. Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- 3. Create the documents table
CREATE TABLE IF NOT EXISTS rag_documents (
    id TEXT PRIMARY KEY,
    collection TEXT NOT NULL,
    document TEXT NOT NULL,
    metadata JSONB DEFAULT '{}',
    embedding vector(1024),  -- Voyage AI voyage-3 dimension
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- 4. Create indexes
-- Collection index for filtering
CREATE INDEX IF NOT EXISTS idx_rag_documents_collection
ON rag_documents (collection);

-- Vector similarity index (IVFFlat)
-- Note: Best performance after ~1000+ vectors
-- For smaller datasets, HNSW might be better
CREATE INDEX IF NOT EXISTS idx_rag_documents_embedding
ON rag_documents
USING ivfflat (embedding vector_cosine_ops)
WITH (lists = 100);

-- 5. Create updated_at trigger
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

DROP TRIGGER IF EXISTS update_rag_documents_updated_at ON rag_documents;
CREATE TRIGGER update_rag_documents_updated_at
    BEFORE UPDATE ON rag_documents
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- 6. Grant permissions (adjust user as needed)
-- GRANT ALL PRIVILEGES ON TABLE rag_documents TO vestry;
-- GRANT USAGE ON SCHEMA public TO vestry;

-- Verify setup
SELECT 'pgvector extension installed' AS status
WHERE EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector');

SELECT 'rag_documents table created' AS status
WHERE EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rag_documents');
