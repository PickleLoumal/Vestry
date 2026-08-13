"""PostgreSQL repository for authenticated feedback and its durable outbox."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, text, update

from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    BetaFeedbackDiagnosticsModel,
    BetaFeedbackModel,
    BetaFeedbackNotificationOutboxModel,
)

MAX_SUBMISSIONS_PER_HOUR = 5
MAX_DELIVERY_ATTEMPTS = 8
RETENTION_DAYS = 365


class FeedbackRateLimitError(RuntimeError):
    """Raised when one owner exceeds the feedback submission allowance."""


@dataclass(frozen=True, slots=True)
class FeedbackReceiptRecord:
    id: uuid.UUID
    short_id: str
    created_at: datetime
    created: bool


@dataclass(frozen=True, slots=True)
class FeedbackSubmissionRecord:
    idempotency_key: uuid.UUID
    category: str
    source: str
    reasons: tuple[str, ...]
    message: str
    allow_contact: bool
    context: dict[str, str] | None
    diagnostics: dict[str, Any] | None
    installation_id: uuid.UUID | None
    app_version: str | None
    build_sha: str | None
    platform: str | None
    architecture: str | None
    locale: str | None


@dataclass(frozen=True, slots=True)
class ClaimedFeedbackNotification:
    feedback_id: uuid.UUID
    attempts: int
    short_id: str
    category: str
    source: str
    status: str
    app_version: str | None
    platform: str | None
    allow_contact: bool
    diagnostics_included: bool


class FeedbackRepository:
    """Own the feedback, diagnostics, and notification transaction boundary."""

    async def submit(
        self,
        *,
        owner_user_id: str,
        submission: FeedbackSubmissionRecord,
    ) -> FeedbackReceiptRecord:
        now = datetime.now(UTC)
        async with session_scope() as session:
            # Serialize rate-limit and idempotency decisions for one owner.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:owner, 0))"),
                {"owner": owner_user_id},
            )
            duplicate = await session.scalar(
                select(BetaFeedbackModel).where(
                    BetaFeedbackModel.owner_user_id == owner_user_id,
                    BetaFeedbackModel.idempotency_key == submission.idempotency_key,
                )
            )
            if duplicate is not None:
                return FeedbackReceiptRecord(
                    id=duplicate.id,
                    short_id=duplicate.short_id,
                    created_at=duplicate.created_at,
                    created=False,
                )

            recent_count = await session.scalar(
                select(func.count())
                .select_from(BetaFeedbackModel)
                .where(
                    BetaFeedbackModel.owner_user_id == owner_user_id,
                    BetaFeedbackModel.created_at >= now - timedelta(hours=1),
                )
            )
            if int(recent_count or 0) >= MAX_SUBMISSIONS_PER_HOUR:
                raise FeedbackRateLimitError

            feedback_id = uuid.uuid4()
            feedback = BetaFeedbackModel(
                id=feedback_id,
                owner_user_id=owner_user_id,
                idempotency_key=submission.idempotency_key,
                short_id=f"FB-{feedback_id.hex[:8].upper()}",
                category=submission.category,
                source=submission.source,
                reasons=list(submission.reasons),
                context=submission.context,
                message=submission.message,
                allow_contact=submission.allow_contact,
                diagnostics_included=submission.diagnostics is not None,
                status="new",
                app_version=submission.app_version,
                build_sha=submission.build_sha,
                platform=submission.platform,
                architecture=submission.architecture,
                locale=submission.locale,
                installation_id=submission.installation_id,
                created_at=now,
                delete_after=now + timedelta(days=RETENTION_DAYS),
            )
            session.add(feedback)
            if submission.diagnostics is not None:
                session.add(
                    BetaFeedbackDiagnosticsModel(
                        feedback_id=feedback_id,
                        schema_version=1,
                        payload=submission.diagnostics,
                    )
                )
            session.add(
                BetaFeedbackNotificationOutboxModel(
                    feedback_id=feedback_id,
                    state="pending",
                    attempts=0,
                    next_attempt_at=now,
                )
            )
            await session.flush()
            return FeedbackReceiptRecord(
                id=feedback.id,
                short_id=feedback.short_id,
                created_at=feedback.created_at,
                created=True,
            )

    async def claim_due_notifications(
        self,
        *,
        worker_id: str,
        limit: int = 20,
        lease_seconds: int = 60,
    ) -> list[ClaimedFeedbackNotification]:
        now = datetime.now(UTC)
        lease_until = now + timedelta(seconds=lease_seconds)
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(
                        BetaFeedbackNotificationOutboxModel,
                        BetaFeedbackModel,
                    )
                    .join(
                        BetaFeedbackModel,
                        BetaFeedbackModel.id
                        == BetaFeedbackNotificationOutboxModel.feedback_id,
                    )
                    .where(
                        BetaFeedbackNotificationOutboxModel.attempts
                        < MAX_DELIVERY_ATTEMPTS,
                        or_(
                            and_(
                                BetaFeedbackNotificationOutboxModel.state == "pending",
                                BetaFeedbackNotificationOutboxModel.next_attempt_at
                                <= now,
                            ),
                            and_(
                                BetaFeedbackNotificationOutboxModel.state
                                == "processing",
                                BetaFeedbackNotificationOutboxModel.lease_expires_at
                                <= now,
                            ),
                        ),
                    )
                    .order_by(BetaFeedbackNotificationOutboxModel.next_attempt_at)
                    .limit(max(1, min(limit, 20)))
                    .with_for_update(skip_locked=True)
                )
            ).all()
            claimed: list[ClaimedFeedbackNotification] = []
            for outbox, feedback in rows:
                outbox.state = "processing"
                outbox.attempts += 1
                outbox.lease_owner = worker_id
                outbox.lease_expires_at = lease_until
                outbox.updated_at = now
                claimed.append(
                    ClaimedFeedbackNotification(
                        feedback_id=feedback.id,
                        attempts=outbox.attempts,
                        short_id=feedback.short_id,
                        category=feedback.category,
                        source=feedback.source,
                        status=feedback.status,
                        app_version=feedback.app_version,
                        platform=feedback.platform,
                        allow_contact=feedback.allow_contact,
                        diagnostics_included=feedback.diagnostics_included,
                    )
                )
            return claimed

    async def mark_notification_delivered(
        self, *, feedback_id: uuid.UUID, worker_id: str
    ) -> bool:
        now = datetime.now(UTC)
        async with session_scope() as session:
            result = await session.execute(
                update(BetaFeedbackNotificationOutboxModel)
                .where(
                    BetaFeedbackNotificationOutboxModel.feedback_id == feedback_id,
                    BetaFeedbackNotificationOutboxModel.lease_owner == worker_id,
                    BetaFeedbackNotificationOutboxModel.state == "processing",
                )
                .values(
                    state="delivered",
                    delivered_at=now,
                    last_error=None,
                    lease_owner=None,
                    lease_expires_at=None,
                    updated_at=now,
                )
            )
            return bool(result.rowcount)

    async def mark_notification_failed(
        self,
        *,
        feedback_id: uuid.UUID,
        worker_id: str,
        attempts: int,
        error: str,
    ) -> bool:
        now = datetime.now(UTC)
        exhausted = attempts >= MAX_DELIVERY_ATTEMPTS
        delay_minutes = min(60, 2**attempts)
        async with session_scope() as session:
            result = await session.execute(
                update(BetaFeedbackNotificationOutboxModel)
                .where(
                    BetaFeedbackNotificationOutboxModel.feedback_id == feedback_id,
                    BetaFeedbackNotificationOutboxModel.lease_owner == worker_id,
                    BetaFeedbackNotificationOutboxModel.state == "processing",
                )
                .values(
                    state="failed" if exhausted else "pending",
                    next_attempt_at=now + timedelta(minutes=delay_minutes),
                    last_error=error[:300],
                    lease_owner=None,
                    lease_expires_at=None,
                    updated_at=now,
                )
            )
            return bool(result.rowcount)

    async def purge_expired(self) -> int:
        async with session_scope() as session:
            result = await session.execute(
                delete(BetaFeedbackModel).where(
                    BetaFeedbackModel.delete_after <= datetime.now(UTC)
                )
            )
            return int(result.rowcount or 0)
