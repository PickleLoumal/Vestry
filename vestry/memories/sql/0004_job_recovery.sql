ALTER TABLE jobs ADD COLUMN request_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN token_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN cost_usd_ticks INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN checkpoint TEXT;
CREATE TABLE job_usage_receipts (
    kind TEXT NOT NULL,
    job_key TEXT NOT NULL,
    response_id TEXT NOT NULL,
    PRIMARY KEY (kind, job_key, response_id)
);
