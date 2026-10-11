CREATE TABLE organization_history (
    id TEXT PRIMARY KEY,
    started_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX organization_history_started_at ON organization_history(started_at DESC);
