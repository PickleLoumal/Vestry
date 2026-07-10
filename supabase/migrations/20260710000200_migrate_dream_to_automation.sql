-- Move Dream scheduling onto the durable, Chat-backed Automation runtime.
--
-- Candidate users match the former Dream loop: active curated memory owners plus
-- owners of unconsolidated profile signals. Legacy model preferences are copied
-- into the immutable execution configuration without deleting historical data.

do $$
begin
    create temporary table dream_automation_candidates (
        user_id text primary key,
        preference jsonb not null default '{}'::jsonb
    ) on commit drop;

    if to_regclass('public.rag_memory_curated') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id)
            select distinct user_id
            from public.rag_memory_curated
            where superseded_by is null
              and nullif(btrim(user_id), '') is not null
            on conflict (user_id) do nothing
        $sql$;
    end if;

    if to_regclass('memory.rag_memory_curated') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id)
            select distinct user_id
            from memory.rag_memory_curated
            where superseded_by is null
              and nullif(btrim(user_id), '') is not null
            on conflict (user_id) do nothing
        $sql$;
    end if;

    if to_regclass('public.rag_profile_signals') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id)
            select distinct user_id
            from public.rag_profile_signals
            where consolidated_at is null
              and nullif(btrim(user_id), '') is not null
            on conflict (user_id) do nothing
        $sql$;
    end if;

    if to_regclass('memory.rag_profile_signals') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id)
            select distinct user_id
            from memory.rag_profile_signals
            where consolidated_at is null
              and nullif(btrim(user_id), '') is not null
            on conflict (user_id) do nothing
        $sql$;
    end if;

    -- Preferences are candidates in their own right: otherwise a user who only
    -- configured Dream would lose that configuration when the old table drops.
    -- Apply public first and memory second so the canonical Supabase schema wins
    -- on overlapping keys while retaining any fallback-only keys.
    if to_regclass('public.rag_user_dream_preferences') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id, preference)
            select
                btrim(actor),
                case
                    when jsonb_typeof(payload) = 'object' then payload
                    else '{}'::jsonb
                end
            from public.rag_user_dream_preferences
            where nullif(btrim(actor), '') is not null
            on conflict (user_id) do update
            set preference = dream_automation_candidates.preference
                || excluded.preference
        $sql$;
    end if;

    if to_regclass('memory.rag_user_dream_preferences') is not null then
        execute $sql$
            insert into dream_automation_candidates (user_id, preference)
            select
                btrim(actor),
                case
                    when jsonb_typeof(payload) = 'object' then payload
                    else '{}'::jsonb
                end
            from memory.rag_user_dream_preferences
            where nullif(btrim(actor), '') is not null
            on conflict (user_id) do update
            set preference = dream_automation_candidates.preference
                || excluded.preference
        $sql$;
    end if;

    with normalized as (
        select
            user_id,
            preference,
            coalesce(
                nullif(preference ->> 'mode', ''),
                nullif(preference ->> 'model', ''),
                'reasoning'
            ) as mode_id
        from dream_automation_candidates
    ), configured as (
        select
            gen_random_uuid() as automation_id,
            user_id,
            coalesce(
                nullif(preference ->> 'provider', ''),
                case
                    when mode_id in ('gemini', 'gemini-thinking') then 'gemini'
                    when mode_id in ('glm', 'glm-thinking') then 'glm'
                    else 'xai'
                end
            ) as provider,
            coalesce(
                nullif(preference ->> 'provider_model', ''),
                case
                    when nullif(preference ->> 'model', '') is not null
                         and preference ->> 'model' not in (
                             'fast', 'reasoning', 'gemini', 'gemini-thinking',
                             'glm', 'glm-thinking'
                         )
                        then preference ->> 'model'
                    when mode_id in ('gemini', 'gemini-thinking')
                        then 'gemini-3.5-flash'
                    when mode_id in ('glm', 'glm-thinking')
                        then 'glm-5.2'
                    else 'grok-4.3-latest'
                end
            ) as provider_model
        from normalized
    )
    insert into memory.automations (
        id,
        user_id,
        name,
        instruction,
        status,
        schedule,
        execution_config,
        grants,
        pause_reason,
        next_run_at
    )
    select
        automation_id,
        user_id,
        'Dream profile consolidation',
        'Load the dream-profile skill, call memory_dream_consolidate exactly once with force=false, then summarize the result without repeating private evidence.',
        'paused',
        jsonb_build_object(
            'kind', 'cron',
            'expression', '0 3 * * *',
            'timezone', 'Asia/Hong_Kong'
        ),
        jsonb_build_object(
            'template_id', 'dream',
            'provider', provider,
            'model', provider_model,
            'options', '{}'::jsonb,
            'web_search', false,
            'skill_ids', jsonb_build_array('dream-profile'),
            'enabled_tool_names', jsonb_build_array('memory_dream_consolidate')
        ),
        jsonb_build_array(
            jsonb_build_object(
                'tool_name', 'memory_dream_consolidate',
                'actions', jsonb_build_array('invoke'),
                'scope', jsonb_build_object('user_id', user_id, 'force', false)
            )
        ),
        -- Stable reason code: DREAM_ENABLED may be false during migration, so
        -- an operator must explicitly resume after enabling Dream execution.
        'migrated_requires_enable',
        case
            when (now() at time zone 'Asia/Hong_Kong')::time < time '03:00'
                then (
                    date_trunc('day', now() at time zone 'Asia/Hong_Kong')
                    + interval '3 hours'
                ) at time zone 'Asia/Hong_Kong'
            else (
                date_trunc('day', now() at time zone 'Asia/Hong_Kong')
                + interval '1 day 3 hours'
            ) at time zone 'Asia/Hong_Kong'
        end
    from configured
    where not exists (
        select 1
        from memory.automations as existing
        where existing.user_id = configured.user_id
          and existing.execution_config ->> 'template_id' = 'dream'
    );
end
$$;

-- Profile blocks/revisions, signals, and the consolidation log remain active.
-- Existing Dream run, event, and preference rows remain historical source data.
-- Runtime/API/UI code no longer reads, writes, or exposes that transport.
