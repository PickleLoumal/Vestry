-- Publish one user-scoped projection invalidation from the same transaction
-- that mutates canonical Automation state. PostgreSQL delivers NOTIFY only
-- after commit, so clients never observe an event for rolled-back state.

create or replace function memory.publish_automation_projection_change()
returns trigger
language plpgsql
set search_path = memory, pg_temp
as $$
declare
    projection_user_id text;
    projection_automation_id uuid;
    projection_updated_at timestamptz;
    changed_row record;
begin
    if tg_op = 'DELETE' then
        changed_row := old;
    else
        changed_row := new;
    end if;

    if tg_table_name = 'automations' then
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.id;
        projection_updated_at := coalesce(changed_row.updated_at, now());
    elsif tg_table_name = 'automation_runs' then
        projection_user_id := changed_row.user_id;
        projection_automation_id := changed_row.automation_id;
        projection_updated_at := coalesce(changed_row.updated_at, now());
    elsif tg_table_name = 'automation_run_attempts' then
        projection_user_id := changed_row.user_id;
        select run.automation_id
        into projection_automation_id
        from memory.automation_runs as run
        where run.id = changed_row.run_id;
        projection_updated_at := coalesce(changed_row.updated_at, now());
    end if;

    if projection_user_id is not null and projection_automation_id is not null then
        perform pg_notify(
            'vestry_automation_projection_updates',
            json_build_object(
                'user_id', projection_user_id,
                'update', json_build_object(
                    'schema_version', 1,
                    'event', 'automation_projection_changed',
                    'automation_id', projection_automation_id,
                    'updated_at', projection_updated_at
                )
            )::text
        );
    end if;

    if tg_op = 'DELETE' then
        return old;
    end if;
    return new;
end
$$;

drop trigger if exists automations_projection_change on memory.automations;
create trigger automations_projection_change
after insert or update or delete on memory.automations
for each row execute function memory.publish_automation_projection_change();

drop trigger if exists automation_runs_projection_change on memory.automation_runs;
create trigger automation_runs_projection_change
after insert or delete or update of
    status, reviewed_at, error, result, attempt_count, coalesced_count,
    available_at, scheduled_for, started_at, completed_at,
    instruction_snapshot, config_snapshot, grants_snapshot,
    trigger_evidence_snapshot, contributing_event_ids, definition_version
on memory.automation_runs
for each row execute function memory.publish_automation_projection_change();

drop trigger if exists automation_attempts_projection_change
    on memory.automation_run_attempts;
create trigger automation_attempts_projection_change
after insert or delete or update of
    status, error, memory_status, memory_error, memory_entry_at, completed_at
on memory.automation_run_attempts
for each row execute function memory.publish_automation_projection_change();
