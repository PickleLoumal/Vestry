"""Runtime-independent CSV import workflows.

The web service selects how these coroutines are scheduled (Celery on the
server, the application event loop on desktop).  The actual analysis and
commit behavior lives here so both runtimes execute the same code path.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from vestry.imports.contracts import CsvImportSession, CsvImportStatus
from vestry.imports.parser import CsvImportParseError
from vestry.imports.recurring import (
    create_csv_recurring_proposals,
    create_default_recurring_proposal_handlers,
    recurring_candidate_row_numbers,
)
from vestry.imports.review_resolver import (
    ConfiguredCsvReviewResolutionLLM,
    resolve_selected_review_rows,
)
from vestry.imports.store import CsvImportStore, PostgresCsvImportStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.model_routing import (
    load_actor_model_preferences,
    preferences_scope,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)

logger = structlog.get_logger(__name__)
_local_csv_review_resolver_capacity = asyncio.Semaphore(1)


@asynccontextmanager
async def _csv_review_resolver_capacity(
    *,
    provider: str,
    model: str,
) -> AsyncIterator[None]:
    """Serialize resolver calls across workers, with a local-runtime fallback."""

    from vestry.config import settings

    redis_client = None
    redis_lock = None
    try:
        from redis.asyncio import Redis

        redis_client = Redis.from_url(
            settings.celery_broker_url,
            socket_connect_timeout=1,
            socket_timeout=2,
        )
        redis_lock = redis_client.lock(
            f"vestry:csv-review-resolver:{provider}:{model}",
            # One user run can contain five bounded calls for 500 rows.
            # Keep the distributed lease alive for the full sequential run.
            timeout=3600,
            blocking_timeout=3600,
        )
        if not await redis_lock.acquire():
            raise TimeoutError("AI resolver capacity is busy; try a smaller selection")
    except Exception as exc:
        if isinstance(exc, TimeoutError):
            if redis_client is not None:
                await redis_client.aclose()
            raise
        logger.info(
            "csv_review_resolver_redis_capacity_unavailable",
            error=str(exc),
        )
        redis_lock = None
        async with _local_csv_review_resolver_capacity:
            yield
        if redis_client is not None:
            await redis_client.aclose()
        return
    try:
        yield
    finally:
        if redis_lock is not None:
            try:
                await redis_lock.release()
            except Exception:
                logger.warning("csv_review_resolver_capacity_release_failed")
        if redis_client is not None:
            await redis_client.aclose()


async def finalize_csv_import_post_commit(
    *,
    store: CsvImportStore,
    session: CsvImportSession,
    session_id: UUID,
    owner_user_id: str,
) -> tuple[CsvImportSession, int]:
    """Run post-ledger follow-ups for normal and recovered commits."""

    mapping = getattr(session, "mapping", {})
    existing_groups = mapping.get("proposal_groups")
    if isinstance(existing_groups, list):
        return session, len(existing_groups)
    proposal_group_count = 0
    try:
        with ledger_owner_scope(owner_user_id):
            row_numbers = recurring_candidate_row_numbers(session)
            rows = await store.get_rows_by_numbers(
                session_id=session_id,
                owner_user_id=owner_user_id,
                row_numbers=row_numbers,
            )
            proposal_result = await create_csv_recurring_proposals(
                session=session,
                rows_by_number=rows,
                handlers=create_default_recurring_proposal_handlers(),
            )
            # Persist the completion marker even when every confirmed
            # subscription was created directly and no repair card is needed.
            session = await store.record_post_commit_proposals(
                session_id=session_id,
                owner_user_id=owner_user_id,
                proposal_groups=list(proposal_result.proposal_groups),
                warnings=list(proposal_result.warnings),
            )
            proposal_group_count = len(proposal_result.proposal_groups)
    except Exception as exc:
        # Transactions are already committed. Follow-up review cards must not
        # roll back or mislabel the import, including crash recovery.
        logger.warning(
            "csv_import_recurring_proposals_failed",
            session_id=str(session_id),
            error=str(exc),
        )
        try:
            session = await store.record_post_commit_proposals(
                session_id=session_id,
                owner_user_id=owner_user_id,
                proposal_groups=[],
                warnings=[
                    "Recurring transactions were detected, but their review cards "
                    "could not be prepared."
                ],
            )
        except Exception:
            logger.exception(
                "csv_import_recurring_proposal_warning_failed",
                session_id=str(session_id),
            )
    return session, proposal_group_count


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
    provider_credentials = await load_actor_provider_credentials(owner_user_id)
    try:
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
            ledger_owner_scope(owner_user_id),
        ):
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


async def run_csv_review_resolution(
    *,
    run_id: str,
    session_id: str,
    owner_user_id: str,
) -> dict[str, object]:
    """Resolve exactly one user selection without mutating staged rows."""

    store = PostgresCsvImportStore()
    parsed_run_id = UUID(run_id)
    parsed_session_id = UUID(session_id)
    model_preferences = await load_actor_model_preferences(owner_user_id)
    provider_credentials = await load_actor_provider_credentials(owner_user_id)
    try:
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
            ledger_owner_scope(owner_user_id),
        ):
            run = await store.mark_review_resolution_working(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
            )
            session = await store.get_session(
                session_id=parsed_session_id,
                owner_user_id=owner_user_id,
            )
            if session is None:
                raise KeyError(parsed_session_id)
            if session.version != run.base_session_version:
                raise ValueError(
                    "The selected reviews changed before AI started. Select them again."
                )
            rows = await store.get_rows_by_ids(
                session_id=parsed_session_id,
                owner_user_id=owner_user_id,
                row_ids=set(run.selected_row_ids),
            )
            context = await load_csv_import_analysis_context(
                owner_user_id,
                session.ledger_id,
            )
            resolver = ConfiguredCsvReviewResolutionLLM()
            async with _csv_review_resolver_capacity(
                provider=resolver.provider,
                model=resolver.model,
            ):
                items, row_statuses = await resolve_selected_review_rows(
                    run_id=parsed_run_id,
                    session_id=parsed_session_id,
                    rows=rows,
                    context=context,
                    llm=resolver,
                    account_matches=session.account_matches,
                    category_matches=session.category_matches,
                    mapping=session.mapping,
                )
            completed = await store.complete_review_resolution_run(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                items=items,
                row_statuses=row_statuses,
                provider=resolver.provider,
                model=resolver.model,
                token_usage={},
            )
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        with ledger_owner_scope(owner_user_id):
            failed = await store.fail_review_resolution_run(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                error=message,
            )
        logger.warning(
            "csv_review_resolution_failed",
            run_id=run_id,
            session_id=session_id,
            error=message,
        )
        return {
            "run_id": run_id,
            "session_id": session_id,
            "status": failed.status.value,
            "error": message,
        }
    return {
        "run_id": run_id,
        "session_id": session_id,
        "status": completed.status.value,
        "resolved": sum(item.status.value == "resolved" for item in completed.items),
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

    session, proposal_group_count = await finalize_csv_import_post_commit(
        store=store,
        session=session,
        session_id=UUID(session_id),
        owner_user_id=owner_user_id,
    )
    return {
        "session_id": session_id,
        "status": session.status.value,
        "version": session.version,
        "committed": int(session.counts.get("committed", 0)),
        "proposal_groups": proposal_group_count,
    }


__all__ = [
    "finalize_csv_import_post_commit",
    "run_csv_import_analysis",
    "run_csv_import_commit",
    "run_csv_review_resolution",
]
