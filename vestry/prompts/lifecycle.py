"""Background sync and insight reconciliation, owned by the application lifetime."""

from __future__ import annotations

import asyncio
import random
from contextlib import suppress
from typing import TYPE_CHECKING

from vestry.logging import get_logger
from vestry.prompts.remote import create_prompt_sync

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = get_logger(__name__)


class InsightPromptReconciler:
    """Retry failed users independently, and never enqueue on unrelated prompt edits."""

    def __init__(self) -> None:
        self.applied: dict[str, tuple[str, ...]] = {}

    async def reconcile(self, app: FastAPI) -> bool:
        # Public-site and startup phases do not have an Automation owner.
        if not getattr(app.state, "startup_complete", False):
            return True
        if getattr(app.state, "automation_scheduler", None) is None:
            return True
        from vestry.application.services.profiles import ProfileService
        from vestry.automation.insights import INSIGHT_DEFINITIONS
        from vestry.ledger.tenancy import ledger_owner_scope
        from vestry.presentation.dependencies.providers import (
            get_app_update_bus,
            get_automation_service,
        )

        bus = get_app_update_bus()
        service = get_automation_service()
        if bus is None or service is None:
            return True
        online = set(bus.online_user_ids())
        self.applied = {k: v for k, v in self.applied.items() if k in online}
        revision = tuple(
            d.snapshot()[1]["prompt_revision"] for d in INSIGHT_DEFINITIONS
        )
        for user_id in online:
            if self.applied.get(user_id) == revision:
                continue
            try:
                with ledger_owner_scope(user_id):
                    profile = await ProfileService().get_by_auth_user_id(user_id)
                    if profile is None:
                        continue
                    await service.ensure_overview_insights(
                        user_id=user_id, timezone_name=profile.timezone
                    )
                self.applied[user_id] = revision
                app.state.automation_scheduler.wake()
            except Exception:
                # Retain the pending revision; the next cycle retries this user.
                logger.warning("prompt_insight_reconcile_failed")

        return all(self.applied.get(user_id) == revision for user_id in online)


async def start_prompt_sync(app: FastAPI, settings) -> None:
    sync = create_prompt_sync(settings)
    app.state.prompt_sync = sync
    if sync is None:
        return
    await asyncio.to_thread(sync.load_cache)
    reporter = None
    if sync.source == "proxy":
        from vestry.prompts.receipts import start_reporter

        reporter, app.state.prompt_receipt_task = start_reporter(sync)
    reconciler = InsightPromptReconciler()

    async def run() -> None:
        watcher = (
            asyncio.create_task(sync.watch(), name="prompt-watch")
            if sync.source == "proxy"
            else None
        )
        try:
            while True:
                sync.wake.clear()
                await sync.refresh()
                if reporter is not None:
                    reporter.wake.set()
                reconciled = await reconciler.reconcile(app)
                # Push delivers revisions immediately. Infrequent HTTP checks
                # cover missed notifications without polling every active device.
                delay = settings.prompt_refresh_seconds
                if sync.source == "proxy" and sync.watch_connected:
                    delay = max(300, delay)
                if not reconciled:
                    delay = min(delay, 10)
                if sync.failures:
                    delay = min(
                        300,
                        settings.prompt_refresh_seconds
                        * 2 ** min(sync.failures - 1, 6),
                    )
                delay = max(sync.retry_after, delay * random.uniform(0.9, 1.1))
                with suppress(TimeoutError):
                    await asyncio.wait_for(sync.wake.wait(), timeout=delay)
        finally:
            if watcher is not None:
                watcher.cancel()
                with suppress(asyncio.CancelledError):
                    await watcher
            await sync.close()

    app.state.prompt_sync_task = asyncio.create_task(run(), name="prompt-sync")


async def stop_prompt_sync(app: FastAPI) -> None:
    from vestry.prompts.receipts import reset_reporter

    tasks = [
        task
        for name in ("prompt_receipt_task", "prompt_sync_task")
        if (task := getattr(app.state, name, None)) is not None
    ]
    for task in tasks:
        task.cancel()
    try:
        # Cancel both producers before joining either. gather distinguishes
        # cancelled children from cancellation of this lifespan owner.
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                raise result
    finally:
        app.state.prompt_receipt_task = None
        app.state.prompt_sync_task = None
        reset_reporter()
