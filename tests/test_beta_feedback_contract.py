"""Focused contracts for the hosted FastAPI/PostgreSQL feedback boundary."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

from vestry.feedback.postgres import ClaimedFeedbackNotification
from vestry.feedback.worker import SlackFeedbackNotifier
from vestry.presentation.schemas.feedback import FeedbackCreate

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260813_0090_beta_feedback.py"


def test_feedback_migration_owns_feedback_diagnostics_and_outbox_atomically() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    assert '"beta_feedback"' in source
    assert '"beta_feedback_diagnostics"' in source
    assert '"beta_feedback_notification_outbox"' in source
    assert "uq_beta_feedback_owner_idempotency" in source
    assert "ck_beta_feedback_reasons" in source
    assert "postgresql.ARRAY" in source
    assert source.count('ondelete="CASCADE"') == 2
    assert "ix_beta_feedback_outbox_due" in source
    assert "attempts < 8 AND state IN ('pending', 'processing')" in source


def test_supabase_feedback_database_and_functions_are_removed() -> None:
    assert not (ROOT / "supabase/functions/submit-beta-feedback").exists()
    assert not (ROOT / "supabase/functions/retry-feedback-notifications").exists()
    assert not (ROOT / "supabase/migrations/20260716081543_beta_feedback.sql").exists()
    assert not (
        ROOT / "supabase/migrations/20260731090000_beta_feedback_multi_reason.sql"
    ).exists()


def test_feedback_schema_rejects_cross_field_and_diagnostic_overreach() -> None:
    with pytest.raises(ValidationError):
        FeedbackCreate.model_validate(
            {
                "idempotency_key": "00000000-0000-4000-8000-000000000001",
                "category": "bug",
                "source": "thumbs_down",
                "reasons": ["incorrect"],
                "message": "Wrong answer",
            }
        )

    with pytest.raises(ValidationError):
        FeedbackCreate.model_validate(
            {
                "idempotency_key": "00000000-0000-4000-8000-000000000001",
                "category": "bug",
                "source": "settings",
                "message": "Import stopped",
                "diagnostics": {
                    "schema_version": 1,
                    "error_codes": [],
                    "recent_events": [],
                    "account_balance": 123,
                },
            }
        )


@pytest.mark.asyncio
async def test_slack_notification_contains_metadata_but_no_user_body() -> None:
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    notifier = SlackFeedbackNotifier(
        webhook_url="https://hooks.slack.test/feedback",
        client=client,
    )
    item = ClaimedFeedbackNotification(
        feedback_id=UUID("00000000-0000-4000-8000-000000000001"),
        attempts=1,
        short_id="FB-00000000",
        category="question",
        source="help_menu",
        status="new",
        app_version="1.0.0",
        platform="darwin",
        allow_contact=True,
        diagnostics_included=False,
    )

    await notifier.send(item)
    await client.aclose()

    serialized = json.dumps(captured)
    assert "FB-00000000" in serialized
    assert "question" in serialized
    assert "message" not in serialized
    assert "context" not in serialized


def test_feedback_retention_is_bounded_to_one_year() -> None:
    source = (ROOT / "vestry/feedback/postgres.py").read_text(encoding="utf-8")

    assert "RETENTION_DAYS = 365" in source
    assert "delete_after=now + timedelta(days=RETENTION_DAYS)" in source
    assert "pg_advisory_xact_lock" in source
    assert datetime.now(UTC).tzinfo is not None
