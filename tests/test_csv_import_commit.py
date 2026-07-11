from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from vestry.imports.commit import CsvImportCommitService
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.store import InMemoryCsvImportStore


class RecordingTransactionWriter:
    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def create_transaction(self, payload: dict, **_kwargs) -> dict:
        self.payloads.append(payload)
        return {
            "success": True,
            "transaction": {
                "id": "00000000-0000-0000-0000-000000000777",
            },
        }


async def test_commit_posts_included_rows_once_through_transaction_writer() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session_id = UUID("00000000-0000-0000-0000-000000000111")
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        status=CsvImportStatus.COMMITTING,
        filename="statement.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
        schema_fingerprint="b" * 64,
        encoding="utf-8",
        delimiter=",",
        header_row=0,
        version=1,
        progress=CsvImportProgress(stage="committing", completed=0, total=1),
        task_id=None,
        counts={"total": 1, "included": 1, "excluded": 0},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=b"x")
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000333"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Coffee",
            "amount": 42.5,
            "currency": "HKD",
            "transaction_type": "expense",
            "account": {"id": "00000000-0000-0000-0000-000000000444"},
            "category": {"id": "00000000-0000-0000-0000-000000000555"},
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint="c" * 64,
        transaction_id=None,
    )
    store._rows[session_id] = [row]
    store._commit_keys[session_id] = "approve-1"
    writer = RecordingTransactionWriter()
    service = CsvImportCommitService(store=store, transaction_writer=writer)

    committed = await service.commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        idempotency_key="approve-1",
    )
    repeated = await service.commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        idempotency_key="approve-1",
    )

    assert committed.status is CsvImportStatus.COMMITTED
    assert repeated.status is CsvImportStatus.COMMITTED
    assert len(writer.payloads) == 1
    assert writer.payloads[0]["source_account_id"].endswith("444")
    assert writer.payloads[0]["external_ref"] == f"csv_import:{session_id}:1"
