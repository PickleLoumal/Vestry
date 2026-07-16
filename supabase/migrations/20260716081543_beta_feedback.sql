create table if not exists public.beta_feedback (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    idempotency_key uuid not null,
    short_id text not null unique,
    category text not null check (category in ('bug', 'idea', 'question', 'ai_response', 'other')),
    source text not null check (source in ('help_menu', 'settings', 'thumbs_down')),
    reason text check (
        reason is null
        or reason in ('incorrect', 'unclear', 'missing_context', 'tool_data_problem', 'other')
    ),
    context jsonb check (context is null or jsonb_typeof(context) = 'object'),
    message text not null check (char_length(message) between 1 and 5000),
    allow_contact boolean not null default false,
    diagnostics_included boolean not null default false,
    status text not null default 'new'
        check (status in ('new', 'acknowledged', 'investigating', 'resolved', 'closed')),
    app_version text,
    build_sha text,
    platform text,
    architecture text,
    locale text,
    installation_id uuid,
    created_at timestamptz not null default now(),
    resolved_at timestamptz,
    delete_after timestamptz not null default (now() + interval '12 months'),
    unique (user_id, idempotency_key)
);

create index if not exists beta_feedback_user_created_idx
    on public.beta_feedback (user_id, created_at desc);
create index if not exists beta_feedback_status_created_idx
    on public.beta_feedback (status, created_at desc);

create table if not exists public.beta_feedback_diagnostics (
    feedback_id uuid primary key references public.beta_feedback(id) on delete cascade,
    schema_version integer not null default 1 check (schema_version = 1),
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create table if not exists public.beta_feedback_notification_outbox (
    feedback_id uuid primary key references public.beta_feedback(id) on delete cascade,
    state text not null default 'pending'
        check (state in ('pending', 'processing', 'delivered', 'failed')),
    attempts integer not null default 0 check (attempts >= 0),
    next_attempt_at timestamptz not null default now(),
    delivered_at timestamptz,
    last_error text,
    updated_at timestamptz not null default now()
);

create index if not exists beta_feedback_outbox_retry_idx
    on public.beta_feedback_notification_outbox (state, next_attempt_at)
    where attempts < 8 and state in ('pending', 'processing');

create or replace function public.set_beta_feedback_delete_after()
returns trigger
language plpgsql
set search_path = public
as $$
begin
    new.delete_after := coalesce(
        new.delete_after,
        old.delete_after,
        now() + interval '12 months'
    );
    if new.status = 'closed' and old.status is distinct from 'closed' then
        new.delete_after := least(new.delete_after, now() + interval '12 months');
    end if;
    return new;
end;
$$;

revoke all on function public.set_beta_feedback_delete_after() from public, anon, authenticated;
grant execute on function public.set_beta_feedback_delete_after() to service_role;

drop trigger if exists beta_feedback_set_delete_after on public.beta_feedback;
create trigger beta_feedback_set_delete_after
before update of status on public.beta_feedback
for each row execute function public.set_beta_feedback_delete_after();

create or replace function public.enqueue_beta_feedback_notification()
returns trigger
language plpgsql
set search_path = public
as $$
begin
    insert into public.beta_feedback_notification_outbox (
        feedback_id,
        next_attempt_at
    ) values (
        new.id,
        now() + interval '1 minute'
    );
    return new;
end;
$$;

revoke all on function public.enqueue_beta_feedback_notification()
    from public, anon, authenticated;
grant execute on function public.enqueue_beta_feedback_notification() to service_role;

drop trigger if exists beta_feedback_enqueue_notification on public.beta_feedback;
create trigger beta_feedback_enqueue_notification
after insert on public.beta_feedback
for each row execute function public.enqueue_beta_feedback_notification();

alter table public.beta_feedback enable row level security;
alter table public.beta_feedback_diagnostics enable row level security;
alter table public.beta_feedback_notification_outbox enable row level security;

revoke all on public.beta_feedback from public, anon, authenticated;
revoke all on public.beta_feedback_diagnostics from public, anon, authenticated;
revoke all on public.beta_feedback_notification_outbox from public, anon, authenticated;

grant select, delete on public.beta_feedback to authenticated;
grant select on public.beta_feedback_diagnostics to authenticated;
grant all on public.beta_feedback to service_role;
grant all on public.beta_feedback_diagnostics to service_role;
grant all on public.beta_feedback_notification_outbox to service_role;

create or replace function public.claim_beta_feedback_notifications(
    p_limit integer default 20
)
returns table (
    feedback_id uuid,
    attempts integer,
    feedback jsonb
)
language plpgsql
set search_path = public
as $$
begin
    return query
    with claimed as materialized (
        select outbox.feedback_id
          from public.beta_feedback_notification_outbox as outbox
         where outbox.state in ('pending', 'processing')
           and outbox.next_attempt_at <= now()
           and outbox.attempts < 8
         order by outbox.next_attempt_at
         limit least(greatest(coalesce(p_limit, 20), 1), 20)
           for update skip locked
    ), updated as (
        update public.beta_feedback_notification_outbox as outbox
           set state = 'processing',
               attempts = outbox.attempts + 1,
               next_attempt_at = now() + interval '5 minutes',
               updated_at = now()
          from claimed
         where outbox.feedback_id = claimed.feedback_id
        returning outbox.feedback_id, outbox.attempts
    )
    select updated.feedback_id,
           updated.attempts,
           jsonb_build_object(
               'short_id', beta_feedback.short_id,
               'category', beta_feedback.category,
               'source', beta_feedback.source,
               'status', beta_feedback.status,
               'app_version', beta_feedback.app_version,
               'platform', beta_feedback.platform,
               'allow_contact', beta_feedback.allow_contact,
               'diagnostics_included', beta_feedback.diagnostics_included
           )
      from updated
      join public.beta_feedback
        on beta_feedback.id = updated.feedback_id;
end;
$$;

revoke all on function public.claim_beta_feedback_notifications(integer)
    from public, anon, authenticated;
grant execute on function public.claim_beta_feedback_notifications(integer)
    to service_role;

create or replace function public.purge_expired_beta_feedback()
returns integer
language plpgsql
set search_path = public
as $$
declare
    deleted_count integer;
begin
    delete from public.beta_feedback
     where delete_after <= now();
    get diagnostics deleted_count = row_count;
    return deleted_count;
end;
$$;

revoke all on function public.purge_expired_beta_feedback()
    from public, anon, authenticated;
grant execute on function public.purge_expired_beta_feedback()
    to service_role;

create or replace function public.submit_beta_feedback_record(
    p_feedback jsonb,
    p_diagnostics jsonb default null
)
returns jsonb
language plpgsql
set search_path = public
as $$
declare
    feedback_row public.beta_feedback%rowtype;
    owner_id uuid := (p_feedback ->> 'user_id')::uuid;
    request_key uuid := (p_feedback ->> 'idempotency_key')::uuid;
    recent_count integer;
begin
    -- Serialize submissions per owner so the hourly limit cannot be bypassed
    -- by concurrent requests.
    perform pg_advisory_xact_lock(hashtextextended(owner_id::text, 0));

    select feedback.*
      into feedback_row
      from public.beta_feedback as feedback
     where feedback.user_id = owner_id
       and feedback.idempotency_key = request_key;
    if found then
        return jsonb_build_object(
            'feedback', to_jsonb(feedback_row),
            'was_created', false
        );
    end if;

    select count(*)
      into recent_count
      from public.beta_feedback as feedback
     where feedback.user_id = owner_id
       and feedback.created_at >= now() - interval '1 hour';
    if recent_count >= 5 then
        raise exception using
            errcode = 'P0001',
            message = 'feedback_rate_limited';
    end if;

    insert into public.beta_feedback (
        id,
        user_id,
        idempotency_key,
        short_id,
        category,
        source,
        reason,
        context,
        message,
        allow_contact,
        diagnostics_included,
        app_version,
        build_sha,
        platform,
        architecture,
        locale,
        installation_id
    ) values (
        (p_feedback ->> 'id')::uuid,
        owner_id,
        request_key,
        p_feedback ->> 'short_id',
        p_feedback ->> 'category',
        p_feedback ->> 'source',
        nullif(p_feedback ->> 'reason', ''),
        case
            when p_feedback -> 'context' is null
              or p_feedback -> 'context' = 'null'::jsonb then null
            else p_feedback -> 'context'
        end,
        p_feedback ->> 'message',
        coalesce((p_feedback ->> 'allow_contact')::boolean, false),
        p_diagnostics is not null and p_diagnostics <> 'null'::jsonb,
        p_feedback ->> 'app_version',
        p_feedback ->> 'build_sha',
        p_feedback ->> 'platform',
        p_feedback ->> 'architecture',
        p_feedback ->> 'locale',
        nullif(p_feedback ->> 'installation_id', '')::uuid
    )
    returning * into feedback_row;

    if p_diagnostics is not null and p_diagnostics <> 'null'::jsonb then
        insert into public.beta_feedback_diagnostics (
            feedback_id,
            schema_version,
            payload
        ) values (
            feedback_row.id,
            1,
            p_diagnostics
        );
    end if;

    return jsonb_build_object(
        'feedback', to_jsonb(feedback_row),
        'was_created', true
    );
end;
$$;

revoke all on function public.submit_beta_feedback_record(jsonb, jsonb)
    from public, anon, authenticated;
grant execute on function public.submit_beta_feedback_record(jsonb, jsonb)
    to service_role;

create policy beta_feedback_owner_select
    on public.beta_feedback for select
    to authenticated
    using ((select auth.uid()) = user_id);

create policy beta_feedback_owner_delete
    on public.beta_feedback for delete
    to authenticated
    using ((select auth.uid()) = user_id);

create policy beta_feedback_diagnostics_owner_select
    on public.beta_feedback_diagnostics for select
    to authenticated
    using (
        exists (
            select 1
            from public.beta_feedback feedback
            where feedback.id = feedback_id
              and feedback.user_id = (select auth.uid())
        )
    );

comment on table public.beta_feedback is
    'Authenticated, user-authored beta feedback. Financial and conversation content must not be added automatically.';
comment on table public.beta_feedback_diagnostics is
    'Explicitly consented, allowlisted diagnostics attached to beta feedback.';
comment on table public.beta_feedback_notification_outbox is
    'Private Slack delivery state; service-role access only.';
