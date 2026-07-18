"""Runtime-independent CSV import workflows.

The web service selects how these coroutines are scheduled (Celery on the
server, the application event loop on desktop).  The actual analysis and
commit behavior lives here so both runtimes execute the same code path.
"""

from __future__ import annotations

from uuid import UUID

import structlog

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.imports.ai_runtime import (
    analyze_csv_semantics_with_configured_ai,
    analyze_csv_with_configured_ai,
)
from vestry.imports.analysis import CsvImportAnalysisService
from vestry.imports.commit import CsvImportCommitService
from vestry.imports.context import (
    load_csv_import_analysis_context,
    load_csv_import_historical_fx_rates,
)
from vestry.imports.contracts import CsvImportStatus
from vestry.imports.parser import CsvImportParseError
from vestry.imports.recurring import (
    create_csv_recurring_proposals,
    create_default_recurring_proposal_handlers,
    recurring_candidate_row_numbers,
)
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.model_routing import (
    load_actor_model_preferences,
    preferences_scope,
)

logger = structlog.get_logger(__name__)


async def _persist_workflow_failure(
    *,
    store: PostgresCsvImportStore,
    session_id: str,
    version: int,
    owner_user_id: str,
    operation: str,
    error: Exception,
) -> dict[str, object]:
    """Make an accepted worker job durably retryable after any runtime failure."""

    message = str(error).strip() or type(error).__name__
    try:
        with ledger_owner_scope(owner_user_id):
            session = await store.mark_failed(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                version=version,
                operation=operation,
                error=message,
            )
    except Exception:
        # Let the task runtime retry when even the compensating database write
        # is unavailable. Silently returning here would recreate a stuck job.
        logger.exception(
            "csv_import_failure_state_write_failed",
            session_id=session_id,
        )
        raise
    return {
        "session_id": session_id,
        "status": session.status.value,
        "error": message,
    }


async def run_csv_import_analysis(
    *,
    session_id: str,
    version: int,
    owner_user_id: str,
) -> dict[str, object]:
    """Analyze one durable import session without assuming a task runtime."""

    store = PostgresCsvImportStore()
    # The csv_import model slot must honor the owner's settings-page choice
    # in every runtime (in-process task or Celery worker).
    model_preferences = await load_actor_model_preferences(owner_user_id)
    try:
        with preferences_scope(model_preferences), ledger_owner_scope(owner_user_id):
            session = await CsvImportAnalysisService(
                store=store,
                context_provider=load_csv_import_analysis_context,
                ai_mapping_analyzer=analyze_csv_with_configured_ai,
                semantic_analyzer=analyze_csv_semantics_with_configured_ai,
                historical_fx_rate_provider=load_csv_import_historical_fx_rates,
            ).analyze_import(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                version=version,
            )
    except Exception as exc:
        result = await _persist_workflow_failure(
            store=store,
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="analysis",
            error=exc,
        )
        log_event = (
            "csv_import_parse_failed"
            if isinstance(exc, CsvImportParseError)
            else "csv_import_analysis_failed"
        )
        logger.warning(log_event, session_id=session_id, error=str(exc))
        return result
    return {
        "session_id": session_id,
        "status": session.status.value,
        "version": session.version,
    }


async def run_csv_import_commit(
    *,
    session_id: str,
    version: int,
    owner_user_id: str,
    idempotency_key: str,
) -> dict[str, object]:
    """Commit one durable import session without assuming a task runtime."""

    store = PostgresCsvImportStore()
    proposal_group_count = 0
    try:
        with ledger_owner_scope(owner_user_id):
            session = await CsvImportCommitService(
                store=store,
                transaction_writer=TransactionWriteService(
                    owner_user_id=owner_user_id,
                ),
            ).commit_import(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                version=version,
                idempotency_key=idempotency_key,
            )
    except Exception as exc:
        result = await _persist_workflow_failure(
            store=store,
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="commit",
            error=exc,
        )
        logger.warning(
            "csv_import_commit_failed",
            session_id=session_id,
            error=str(exc),
        )
        return result
    if session.status is not CsvImportStatus.COMMITTED:
        return {
            "session_id": session_id,
            "status": session.status.value,
            "version": session.version,
            "committed": int(session.counts.get("committed", 0)),
            "proposal_groups": 0,
        }

    try:
        with ledger_owner_scope(owner_user_id):
            row_numbers = recurring_candidate_row_numbers(session)
            rows = await store.get_rows_by_numbers(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                row_numbers=row_numbers,
            )
            proposal_result = await create_csv_recurring_proposals(
                session=session,
                rows_by_number=rows,
                handlers=create_default_recurring_proposal_handlers(),
            )
            if proposal_result.proposal_groups or proposal_result.warnings:
                session = await store.record_post_commit_proposals(
                    session_id=UUID(session_id),
                    owner_user_id=owner_user_id,
                    proposal_groups=list(proposal_result.proposal_groups),
                    warnings=list(proposal_result.warnings),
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


__all__ = ["run_csv_import_analysis", "run_csv_import_commit"]
