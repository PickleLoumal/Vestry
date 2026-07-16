"""Static security contract for the hosted beta-feedback boundary."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260716081543_beta_feedback.sql"
FUNCTION = ROOT / "supabase/functions/submit-beta-feedback/index.ts"
RETRY_FUNCTION = ROOT / "supabase/functions/retry-feedback-notifications/index.ts"


def test_feedback_tables_force_writes_through_the_rate_limited_function() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "alter table public.beta_feedback enable row level security" in sql
    assert "revoke all on public.beta_feedback from public, anon, authenticated" in sql
    assert "grant select, delete on public.beta_feedback to authenticated" in sql
    assert "grant select, insert, delete on public.beta_feedback" not in sql
    assert "create policy beta_feedback_owner_insert" not in sql
    assert "using ((select auth.uid()) = user_id)" in sql
    assert "revoke all on public.beta_feedback_notification_outbox" in sql
    assert "revoke all on function public.set_beta_feedback_delete_after()" in sql
    assert "before update of status on public.beta_feedback" in sql
    assert "delete_after timestamptz not null default" in sql
    assert "create or replace function public.purge_expired_beta_feedback()" in sql


def test_feedback_insert_atomically_enqueues_a_private_notification() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")

    assert "context jsonb" in sql
    assert (
        "create or replace function public.enqueue_beta_feedback_notification()"
        in sql
    )
    assert "after insert on public.beta_feedback" in sql
    assert "insert into public.beta_feedback_notification_outbox" in sql
    assert (
        "revoke all on function public.enqueue_beta_feedback_notification()"
        in sql
    )
    assert "create or replace function public.submit_beta_feedback_record(" in sql
    assert "pg_advisory_xact_lock" in sql
    assert "p_diagnostics jsonb" in sql


def test_feedback_function_keeps_slack_body_metadata_only() -> None:
    source = FUNCTION.read_text(encoding="utf-8")
    slack_block = source.split("async function notifySlack", 1)[1].split(
        "Deno.serve", 1
    )[0]

    assert "feedback.message" not in slack_block
    assert "feedback.context" not in slack_block
    assert "feedback.short_id" in slack_block
    assert "feedback.status" in slack_block
    assert "SLACK_BETA_FEEDBACK_WEBHOOK_URL" in slack_block
    assert "AbortSignal.timeout(5_000)" in slack_block
    assert "userClient.auth.getUser()" in source
    assert "(count ?? 0) >= 5" in source


def test_feedback_function_validates_nested_diagnostics_and_query_failures() -> None:
    source = FUNCTION.read_text(encoding="utf-8")

    assert "validateRecentEvents" in source
    assert "validateContext" in source
    assert "MAX_REQUEST_BYTES" in source
    assert "PayloadTooLargeError" in source
    assert "Unsupported recent event key" in source
    assert "duplicateError" in source
    assert "countError" in source
    assert ".from('beta_feedback_notification_outbox').insert" not in source
    assert '.from("beta_feedback_notification_outbox").insert' not in source
    assert '"submit_beta_feedback_record"' in source
    assert '.from("beta_feedback").insert' not in source


def test_slack_retry_workers_claim_rows_atomically_with_a_lease() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    source = RETRY_FUNCTION.read_text(encoding="utf-8")

    assert "create or replace function public.claim_beta_feedback_notifications(" in sql
    assert "for update skip locked" in sql
    assert "state = 'processing'" in sql
    assert "admin.rpc(" in source
    assert '"claim_beta_feedback_notifications"' in source
    assert 'AbortSignal.timeout(5_000)' in source
