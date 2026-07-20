"""Idempotent CSV import commit application service."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from vestry.imports.contracts import CsvImportSession
from vestry.imports.store import CsvImportStore


class CsvImportTransactionWriter(Protocol):
    async def create_transaction(
        self,
        payload: dict[str, Any],
        *,
        session: Any = None,
        ledger_id: Any = None,
    ) -> dict[str, Any]: ...


class CsvImportCommitService:
    def __init__(
        self,
        *,
        store: CsvImportStore,
        transaction_writer: CsvImportTransactionWriter,
    ) -> None:
        self._store = store
        self._transaction_writer = transaction_writer

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportSession:
        return await self._store.commit_import(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            idempotency_key=idempotency_key,
            transaction_writer=self._transaction_writer,
        )


__all__ = ["CsvImportCommitService", "CsvImportTransactionWriter"]
