"""Celery tasks for durable CSV import workflows."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from vestry.config import settings
from vestry.imports.celery_app import celery_app
from vestry.imports.store import PostgresCsvImportStore
from vestry.imports.workflow import (
    run_csv_import_analysis,
    run_csv_import_commit,
    run_csv_review_resolution,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.market.engine import MarketDataEngine

ANALYZE_TASK_NAME = "vestry.imports.tasks.analyze_import_session"
COMMIT_TASK_NAME = "vestry.imports.tasks.commit_import_session"
REVIEW_RESOLUTION_TASK_NAME = "vestry.imports.tasks.resolve_review_selection"
CLEANUP_TASK_NAME = "vestry.imports.tasks.cleanup_expired_raw_data"

_worker_loop: asyncio.AbstractEventLoop | None = None
_worker_loop_pid: int | None = None


@lru_cache(maxsize=1)
def get_csv_import_model_preferences_repository() -> RuntimeStore:
    """Return the worker-process model-preference repository."""

    return RuntimeStore(default_user_id=settings.default_user_id)


def _run_async(coro):
    """Keep one event loop per prefork worker process for async DB clients."""
    global _worker_loop, _worker_loop_pid
    pid = os.getpid()
    if _worker_loop is None or _worker_loop_pid != pid or _worker_loop.is_closed():
        _worker_loop = asyncio.new_event_loop()
        _worker_loop_pid = pid
    return _worker_loop.run_until_complete(coro)


@celery_app.task(
    bind=True,
    name=ANALYZE_TASK_NAME,
    autoretry_for=(RuntimeError, ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_jitter=True,
    retry_kwargs={"max_retries": 3},
)
def analyze_import_session(
    _task,
    *,
    session_id: str,
    version: int,
    owner_user_id: str,
) -> dict:
    return _run_async(
        run_csv_import_analysis(
            market_data_provider=MarketDataEngine(),
            model_preferences_repository=(
                get_csv_import_model_preferences_repository()
            ),
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
        )
    )


@celery_app.task(
    bind=True,
    name=COMMIT_TASK_NAME,
    autoretry_for=(RuntimeError, ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_jitter=True,
    retry_kwargs={"max_retries": 3},
)
def commit_import_session(
    _task,
    *,
    session_id: str,
    version: int,
    owner_user_id: str,
    idempotency_key: str,
) -> dict:
    return _run_async(
        run_csv_import_commit(
            market_data_provider=MarketDataEngine(),
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            idempotency_key=idempotency_key,
        )
    )


@celery_app.task(name=REVIEW_RESOLUTION_TASK_NAME)
def resolve_review_selection(
    *,
    run_id: str,
    session_id: str,
    owner_user_id: str,
) -> dict:
    return _run_async(
        run_csv_review_resolution(
            model_preferences_repository=(
                get_csv_import_model_preferences_repository()
            ),
            run_id=run_id,
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
    )


@celery_app.task(name=CLEANUP_TASK_NAME)
def cleanup_expired_raw_data() -> dict:
    async def cleanup() -> dict[str, int]:
        now = datetime.now(UTC)
        store = PostgresCsvImportStore()
        recovered = await store.fail_stale_in_progress(
            stale_before=now
            - timedelta(seconds=settings.csv_import_task_time_limit_seconds + 300)
        )
        deleted = await store.purge_expired_raw_data(now=now)
        return {"deleted": deleted, "recovered": recovered}

    return _run_async(cleanup())


__all__ = [
    "ANALYZE_TASK_NAME",
    "CLEANUP_TASK_NAME",
    "COMMIT_TASK_NAME",
    "REVIEW_RESOLUTION_TASK_NAME",
    "analyze_import_session",
    "cleanup_expired_raw_data",
    "commit_import_session",
    "get_csv_import_model_preferences_repository",
    "resolve_review_selection",
]
