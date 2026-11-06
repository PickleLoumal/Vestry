-- Install with the maintenance role before updating cloud runtime workers.
-- Existing live payloads are converted by migrate_response_histories using the
-- same maintenance connection; it preserves leases and frontier versions.
set search_path = memory, public;

-- Append-only model history. Checkpoints hold exact per-window frontiers.
create table if not exists rag_response_history_records (
    user_id text not null,
    session_id text not null,
    run_id text not null,
    window_id text not null,
    kind text not null check (kind in ('canonical', 'native', 'initial')),
    ordinal bigint not null check (ordinal >= 0),
    payload jsonb not null,
    chain_hash text not null,
    primary key (user_id, session_id, run_id, window_id, kind, ordinal)
);

alter table rag_response_history_records enable row level security;
create policy rag_response_history_records_owner_all on rag_response_history_records
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
grant select, insert, delete on rag_response_history_records to vestry_memory;
