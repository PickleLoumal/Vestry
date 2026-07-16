"""Celery tasks for durable CSV import workflows."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from uuid import UUID

from celery.utils.log import get_task_logger

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.imports.ai_runtime import (
    analyze_csv_semantics_with_configured_ai,
    analyze_csv_with_configured_ai,
)
from vestry.imports.analysis import CsvImportAnalysisService
from vestry.imports.celery_app import celery_app
from vestry.imports.commit import CsvImportCommitService
from vestry.imports.context import load_csv_import_analysis_context
from vestry.imports.parser import CsvImportParseError
from vestry.imports.recurring import (
    create_csv_recurring_proposals,
    create_default_recurring_proposal_handlers,
    recurring_candidate_row_numbers,
)
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.tenancy import ledger_owner_scope

logger = get_task_logger(__name__)

ANALYZE_TASK_NAME = "vestry.imports.tasks.analyze_import_session"
COMMIT_TASK_NAME = "vestry.imports.tasks.commit_import_session"
CLEANUP_TASK_NAME = "vestry.imports.tasks.cleanup_expired_raw_data"

_worker_loop: asyncio.AbstractEventLoop | None = None
_worker_loop_pid: int | None = None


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
    store = PostgresCsvImportStore()
    try:
        with ledger_owner_scope(owner_user_id):
            session = _run_async(
                CsvImportAnalysisService(
                    store=store,
                    context_provider=load_csv_import_analysis_context,
                    ai_mapping_analyzer=analyze_csv_with_configured_ai,
                    semantic_analyzer=analyze_csv_semantics_with_configured_ai,
                ).analyze_import(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    version=version,
                )
            )
    except CsvImportParseError as exc:
        with ledger_owner_scope(owner_user_id):
            _run_async(
                store.mark_failed(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    version=version,
                    error=str(exc),
                )
            )
        logger.warning("csv_import_parse_failed", session_id=session_id, error=str(exc))
        return {"session_id": session_id, "status": "failed", "error": str(exc)}
    return {
        "session_id": session_id,
        "status": session.status.value,
        "version": session.version,
    }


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
    store = PostgresCsvImportStore()
    proposal_group_count = 0
    try:
        with ledger_owner_scope(owner_user_id):
            session = _run_async(
                CsvImportCommitService(
                    store=store,
                    transaction_writer=TransactionWriteService(
                        owner_user_id=owner_user_id,
                        profile_user_id=owner_user_id,
                    ),
                ).commit_import(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    idempotency_key=idempotency_key,
                )
            )
    except (ValueError, KeyError) as exc:
        with ledger_owner_scope(owner_user_id):
            _run_async(
                store.mark_failed(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    version=version,
                    error=str(exc),
                )
            )
        logger.warning(
            "csv_import_commit_failed", session_id=session_id, error=str(exc)
        )
        return {"session_id": session_id, "status": "failed", "error": str(exc)}
    try:
        with ledger_owner_scope(owner_user_id):
            row_numbers = recurring_candidate_row_numbers(session)
            rows = _run_async(
                store.get_rows_by_numbers(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    row_numbers=row_numbers,
                )
            )
            proposal_result = _run_async(
                create_csv_recurring_proposals(
                    session=session,
                    rows_by_number=rows,
                    handlers=create_default_recurring_proposal_handlers(),
                )
            )
            if proposal_result.proposal_groups or proposal_result.warnings:
                session = _run_async(
                    store.record_post_commit_proposals(
                        session_id=UUID(session_id),
                        owner_user_id=owner_user_id,
                        proposal_groups=list(proposal_result.proposal_groups),
                        warnings=list(proposal_result.warnings),
                    )
                )
            proposal_group_count = len(proposal_result.proposal_groups)
    except Exception as exc:
        # Transactions are already committed atomically. Recurring proposals are
        # follow-up review cards and must never roll back or mislabel that import.
        logger.warning(
            "csv_import_recurring_proposals_failed",
            session_id=session_id,
            error=str(exc),
        )
    return {
        "session_id": session_id,
        "status": session.status.value,
        "version": session.version,
        "committed": int(session.counts.get("committed", 0)),
        "proposal_groups": proposal_group_count,
    }


@celery_app.task(name=CLEANUP_TASK_NAME)
def cleanup_expired_raw_data() -> dict:
    deleted = _run_async(
        PostgresCsvImportStore().purge_expired_raw_data(now=datetime.now(timezone.utc))
    )
    return {"deleted": deleted}


__all__ = [
    "ANALYZE_TASK_NAME",
    "CLEANUP_TASK_NAME",
    "COMMIT_TASK_NAME",
    "analyze_import_session",
    "cleanup_expired_raw_data",
    "commit_import_session",
]
