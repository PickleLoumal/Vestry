-- Clean-break rename from ambiguous trigger facts to typed evidence observations.
-- The application has no dual-read path: this migration is the sole cutover.

alter table memory.automation_runs
    rename column trigger_facts_snapshot to trigger_evidence_snapshot;

alter table memory.automation_runs
    drop constraint if exists automation_runs_trigger_facts_snapshot_check;

alter table memory.automation_runs
    add constraint automation_runs_trigger_evidence_snapshot_check
    check (jsonb_typeof(trigger_evidence_snapshot) = 'array');
