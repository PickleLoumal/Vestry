"""Application service for durable CSV import sessions."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import PurePath
from typing import Any

from vestry.imports.contracts import (
    MAX_CSV_IMPORT_BYTES,
    CsvImportProgress,
    CsvImportRow,
    CsvImportRowPage,
    CsvImportSession,
    CsvImportStatus,
    CsvImportTaskDispatcher,
    CsvReviewResolutionBatchReceipt,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionRun,
    CsvReviewResolutionUpdate,
)
from vestry.imports.errors import CsvImportStateError
from vestry.imports.recurring import pending_recurring_review_count
from vestry.imports.review_actions import (
    RecurringClassification,
    RecurringReviewField,
    UpdateMappingAction,
)
from vestry.imports.review_resolution_agent import (
    CSV_RESOLUTION_AGENT_PROMPT_VERSION,
)
from vestry.imports.store import CsvImportStore
from vestry.market.tools import MarketDataProvider
from vestry.runtime.model_routing import (
    ModelPreferencesRepository,
    ModelSlot,
    load_user_model_preferences,
    preferences_scope,
    resolve,
)


class CsvImportValidationError(ValueError):
    pass


LedgerIdResolver = Callable[[str], Awaitable[uuid.UUID]]


class CsvImportService:
    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        store: CsvImportStore,
        task_dispatcher: CsvImportTaskDispatcher,
        ledger_id_resolver: LedgerIdResolver,
        model_preferences_repository: ModelPreferencesRepository,
    ) -> None:
        self._market_data_provider = market_data_provider
        self._store = store
        self._task_dispatcher = task_dispatcher
        self._ledger_id_resolver = ledger_id_resolver
        self._model_preferences_repository = model_preferences_repository

    async def _ensure_dispatcher_ready(self) -> None:
        prepare = getattr(self._task_dispatcher, "prepare", None)
        if prepare is not None:
            await prepare()

    async def _record_dispatch_failure(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: BaseException,
    ) -> CsvImportSession:
        """Compensate a durable state claim when no worker accepted the job."""

        message = str(error).strip() or type(error).__name__
        failure = self._store.mark_failed(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            operation=operation,
            error=f"Unable to queue CSV import {operation}: {message}",
        )
        if isinstance(error, asyncio.CancelledError):
            # Request cancellation can arrive after queue_analysis/begin_commit
            # has persisted its claim. Shield the compensating write so the
            # session remains retryable instead of being stranded in progress.
            return await asyncio.shield(failure)
        return await failure

    async def create_import(
        self,
        *,
        owner_user_id: str,
        filename: str,
        content_type: str | None,
        raw_bytes: bytes,
        ai_enabled: bool = False,
        initialization_only: bool = False,
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        safe_filename = PurePath(filename).name.strip()
        if not safe_filename:
            raise CsvImportValidationError("CSV filename is required")
        if not raw_bytes:
            raise CsvImportValidationError("CSV file is empty")
        if len(raw_bytes) > MAX_CSV_IMPORT_BYTES:
            raise CsvImportValidationError("CSV file exceeds the 25MB limit")

        ledger_id = await self._ledger_id_resolver(owner_user_id)
        now = datetime.now(UTC)
        session = CsvImportSession(
            id=uuid.uuid4(),
            owner_user_id=owner_user_id,
            ledger_id=ledger_id,
            status=CsvImportStatus.QUEUED,
            filename=safe_filename,
            content_type=content_type,
            file_size_bytes=len(raw_bytes),
            file_sha256=hashlib.sha256(raw_bytes).hexdigest(),
            schema_fingerprint=None,
            encoding=None,
            delimiter=None,
            header_row=None,
            version=1,
            progress=CsvImportProgress(stage="queued", completed=0, total=1),
            task_id=None,
            counts={
                "total": 0,
                "included": 0,
                "excluded": 0,
                "duplicates": 0,
                "issues": 0,
            },
            mapping={
                "ai_enabled": ai_enabled,
                "initialization_only": initialization_only,
            },
            account_matches=(),
            category_matches=(),
            allowed_actions=("view", "delete_raw_data"),
            last_error=None,
            raw_expires_at=now + timedelta(days=7),
            created_at=now,
            updated_at=now,
        )
        await self._store.create_session(session, raw_bytes=raw_bytes)
        try:
            task_id = await self._task_dispatcher.enqueue_analysis(
                str(session.id),
                1,
                owner_user_id,
            )
        except asyncio.CancelledError as exc:
            await self._record_dispatch_failure(
                session_id=session.id,
                owner_user_id=owner_user_id,
                version=session.version,
                operation="analysis",
                error=exc,
            )
            raise
        except Exception as exc:
            recovered = await self._record_dispatch_failure(
                session_id=session.id,
                owner_user_id=owner_user_id,
                version=session.version,
                operation="analysis",
                error=exc,
            )
            if recovered.status is not CsvImportStatus.FAILED:
                return recovered
            raise
        return await self._store.set_task_id(
            session_id=session.id,
            owner_user_id=owner_user_id,
            version=session.version,
            operation="analysis",
            task_id=task_id,
        )

    async def get_import(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> CsvImportSession | None:
        await self._ensure_dispatcher_ready()
        return await self._store.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

    async def list_imports(
        self,
        *,
        owner_user_id: str,
        limit: int = 50,
    ) -> tuple[CsvImportSession, ...]:
        await self._ensure_dispatcher_ready()
        return await self._store.list_sessions(
            owner_user_id=owner_user_id,
            limit=limit,
        )

    async def list_rows(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        resolution_status: str | None = None,
        pending_only: bool = False,
        recurring_only: bool = False,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: uuid.UUID | None = None,
        category_id: uuid.UUID | None = None,
    ) -> CsvImportRowPage | None:
        await self._ensure_dispatcher_ready()
        return await self._store.list_rows(
            session_id=session_id,
            owner_user_id=owner_user_id,
            page=page,
            page_size=page_size,
            decision=decision,
            attention=attention,
            resolution_status=resolution_status,
            pending_only=pending_only,
            recurring_only=recurring_only,
            transaction_type=transaction_type,
            confidence=confidence,
            account_id=account_id,
            category_id=category_id,
        )

    async def get_row(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        row_id: uuid.UUID,
    ) -> CsvImportRow | None:
        await self._ensure_dispatcher_ready()
        return await self._store.get_row(
            session_id=session_id,
            owner_user_id=owner_user_id,
            row_id=row_id,
        )

    async def get_rows_by_ids(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        row_ids: set[uuid.UUID],
    ) -> tuple[CsvImportRow, ...]:
        await self._ensure_dispatcher_ready()
        return await self._store.get_rows_by_ids(
            session_id=session_id,
            owner_user_id=owner_user_id,
            row_ids=row_ids,
        )

    async def start_review_resolution(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        row_ids: tuple[uuid.UUID, ...],
    ) -> CsvReviewResolutionRun:
        await self._ensure_dispatcher_ready()
        model_preferences = await load_user_model_preferences(
            self._model_preferences_repository,
            actor=owner_user_id,
        )
        with preferences_scope(model_preferences):
            binding = resolve(ModelSlot.CSV_REVIEW_RESOLUTION)
        if not binding.enabled:
            raise CsvImportStateError("Intelligence Resolve is disabled")
        claim = await self._store.begin_review_resolution_run(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_ids=row_ids,
            provider=binding.provider,
            model=binding.model,
            provider_mode="jev_choice",
            prompt_version=CSV_RESOLUTION_AGENT_PROMPT_VERSION,
        )
        run = claim.run
        if not claim.should_dispatch:
            return run
        if run.task_id is None:
            raise RuntimeError("Review resolution dispatch claim is missing a task id")
        try:
            task_id = await self._task_dispatcher.enqueue_review_resolution(
                str(run.id),
                str(session_id),
                owner_user_id,
                run.task_id,
            )
        except BaseException as exc:
            failure = self._store.fail_review_resolution_run(
                run_id=run.id,
                owner_user_id=owner_user_id,
                error=(
                    "Unable to queue AI review resolution: "
                    f"{str(exc).strip() or type(exc).__name__}"
                ),
            )
            if isinstance(exc, asyncio.CancelledError):
                await asyncio.shield(failure)
                raise
            await failure
            raise
        if task_id != run.task_id:
            await self._store.fail_review_resolution_run(
                run_id=run.id,
                owner_user_id=owner_user_id,
                error="Task dispatcher returned a different resolution task id.",
            )
            raise RuntimeError("Review resolution task identity mismatch")
        return run

    async def get_review_resolution(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        run_id: uuid.UUID,
    ) -> CsvReviewResolutionRun | None:
        return await self._store.get_review_resolution_run(
            session_id=session_id,
            run_id=run_id,
            owner_user_id=owner_user_id,
        )

    async def get_latest_active_review_resolution(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> CsvReviewResolutionRun | None:
        return await self._store.get_latest_active_review_resolution_run(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

    async def get_review_resolution_overlay(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        row_ids: set[uuid.UUID],
    ) -> tuple[
        dict[uuid.UUID, str],
        dict[uuid.UUID, tuple[CsvReviewResolutionItem, ...]],
    ]:
        return await self._store.get_review_resolution_overlay(
            session_id=session_id,
            owner_user_id=owner_user_id,
            row_ids=row_ids,
        )

    async def accept_review_resolution_item(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        item_id: uuid.UUID,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionUpdate]:
        (
            session,
            update,
            newly_accepted,
        ) = await self._store.accept_review_resolution_item(
            session_id=session_id,
            item_id=item_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        mapping_accepted = newly_accepted and any(
            item.status is CsvReviewResolutionItemStatus.ACCEPTED
            and isinstance(item.action, UpdateMappingAction)
            for item in update.items
        )
        if mapping_accepted and session.status not in {
            CsvImportStatus.QUEUED,
            CsvImportStatus.PARSING,
            CsvImportStatus.ANALYZING,
        }:
            session = await self.reanalyze(
                owner_user_id=owner_user_id,
                session_id=session_id,
                version=session.version,
            )
        return session, update

    async def accept_review_resolution_items(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        item_ids: tuple[uuid.UUID, ...],
        version: int,
        idempotency_key: str,
    ) -> tuple[CsvImportSession, CsvReviewResolutionBatchReceipt]:
        return await self._store.accept_review_resolution_items(
            session_id=session_id,
            item_ids=item_ids,
            owner_user_id=owner_user_id,
            version=version,
            idempotency_key=idempotency_key,
        )

    async def reject_review_resolution_item(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        item_id: uuid.UUID,
    ) -> CsvReviewResolutionUpdate:
        return await self._store.reject_review_resolution_item(
            session_id=session_id,
            item_id=item_id,
            owner_user_id=owner_user_id,
        )

    async def retry(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> CsvImportSession:
        session = await self.get_import(
            owner_user_id=owner_user_id,
            session_id=session_id,
        )
        if session is None:
            from vestry.imports.errors import CsvImportNotFoundError

            raise CsvImportNotFoundError(session_id)
        if session.status is not CsvImportStatus.FAILED:
            from vestry.imports.errors import CsvImportStateError

            raise CsvImportStateError("Only failed CSV imports can be retried")
        failed_operation = await self._store.infer_failed_operation(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if failed_operation == "commit":
            recovered = await self._store.recover_failed_commit(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=session.version,
            )
            if recovered.status is CsvImportStatus.COMMITTED:
                from vestry.imports.workflow import finalize_csv_import_post_commit

                recovered, _ = await finalize_csv_import_post_commit(
                    market_data_provider=self._market_data_provider,
                    store=self._store,
                    session=recovered,
                    session_id=session_id,
                    owner_user_id=owner_user_id,
                )
            return recovered
        if failed_operation == "analysis":
            return await self.reanalyze(
                owner_user_id=owner_user_id,
                session_id=session_id,
                version=session.version,
            )
        from vestry.imports.errors import CsvImportStateError

        raise CsvImportStateError("CSV import failure origin could not be recovered")

    async def delete_raw_data(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> bool:
        await self._ensure_dispatcher_ready()
        return await self._store.delete_raw_data(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

    async def delete_session(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> bool:
        await self._ensure_dispatcher_ready()
        return await self._store.delete_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

    async def apply_row_decisions(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        decisions: dict[uuid.UUID, str],
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        return await self._store.apply_row_decisions(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            decisions=decisions,
        )

    async def update_row_details(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        row_id: uuid.UUID,
        details: dict[str, Any],
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        return await self._store.update_row_details(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_id=row_id,
            details=details,
        )

    async def update_row_currency(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        row_id: uuid.UUID,
        currency: str,
    ) -> CsvImportSession:
        return await self._store.update_row_currency(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_id=row_id,
            currency=currency,
        )

    async def update_row_settlement(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        row_id: uuid.UUID,
        settled_amount: Decimal,
        settled_currency: str,
    ) -> CsvImportSession:
        return await self._store.update_row_settlement(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_id=row_id,
            settled_amount=settled_amount,
            settled_currency=settled_currency,
        )

    async def update_row_transaction_type(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        row_id: uuid.UUID,
        transaction_type: str,
    ) -> CsvImportSession:
        return await self._store.update_row_transaction_type(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_id=row_id,
            transaction_type=transaction_type,
        )

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[uuid.UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession:
        return await self._store.apply_duplicate_decisions(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_ids=row_ids,
            decision=decision,
            match_transaction_id=match_transaction_id,
        )

    async def assign_rows(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[uuid.UUID],
        field: str,
        entity: dict[str, object],
    ) -> CsvImportSession:
        return await self._store.assign_rows(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            row_ids=row_ids,
            field=field,
            entity=entity,
        )

    async def confirm_accounts(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, object]],
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        return await self._store.confirm_accounts(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            assignments=assignments,
        )

    async def confirm_categories(
        self,
        *,
        session_id: uuid.UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, object]],
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        return await self._store.confirm_categories(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            source=source,
            strategy_id=strategy_id,
            tree=tree,
        )

    async def update_mapping(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        current = await self.get_import(
            owner_user_id=owner_user_id,
            session_id=session_id,
        )
        if current is not None:
            mapping = dict(mapping)
            mapping.setdefault(
                "ai_enabled",
                current.mapping.get("ai_enabled") is True,
            )
        return await self._store.update_mapping(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            mapping=mapping,
        )

    async def review_recurring_candidate(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        candidate_id: str,
        classification: RecurringClassification,
        details: dict,
        confirmed_fields: list[RecurringReviewField],
    ) -> CsvImportSession:
        return await self._store.review_recurring_candidate(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            candidate_id=candidate_id,
            classification=classification,
            details=details,
            confirmed_fields=confirmed_fields,
        )

    async def reanalyze(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        current = await self._store.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if current is not None and int(current.counts.get("committed", 0)) > 0:
            from vestry.imports.errors import CsvImportStateError

            raise CsvImportStateError(
                "Partially committed CSV imports cannot be reanalyzed"
            )
        queued = await self._store.queue_analysis(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        try:
            task_id = await self._task_dispatcher.enqueue_analysis(
                str(session_id),
                queued.version,
                owner_user_id,
            )
        except asyncio.CancelledError as exc:
            await self._record_dispatch_failure(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=queued.version,
                operation="analysis",
                error=exc,
            )
            raise
        except Exception as exc:
            recovered = await self._record_dispatch_failure(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=queued.version,
                operation="analysis",
                error=exc,
            )
            if recovered.status is not CsvImportStatus.FAILED:
                return recovered
            raise
        return await self._store.set_task_id(
            session_id=queued.id,
            owner_user_id=owner_user_id,
            version=queued.version,
            operation="analysis",
            task_id=task_id,
        )

    async def approve(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        idempotency_key: str,
    ) -> CsvImportSession:
        await self._ensure_dispatcher_ready()
        current = await self._store.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if current is not None and current.mapping.get("initialization_only") is True:
            raise CsvImportStateError(
                "Onboarding CSV initializes accounts and categories only"
            )
        if current is not None and current.status not in {
            CsvImportStatus.COMMITTING,
            CsvImportStatus.COMMITTED,
        }:
            if not current.entity_setup.get("accounts_confirmed_at"):
                raise CsvImportStateError(
                    "Confirm accounts before approving this import"
                )
            if not current.entity_setup.get("categories_confirmed_at"):
                raise CsvImportStateError(
                    "Confirm categories before approving this import"
                )
            pending_recurring = pending_recurring_review_count(current.mapping)
            if pending_recurring:
                raise CsvImportStateError(
                    "Review all recurring candidates before approving this import "
                    f"({pending_recurring} remaining)"
                )
        claim = await self._store.begin_commit(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            idempotency_key=idempotency_key,
        )
        if not claim.should_dispatch:
            return claim.session
        try:
            task_id = await self._task_dispatcher.enqueue_commit(
                str(session_id),
                claim.session.version,
                owner_user_id,
                idempotency_key,
            )
        except asyncio.CancelledError as exc:
            await self._record_dispatch_failure(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=claim.session.version,
                operation="commit",
                error=exc,
            )
            raise
        except Exception as exc:
            recovered = await self._record_dispatch_failure(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=claim.session.version,
                operation="commit",
                error=exc,
            )
            if recovered.status is not CsvImportStatus.FAILED:
                return recovered
            raise
        return await self._store.set_task_id(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=claim.session.version,
            operation="commit",
            task_id=task_id,
        )
