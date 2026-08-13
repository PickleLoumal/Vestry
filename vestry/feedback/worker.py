"""Lease-aware Slack delivery worker for the beta-feedback outbox."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta

import httpx

from vestry.feedback.postgres import (
    ClaimedFeedbackNotification,
    FeedbackRepository,
)
from vestry.logging import get_logger

logger = get_logger(__name__)


class SlackFeedbackNotifier:
    """Send privacy-minimized feedback metadata to a Slack webhook."""

    def __init__(
        self,
        *,
        webhook_url: str,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._webhook_url = webhook_url
        self._client = client or httpx.AsyncClient(timeout=5.0)
        self._owns_client = client is None

    async def send(self, item: ClaimedFeedbackNotification) -> None:
        app = item.app_version or "unknown"
        platform = item.platform or "unknown"
        contact = "yes" if item.allow_contact else "no"
        diagnostics = "included" if item.diagnostics_included else "not included"
        response = await self._client.post(
            self._webhook_url,
            json={
                "text": f"New Vestry beta feedback {item.short_id}",
                "blocks": [
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                f"*New beta feedback {item.short_id}*\n"
                                f"Category: {item.category}\n"
                                f"Source: {item.source}\n"
                                f"Status: {item.status}\n"
                                f"App: {app} · {platform}\n"
                                f"Contact requested: {contact} · "
                                f"Diagnostics: {diagnostics}"
                            ),
                        },
                    }
                ],
            },
        )
        response.raise_for_status()

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class FeedbackNotificationWorker:
    """Poll, lease, and deliver feedback notifications until stopped."""

    def __init__(
        self,
        *,
        repository: FeedbackRepository,
        notifier: SlackFeedbackNotifier,
        poll_interval_seconds: float = 10.0,
        worker_id: str | None = None,
    ) -> None:
        self._repository = repository
        self._notifier = notifier
        self._poll_interval_seconds = max(1.0, poll_interval_seconds)
        self._worker_id = worker_id or f"feedback:{uuid.uuid4()}"
        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._next_purge_at = datetime.now(UTC)

    def wake(self) -> None:
        self._wake.set()

    async def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    async def run_once(self) -> tuple[int, int]:
        now = datetime.now(UTC)
        if now >= self._next_purge_at:
            purged = await self._repository.purge_expired()
            if purged:
                logger.info("feedback_retention_purged", count=purged)
            self._next_purge_at = now + timedelta(days=1)

        claimed = await self._repository.claim_due_notifications(
            worker_id=self._worker_id
        )
        delivered = 0
        for item in claimed:
            try:
                await self._notifier.send(item)
                updated = await self._repository.mark_notification_delivered(
                    feedback_id=item.feedback_id,
                    worker_id=self._worker_id,
                )
                if updated:
                    delivered += 1
            except Exception as exc:
                await self._repository.mark_notification_failed(
                    feedback_id=item.feedback_id,
                    worker_id=self._worker_id,
                    attempts=item.attempts,
                    error=str(exc) or type(exc).__name__,
                )
                logger.warning(
                    "feedback_notification_failed",
                    feedback_id=str(item.feedback_id),
                    attempts=item.attempts,
                    error_type=type(exc).__name__,
                )
        return len(claimed), delivered

    async def run_forever(self) -> None:
        try:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    await self.run_once()
                except Exception as exc:
                    logger.warning(
                        "feedback_worker_tick_failed",
                        error_type=type(exc).__name__,
                    )
                if self._stop.is_set():
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._wake.wait(), timeout=self._poll_interval_seconds
                    )
        finally:
            await self._notifier.close()
