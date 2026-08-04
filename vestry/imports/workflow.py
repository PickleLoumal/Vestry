"""Runtime-independent CSV import workflows.

The web service selects how these coroutines are scheduled (Celery on the
server, the application event loop on desktop).  The actual analysis and
commit behavior lives here so both runtimes execute the same code path.
"""

from __future__ import annotations

import asyncio
import time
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
from vestry.imports.review_resolution_events import (
    get_csv_review_resolution_event_bus,
)
from vestry.imports.review_resolver import (
    ConfiguredCsvResolutionRuntime,
    resolve_selected_review_rows,
)
from vestry.imports.store import CsvImportStore, PostgresCsvImportStore
from vestry.infrastructure.ai_usage import ai_usage_scope, summarize_ai_usage_for_run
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
_local_csv_review_resolver_capacities: dict[str, asyncio.Semaphore] = {}


class _CsvReviewResolverCapacityBusy(TimeoutError):
    pass


@asynccontextmanager
async def _csv_review_resolver_capacity(
    *,
    provider: str,
    model: str,
) -> AsyncIterator[None]:
    """Bound concurrent resolver runs in the active desktop or server runtime."""

    from vestry.config import settings

    redis_client = None
    redis_lock = None
    capacity = settings.csv_review_resolution_global_concurrency
    capacity_key = f"{provider}:{model}"
    local_capacity = _local_csv_review_resolver_capacities.setdefault(
        capacity_key,
        asyncio.Semaphore(capacity),
    )
    if settings.is_local_app_runtime:
        async with local_capacity:
            yield
        return
    try:
        from redis.asyncio import Redis

        redis_client = Redis.from_url(
            settings.celery_broker_url,
            socket_connect_timeout=1,
            socket_timeout=2,
        )
        deadline = time.monotonic() + 600
        while redis_lock is None and time.monotonic() < deadline:
            for slot in range(capacity):
                candidate = redis_client.lock(
                    f"vestry:csv-review-resolver:{provider}:{model}:{slot}",
                    timeout=3600,
                )
                if await candidate.acquire(blocking=False):
                    redis_lock = candidate
                    break
            if redis_lock is None:
                await asyncio.sleep(0.25)
        if redis_lock is None:
            raise _CsvReviewResolverCapacityBusy(
                "AI resolver capacity is busy; try a smaller selection"
            )
    except Exception:
        if redis_client is not None:
            await redis_client.aclose()
        raise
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
    event_bus = get_csv_review_resolution_event_bus()
    workflow_started_at = time.perf_counter()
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
            resolver = ConfiguredCsvResolutionRuntime()
            first_row_resolution_ms: int | None = None
            resolved_row_ids: set[UUID] = set()

            async def record_row_resolution(row_id, items, status):
                nonlocal first_row_resolution_ms
                await store.record_review_resolution_row(
                    run_id=parsed_run_id,
                    owner_user_id=owner_user_id,
                    row_id=row_id,
                    items=items,
                    status=status,
                )
                resolved_row_ids.add(row_id)
                if first_row_resolution_ms is None:
                    first_row_resolution_ms = int(
                        (time.perf_counter() - workflow_started_at) * 1000
                    )
                try:
                    await event_bus.publish_row(
                        run_id=parsed_run_id,
                        session_id=parsed_session_id,
                        row_id=row_id,
                        status=status,
                        items=items,
                    )
                except Exception as exc:
                    # The database row is the durable projection. A transient
                    # delivery failure must not turn a valid model result into
                    # a failed resolution run; reconnect/heartbeat rehydrates it.
                    logger.warning(
                        "csv_review_resolution_row_publish_failed",
                        run_id=run_id,
                        session_id=session_id,
                        row_id=str(row_id),
                        error=type(exc).__name__,
                    )

            try:
                with ai_usage_scope(
                    user_id=owner_user_id,
                    scenario="csv_import",
                    run_id=run_id,
                    session_id=session_id,
                ):
                    async with _csv_review_resolver_capacity(
                        provider=resolver.provider,
                        model=resolver.model,
                    ):
                        resolution = await resolve_selected_review_rows(
                            run_id=parsed_run_id,
                            session_id=parsed_session_id,
                            rows=rows,
                            context=context,
                            runtime=resolver,
                            account_matches=session.account_matches,
                            category_matches=session.category_matches,
                            mapping=session.mapping,
                            on_row_resolution=record_row_resolution,
                        )
                        items, row_statuses = resolution
            finally:
                await resolver.close()
            token_usage = await summarize_ai_usage_for_run(
                user_id=owner_user_id,
                run_id=run_id,
                session_id=session_id,
            )
            token_usage["workflow_duration_ms"] = int(
                (time.perf_counter() - workflow_started_at) * 1000
            )
            token_usage["resolved_rows"] = len(resolved_row_ids)
            if first_row_resolution_ms is not None:
                token_usage["first_row_resolution_ms"] = first_row_resolution_ms
            completed = await store.complete_review_resolution_run(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                items=items,
                row_statuses=row_statuses,
                provider=resolver.provider,
                model=resolver.model,
                token_usage=token_usage,
                trajectory=resolution.trajectory,
                prompt_version=resolution.prompt_version,
            )
            try:
                await event_bus.publish_terminal(
                    run_id=parsed_run_id,
                    session_id=parsed_session_id,
                    status="ready",
                )
            except Exception as exc:
                logger.warning(
                    "csv_review_resolution_terminal_publish_failed",
                    run_id=run_id,
                    session_id=session_id,
                    status="ready",
                    error=type(exc).__name__,
                )
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        with ledger_owner_scope(owner_user_id):
            failed = await store.fail_review_resolution_run(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                error=message,
            )
            try:
                await event_bus.publish_terminal(
                    run_id=parsed_run_id,
                    session_id=parsed_session_id,
                    status="failed",
                )
            except Exception:
                logger.warning(
                    "csv_review_resolution_terminal_publish_failed",
                    run_id=run_id,
                    session_id=session_id,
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
    logger.info(
        "csv_review_resolution_completed",
        run_id=run_id,
        session_id=session_id,
        provider=completed.provider,
        model=completed.model,
        token_usage=completed.token_usage,
    )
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
