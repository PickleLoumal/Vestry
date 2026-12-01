"""Runtime-independent CSV import workflows.

The web service selects how these coroutines are scheduled (Celery on the
server, the application event loop on desktop).  The actual analysis and
commit behavior lives here so both runtimes execute the same code path.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

import structlog

from vestry.application.services.transaction_write import LedgerTransactionModule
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
from vestry.imports.contracts import (
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
    CsvReviewResolutionItem,
    CsvReviewResolutionUpdate,
)
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
    CsvReviewResolutionLeaseConflict,
)
from vestry.imports.parser import CsvImportParseError
from vestry.imports.recurring import (
    create_csv_recurring_proposals,
    create_default_recurring_proposal_handlers,
    recurring_candidate_row_groups_from_mapping,
    recurring_candidate_row_numbers,
)
from vestry.imports.review_resolution_events import (
    CsvReviewResolutionEventBus,
    CsvReviewResolutionTransportError,
    get_csv_review_resolution_event_bus,
)
from vestry.imports.review_resolver import (
    ConfiguredCsvResolutionRuntime,
    ReviewResolutionCapacityError,
    resolve_selected_review_rows,
)
from vestry.imports.store import CsvImportStore, PostgresCsvImportStore
from vestry.infrastructure.ai_usage import ai_usage_scope, summarize_ai_usage_for_run
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.market.tools import MarketDataProvider
from vestry.runtime.model_routing import (
    ModelPreferencesRepository,
    load_user_model_preferences,
    preferences_scope,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)

logger = structlog.get_logger(__name__)

_REVIEW_RESOLUTION_HEARTBEAT_SECONDS = 30.0


def _log_workflow_failure(event: str, exc: Exception, **details: str) -> None:
    if isinstance(
        exc,
        (
            CsvImportParseError,
            CsvImportNotFoundError,
            CsvImportStateError,
            CsvImportVersionConflictError,
            ReviewResolutionCapacityError,
        ),
    ):
        logger.warning(event, **details)
    else:
        logger.exception(event, **details)


async def _await_with_review_resolution_heartbeat[T](
    *,
    store: CsvImportStore,
    run_id: UUID,
    owner_user_id: str,
    lease_owner: str,
    session_id: UUID,
    event_bus: CsvReviewResolutionEventBus,
    operation: Awaitable[T],
) -> T:
    """Keep one provider stream's lease alive and fail it on lease loss."""

    async def maintain_lease() -> None:
        while True:
            await asyncio.sleep(_REVIEW_RESOLUTION_HEARTBEAT_SECONDS)
            lease_expires_at = await store.heartbeat_review_resolution_run(
                run_id=run_id,
                owner_user_id=owner_user_id,
                lease_owner=lease_owner,
            )
            await event_bus.publish_lease_signal(
                run_id=run_id,
                session_id=session_id,
                lease_expires_at=lease_expires_at,
            )

    operation_task = asyncio.create_task(operation)
    heartbeat_task = asyncio.create_task(maintain_lease())
    try:
        done, _pending = await asyncio.wait(
            {operation_task, heartbeat_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if heartbeat_task in done:
            heartbeat_error = heartbeat_task.exception()
            if heartbeat_error is not None:
                raise heartbeat_error
            raise RuntimeError("CSV review resolution heartbeat stopped unexpectedly")
        return await operation_task
    finally:
        for task in (operation_task, heartbeat_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(operation_task, heartbeat_task, return_exceptions=True)


def _review_resolution_dependency_row_numbers(
    rows: Sequence[CsvImportRow],
    mapping: Mapping[str, Any],
) -> set[int]:
    """Return linked evidence rows without broadening the authorized selection."""

    selected = {row.row_number for row in rows}
    dependencies: set[int] = set()
    for row in rows:
        relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
        for value in relationship.get("related_row_numbers", ()):
            if isinstance(value, int) and value > 0:
                dependencies.add(value)
        for match in (row.duplicate or {}).get("matches", ()):
            identifier = str(match.get("transaction_id") or "")
            number = identifier.removeprefix("csv-row:")
            if identifier.startswith("csv-row:") and number.isdigit():
                dependencies.add(int(number))
    for group in recurring_candidate_row_groups_from_mapping(mapping):
        if selected.intersection(group):
            dependencies.update(group)
    return dependencies - selected


async def finalize_csv_import_post_commit(
    *,
    market_data_provider: MarketDataProvider,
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
                handlers=create_default_recurring_proposal_handlers(
                    market_data_provider=market_data_provider
                ),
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
    # A failed state write propagates to the desktop task guard or Celery.
    with ledger_owner_scope(owner_user_id):
        session = await store.mark_failed(
            session_id=UUID(session_id),
            owner_user_id=owner_user_id,
            version=version,
            operation=operation,
            error=message,
        )
    log_event = (
        "csv_import_parse_failed"
        if isinstance(error, CsvImportParseError)
        else f"csv_import_{operation}_failed"
    )
    _log_workflow_failure(log_event, error, session_id=session_id, error=message)
    return {
        "session_id": session_id,
        "status": session.status.value,
        "error": message,
    }


async def run_csv_import_analysis(
    *,
    market_data_provider: MarketDataProvider,
    model_preferences_repository: ModelPreferencesRepository,
    session_id: str,
    version: int,
    owner_user_id: str,
) -> dict[str, object]:
    """Analyze one durable import session without assuming a task runtime."""

    store = PostgresCsvImportStore()
    # The csv_import model slot must honor the owner's settings-page choice
    # in every runtime (in-process task or Celery worker).
    try:
        model_preferences = await load_user_model_preferences(
            model_preferences_repository,
            actor=owner_user_id,
        )
        provider_credentials = await load_actor_provider_credentials(owner_user_id)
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
                historical_fx_rate_provider=lambda owner, ledger, requests: (
                    load_csv_import_historical_fx_rates(
                        owner,
                        ledger,
                        requests,
                        market_data_provider=market_data_provider,
                    )
                ),
            ).analyze_import(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                version=version,
            )
    except Exception as exc:
        return await _persist_workflow_failure(
            store=store,
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="analysis",
            error=exc,
        )
    return {
        "session_id": session_id,
        "status": session.status.value,
        "version": session.version,
    }


async def run_csv_review_resolution(
    *,
    model_preferences_repository: ModelPreferencesRepository,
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
    delivery_lease_owner = str(uuid4())
    try:
        model_preferences = await load_user_model_preferences(
            model_preferences_repository,
            actor=owner_user_id,
        )
        provider_credentials = await load_actor_provider_credentials(owner_user_id)
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
            ledger_owner_scope(owner_user_id),
        ):
            run = await store.mark_review_resolution_working(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                lease_owner=delivery_lease_owner,
            )
            if run.lease_expires_at is None:
                raise CsvReviewResolutionTransportError(
                    "Review resolution lease is missing its expiry"
                )
            await event_bus.publish_lease_signal(
                run_id=run.id,
                session_id=run.session_id,
                lease_expires_at=run.lease_expires_at,
            )
            session = await store.get_session(
                session_id=parsed_session_id,
                owner_user_id=owner_user_id,
            )
            if session is None:
                raise CsvImportNotFoundError(parsed_session_id)
            if session.version != run.base_session_version:
                raise CsvImportStateError(
                    "The selected reviews changed before AI started. Select them again."
                )
            rows = await store.get_rows_by_ids(
                session_id=parsed_session_id,
                owner_user_id=owner_user_id,
                row_ids=set(run.selected_row_ids),
            )
            dependency_numbers = _review_resolution_dependency_row_numbers(
                rows,
                session.mapping,
            )
            dependencies_by_number = (
                await store.get_rows_by_numbers(
                    session_id=parsed_session_id,
                    owner_user_id=owner_user_id,
                    row_numbers=dependency_numbers,
                )
                if dependency_numbers
                else {}
            )
            context = await load_csv_import_analysis_context(
                owner_user_id,
                session.ledger_id,
            )
            resolver = ConfiguredCsvResolutionRuntime(
                provider=run.provider,
                model=run.model,
                mode=run.provider_mode,
            )
            first_row_resolution_ms: int | None = None
            resolved_row_ids: set[UUID] = set()

            async def record_resolution_result(
                *,
                affected_row_ids: tuple[UUID, ...],
                items: tuple[CsvReviewResolutionItem, ...],
                row_statuses: dict[str, str],
            ) -> None:
                nonlocal first_row_resolution_ms
                update = await store.record_review_resolution_result(
                    run_id=parsed_run_id,
                    owner_user_id=owner_user_id,
                    affected_row_ids=affected_row_ids,
                    items=items,
                    row_statuses=row_statuses,
                )
                resolved_row_ids.update(update.affected_row_ids)
                if first_row_resolution_ms is None:
                    first_row_resolution_ms = int(
                        (time.perf_counter() - workflow_started_at) * 1000
                    )
                try:
                    published = await event_bus.publish_resolution_result(update)
                except CsvReviewResolutionTransportError as exc:
                    logger.warning(
                        "csv_review_resolution_transport_failed",
                        run_id=run_id,
                        session_id=session_id,
                        affected_row_ids=[
                            str(value) for value in update.affected_row_ids
                        ],
                        persisted_at=update.persisted_at.isoformat(),
                        error=str(exc),
                    )
                    raise CsvReviewResolutionTransportError(
                        "CSV review result was persisted but could not be delivered"
                    ) from exc
                logger.info(
                    "csv_review_resolution_result_published",
                    run_id=run_id,
                    session_id=session_id,
                    affected_row_ids=[str(value) for value in update.affected_row_ids],
                    persisted_at=update.persisted_at.isoformat(),
                    published_at=published["published_at"],
                )

            try:
                with ai_usage_scope(
                    user_id=owner_user_id,
                    scenario="csv_import",
                    run_id=run_id,
                    session_id=session_id,
                ):
                    resolution = await _await_with_review_resolution_heartbeat(
                        store=store,
                        run_id=parsed_run_id,
                        owner_user_id=owner_user_id,
                        lease_owner=delivery_lease_owner,
                        session_id=parsed_session_id,
                        event_bus=event_bus,
                        operation=resolve_selected_review_rows(
                            run_id=parsed_run_id,
                            session_id=parsed_session_id,
                            session_version=session.version,
                            rows=rows,
                            context=context,
                            runtime=resolver,
                            account_matches=session.account_matches,
                            category_matches=session.category_matches,
                            mapping=session.mapping,
                            dependency_rows=tuple(dependencies_by_number.values()),
                            on_resolution_result=record_resolution_result,
                        ),
                    )
                    row_statuses = resolution.row_statuses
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
                row_statuses=row_statuses,
                token_usage=token_usage,
                trajectory=resolution.trajectory,
            )
    except CsvReviewResolutionLeaseConflict:
        logger.info(
            "csv_review_resolution_duplicate_delivery_ignored",
            run_id=run_id,
            session_id=session_id,
            delivery_lease_owner=delivery_lease_owner,
        )
        return {
            "run_id": run_id,
            "session_id": session_id,
            "status": "duplicate_delivery_ignored",
        }
    except Exception as exc:
        message = str(exc).strip() or type(exc).__name__
        transport_failure = isinstance(exc, CsvReviewResolutionTransportError)
        with ledger_owner_scope(owner_user_id):
            failed = await store.fail_review_resolution_run(
                run_id=parsed_run_id,
                owner_user_id=owner_user_id,
                error=message,
                failure_stage=("transport_failed" if transport_failure else "failed"),
            )

        def failure_result() -> CsvReviewResolutionUpdate:
            failure_update = CsvReviewResolutionUpdate(
                run_id=failed.id,
                session_id=failed.session_id,
                affected_row_ids=failed.selected_row_ids,
                items=failed.items,
                row_statuses={
                    str(row_id): failed.row_statuses[str(row_id)]
                    for row_id in failed.selected_row_ids
                },
                resolution_status_counts=failed.resolution_status_counts,
                provider=failed.provider,
                model=failed.model,
                persisted_at=failed.updated_at,
            )
            return failure_update

        failure_update = failure_result()
        if transport_failure:
            try:
                await event_bus.publish_resolution_result(failure_update)
            except CsvReviewResolutionTransportError as retry_exc:
                logger.warning(
                    "csv_review_resolution_terminal_retry_failed",
                    run_id=run_id,
                    session_id=session_id,
                    error=str(retry_exc),
                )
        else:
            try:
                await event_bus.publish_resolution_result(failure_update)
            except CsvReviewResolutionTransportError as publish_exc:
                delivery_error = (
                    f"{message}; failure result delivery failed: {publish_exc}"
                )
                with ledger_owner_scope(owner_user_id):
                    failed = await store.fail_review_resolution_run(
                        run_id=parsed_run_id,
                        owner_user_id=owner_user_id,
                        error=delivery_error,
                        failure_stage="transport_failed",
                    )
                message = delivery_error
                try:
                    await event_bus.publish_resolution_result(failure_result())
                except CsvReviewResolutionTransportError as retry_exc:
                    logger.error(
                        "csv_review_resolution_terminal_retry_failed",
                        run_id=run_id,
                        session_id=session_id,
                        error=str(retry_exc),
                    )
        _log_workflow_failure(
            "csv_review_resolution_failed",
            exc,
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
    market_data_provider: MarketDataProvider,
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
                transaction_writer=LedgerTransactionModule(
                    market_data_provider=market_data_provider,
                    owner_user_id=owner_user_id,
                ),
            ).commit_import(
                session_id=UUID(session_id),
                owner_user_id=owner_user_id,
                version=version,
                idempotency_key=idempotency_key,
            )
    except Exception as exc:
        return await _persist_workflow_failure(
            store=store,
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="commit",
            error=exc,
        )
    if session.status is not CsvImportStatus.COMMITTED:
        return {
            "session_id": session_id,
            "status": session.status.value,
            "version": session.version,
            "committed": int(session.counts.get("committed", 0)),
            "proposal_groups": 0,
        }

    session, proposal_group_count = await finalize_csv_import_post_commit(
        market_data_provider=market_data_provider,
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
