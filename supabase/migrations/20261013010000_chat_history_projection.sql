SET search_path = memory, public;

-- Derived index only: canonical records remain immutable and authoritative.
create table if not exists chat_turn_history (
    user_id text not null,
    thread_id text not null,
    turn_id text not null,
    projector_version integer not null,
    through_sequence bigint not null check (through_sequence >= 1),
    replay_sequences bigint[] not null,
    primary key (user_id, thread_id, turn_id),
    foreign key (user_id, thread_id, turn_id)
        references chat_turns (user_id, session_id, turn_id) on delete cascade
);
alter table chat_turn_history enable row level security;
drop policy if exists chat_turn_history_owner_all on chat_turn_history;
create policy chat_turn_history_owner_all on chat_turn_history
for all using (user_id = current_memory_user_id())
with check (user_id = current_memory_user_id());
