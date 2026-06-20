-- Baseline legacy credit-card profile metadata for Supabase Preview branches.
--
-- Vestry's canonical schema is still owned by Alembic. Supabase Preview checks
-- may apply generated schema diffs against a branch that lacks this older table,
-- so keep this migration idempotent and dependency-light.

create table if not exists public.credit_card_profiles (
    id uuid primary key,
    account_id uuid not null,
    issuer varchar(255),
    credit_limit numeric(18, 2),
    statement_day integer,
    payment_due_day integer,
    grace_period_days integer,
    autopay_mode varchar(32),
    minimum_payment_rule varchar(64),
    minimum_payment_fixed_amount numeric(18, 2),
    created_at timestamp with time zone not null default now(),
    updated_at timestamp with time zone not null default now(),
    unique (account_id)
);

create index if not exists ix_credit_card_profiles_account_id
    on public.credit_card_profiles (account_id);

do $$
begin
    if to_regclass('public.accounts') is not null
       and not exists (
           select 1
           from pg_constraint
           where conname = 'credit_card_profiles_account_id_fkey'
       )
    then
        alter table public.credit_card_profiles
            add constraint credit_card_profiles_account_id_fkey
            foreign key (account_id)
            references public.accounts(id)
            on delete cascade;
    end if;
end
$$;
