"""Runtime-specific dispatch boundary for CSV import workflows."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog

from vestry.config import Settings, settings
from vestry.imports.contracts import CsvImportTaskDispatcher
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.market.tools import MarketDataProvider
from vestry.runtime.model_routing import ModelPreferencesRepository

if TYPE_CHECKING:
    from celery import Celery

ANALYZE_IMPORT_TASK = "vestry.imports.tasks.analyze_import_session"
COMMIT_IMPORT_TASK = "vestry.imports.tasks.commit_import_session"
REVIEW_RESOLUTION_TASK = "vestry.imports.tasks.resolve_review_selection"

logger = structlog.get_logger(__name__)


class CeleryCsvImportTaskDispatcher:
    def __init__(self, app: Celery | None = None) -> None:
        if not app:
            from vestry.imports.celery_app import celery_app

            app = celery_app
        self._app = app

    async def prepare(self) -> None:
        return None

    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str:
        result = self._app.send_task(
            ANALYZE_IMPORT_TASK,
            kwargs={
                "session_id": session_id,
                "version": version,
                "owner_user_id": owner_user_id,
            },
            queue="csv_import",
        )
        return str(result.id)

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        result = self._app.send_task(
            COMMIT_IMPORT_TASK,
            kwargs={
                "session_id": session_id,
                "version": version,
                "owner_user_id": owner_user_id,
                "idempotency_key": idempotency_key,
            },
            queue="csv_import",
        )
        return str(result.id)

    async def enqueue_review_resolution(
        self,
        run_id: str,
        session_id: str,
        owner_user_id: str,
        task_id: str,
    ) -> str:
        result = self._app.send_task(
            REVIEW_RESOLUTION_TASK,
            kwargs={
                "run_id": run_id,
                "session_id": session_id,
                "owner_user_id": owner_user_id,
            },
            queue="csv_import",
            task_id=task_id,
        )
        return str(result.id)


class LocalCsvImportTaskDispatcher:
    """Schedule durable CSV workflows inside the desktop sidecar event loop."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        model_preferences_repository: ModelPreferencesRepository,
        recovery_store: PostgresCsvImportStore | None = None,
    ) -> None:
        self._market_data_provider = market_data_provider
        self._model_preferences_repository = model_preferences_repository
        self._tasks: set[asyncio.Task[None]] = set()
        self._recovery_store = recovery_store or PostgresCsvImportStore()
        self._recovery_lock = asyncio.Lock()
        self._recovery_complete = False

    async def prepare(self) -> None:
        if self._recovery_complete:
            return
        async with self._recovery_lock:
            if self._recovery_complete:
                return
            # A fresh desktop sidecar cannot have inherited any task from the
            # previous process. Recover every old in-process claim immediately.
            await self._recovery_store.fail_stale_in_progress(
                stale_before=datetime.now(UTC)
            )
            self._recovery_complete = True

    async def _run_guarded(
        self,
        workflow: Awaitable[dict[str, object]],
        *,
        task_id: str,
        session_id: str,
        version: int,
        owner_user_id: str,
        operation: str,
        review_run_id: str | None = None,
    ) -> None:
        try:
            await workflow
        except asyncio.CancelledError:
            logger.warning(
                "local_csv_import_task_cancelled",
                task_id=task_id,
                session_id=session_id,
                operation=operation,
            )
            try:
                with ledger_owner_scope(owner_user_id):
                    store = PostgresCsvImportStore()
                    if review_run_id is not None:
                        failure = store.fail_review_resolution_run(
                            run_id=uuid.UUID(review_run_id),
                            owner_user_id=owner_user_id,
                            error=(
                                "AI review resolution was interrupted. "
                                "Select the rows again."
                            ),
                        )
                    else:
                        failure = store.mark_failed(
                            session_id=uuid.UUID(session_id),
                            owner_user_id=owner_user_id,
                            version=version,
                            operation=operation,
                            error=(
                                "Background processing was interrupted. "
                                "Retry this import to continue."
                            ),
                        )
                    await asyncio.shield(failure)
            except Exception:
                logger.exception(
                    "local_csv_import_failure_state_write_failed",
                    task_id=task_id,
                    session_id=session_id,
                    operation=operation,
                )
            raise
        except Exception as exc:
            logger.exception(
                "local_csv_import_task_failed",
                task_id=task_id,
                session_id=session_id,
                operation=operation,
                error=str(exc),
            )
            try:
                with ledger_owner_scope(owner_user_id):
                    store = PostgresCsvImportStore()
                    if review_run_id is not None:
                        await store.fail_review_resolution_run(
                            run_id=uuid.UUID(review_run_id),
                            owner_user_id=owner_user_id,
                            error=str(exc),
                        )
                    else:
                        await store.mark_failed(
                            session_id=uuid.UUID(session_id),
                            owner_user_id=owner_user_id,
                            version=version,
                            operation=operation,
                            error=str(exc),
                        )
            except Exception:
                logger.exception(
                    "local_csv_import_failure_state_write_failed",
                    task_id=task_id,
                    session_id=session_id,
                    operation=operation,
                )

    def _schedule(
        self,
        workflow: Awaitable[dict[str, object]],
        *,
        session_id: str,
        version: int,
        owner_user_id: str,
        operation: str,
        task_id: str | None = None,
        review_run_id: str | None = None,
    ) -> str:
        task_id = task_id or str(uuid.uuid4())
        task = asyncio.create_task(
            self._run_guarded(
                workflow,
                task_id=task_id,
                session_id=session_id,
                version=version,
                owner_user_id=owner_user_id,
                operation=operation,
                review_run_id=review_run_id,
            ),
            name=f"csv-import-{operation}-{session_id}",
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task_id

    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str:
        from vestry.imports.workflow import run_csv_import_analysis

        await self.prepare()
        return self._schedule(
            run_csv_import_analysis(
                market_data_provider=self._market_data_provider,
                model_preferences_repository=self._model_preferences_repository,
                session_id=session_id,
                version=version,
                owner_user_id=owner_user_id,
            ),
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="analysis",
        )

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        from vestry.imports.workflow import run_csv_import_commit

        await self.prepare()
        return self._schedule(
            run_csv_import_commit(
                market_data_provider=self._market_data_provider,
                session_id=session_id,
                version=version,
                owner_user_id=owner_user_id,
                idempotency_key=idempotency_key,
            ),
            session_id=session_id,
            version=version,
            owner_user_id=owner_user_id,
            operation="commit",
        )

    async def enqueue_review_resolution(
        self,
        run_id: str,
        session_id: str,
        owner_user_id: str,
        task_id: str,
    ) -> str:
        from vestry.imports.workflow import run_csv_review_resolution

        await self.prepare()
        return self._schedule(
            run_csv_review_resolution(
                model_preferences_repository=self._model_preferences_repository,
                run_id=run_id,
                session_id=session_id,
                owner_user_id=owner_user_id,
            ),
            session_id=session_id,
            version=0,
            owner_user_id=owner_user_id,
            operation="review-resolution",
            task_id=task_id,
            review_run_id=run_id,
        )


def create_csv_import_task_dispatcher(
    *,
    market_data_provider: MarketDataProvider,
    model_preferences_repository: ModelPreferencesRepository,
    resolved_settings: Settings | None = None,
) -> CsvImportTaskDispatcher:
    """Select infrastructure from the deployment mode, not broker availability."""

    active_settings = resolved_settings or settings
    if active_settings.is_local_app_runtime:
        return LocalCsvImportTaskDispatcher(
            market_data_provider=market_data_provider,
            model_preferences_repository=model_preferences_repository,
        )
    return CeleryCsvImportTaskDispatcher()


__all__ = [
    "ANALYZE_IMPORT_TASK",
    "COMMIT_IMPORT_TASK",
    "REVIEW_RESOLUTION_TASK",
    "CeleryCsvImportTaskDispatcher",
    "LocalCsvImportTaskDispatcher",
    "create_csv_import_task_dispatcher",
]
