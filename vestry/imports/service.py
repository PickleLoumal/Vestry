"""Application service for durable CSV import sessions."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from pathlib import PurePath

from vestry.imports.contracts import (
    MAX_CSV_IMPORT_BYTES,
    CsvImportProgress,
    CsvImportRowPage,
    CsvImportSession,
    CsvImportStatus,
    CsvImportTaskDispatcher,
)
from vestry.imports.store import CsvImportStore


class CsvImportValidationError(ValueError):
    pass


LedgerIdResolver = Callable[[str], Awaitable[uuid.UUID]]


class CsvImportService:
    def __init__(
        self,
        *,
        store: CsvImportStore,
        task_dispatcher: CsvImportTaskDispatcher,
        ledger_id_resolver: LedgerIdResolver,
    ) -> None:
        self._store = store
        self._task_dispatcher = task_dispatcher
        self._ledger_id_resolver = ledger_id_resolver

    async def create_import(
        self,
        *,
        owner_user_id: str,
        filename: str,
        content_type: str | None,
        raw_bytes: bytes,
    ) -> CsvImportSession:
        safe_filename = PurePath(filename).name.strip()
        if not safe_filename:
            raise CsvImportValidationError("CSV filename is required")
        if not raw_bytes:
            raise CsvImportValidationError("CSV file is empty")
        if len(raw_bytes) > MAX_CSV_IMPORT_BYTES:
            raise CsvImportValidationError("CSV file exceeds the 25MB limit")

        ledger_id = await self._ledger_id_resolver(owner_user_id)
        now = datetime.now(timezone.utc)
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
            mapping={},
            account_matches=(),
            category_matches=(),
            allowed_actions=("view", "delete_raw_data"),
            last_error=None,
            raw_expires_at=now + timedelta(days=7),
            created_at=now,
            updated_at=now,
        )
        await self._store.create_session(session, raw_bytes=raw_bytes)
        task_id = await self._task_dispatcher.enqueue_analysis(
            str(session.id),
            1,
            owner_user_id,
        )
        return await self._store.set_task_id(
            session_id=session.id,
            owner_user_id=owner_user_id,
            task_id=task_id,
        )

    async def get_import(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> CsvImportSession | None:
        return await self._store.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

    async def list_rows(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        page: int,
        page_size: int,
        decision: str | None = None,
        confidence: str | None = None,
        account_id: uuid.UUID | None = None,
        category_id: uuid.UUID | None = None,
    ) -> CsvImportRowPage | None:
        return await self._store.list_rows(
            session_id=session_id,
            owner_user_id=owner_user_id,
            page=page,
            page_size=page_size,
            decision=decision,
            confidence=confidence,
            account_id=account_id,
            category_id=category_id,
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
        return await self.reanalyze(
            owner_user_id=owner_user_id,
            session_id=session_id,
            version=session.version,
        )

    async def delete_raw_data(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
    ) -> bool:
        return await self._store.delete_raw_data(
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
        return await self._store.apply_row_decisions(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            decisions=decisions,
        )

    async def update_mapping(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        return await self._store.update_mapping(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            mapping=mapping,
        )

    async def reanalyze(
        self,
        *,
        owner_user_id: str,
        session_id: uuid.UUID,
        version: int,
    ) -> CsvImportSession:
        queued = await self._store.queue_analysis(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        task_id = await self._task_dispatcher.enqueue_analysis(
            str(session_id),
            version,
            owner_user_id,
        )
        return await self._store.set_task_id(
            session_id=queued.id,
            owner_user_id=owner_user_id,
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
        claim = await self._store.begin_commit(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            idempotency_key=idempotency_key,
        )
        if not claim.should_dispatch:
            return claim.session
        task_id = await self._task_dispatcher.enqueue_commit(
            str(session_id),
            version,
            owner_user_id,
            idempotency_key,
        )
        return await self._store.set_task_id(
            session_id=session_id,
            owner_user_id=owner_user_id,
            task_id=task_id,
        )
