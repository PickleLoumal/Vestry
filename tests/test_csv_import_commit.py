from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

from vestry.imports.commit import CsvImportCommitService
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.store import InMemoryCsvImportStore, _rows_are_commit_ready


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


def test_commit_readiness_rejects_unknown_and_incomplete_transfers() -> None:
    base = CsvImportRow(
        id=UUID(int=1),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Unclear",
            "amount": 50.0,
            "currency": "HKD",
            "transaction_type": "unknown",
            "account": {"id": "source"},
        },
        confidence=0.5,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    assert _rows_are_commit_ready([base]) is False
    incomplete_transfer = replace(
        base,
        normalized_data={
            **base.normalized_data,
            "transaction_type": "transfer",
        },
    )
    assert _rows_are_commit_ready([incomplete_transfer]) is False
    same_account_transfer = replace(
        incomplete_transfer,
        normalized_data={
            **incomplete_transfer.normalized_data,
            "counter_account": {"id": "source"},
        },
    )
    assert _rows_are_commit_ready([same_account_transfer]) is False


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

    stale = await service.commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version + 1,
        idempotency_key="approve-1",
    )
    committed = await service.commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-1",
    )
    repeated = await service.commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-1",
    )

    assert stale.status is CsvImportStatus.COMMITTING
    assert committed.status is CsvImportStatus.COMMITTED
    assert repeated.status is CsvImportStatus.COMMITTED
    assert len(writer.payloads) == 1
    assert writer.payloads[0]["source_account_id"].endswith("444")
    assert writer.payloads[0]["external_ref"] == f"csv_import:{session_id}:1"


async def test_commit_sends_both_accounts_for_semantic_transfer() -> None:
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
    source_id = "00000000-0000-0000-0000-000000000444"
    destination_id = "00000000-0000-0000-0000-000000000555"
    store._rows[session_id] = [
        CsvImportRow(
            id=UUID("00000000-0000-0000-0000-000000000333"),
            row_number=1,
            raw_data={},
            normalized_data={
                "date": "2026-07-01",
                "description": "Credit card repayment",
                "amount": 500.0,
                "currency": "HKD",
                "transaction_type": "transfer",
                "external_id": "cookie-transfer-1",
                "account": {"id": source_id},
                "counter_account": {"id": destination_id},
            },
            confidence=0.98,
            decision="include",
            issues=(),
            duplicate=None,
            relationship={"layer": 2, "classification": "credit_card_payment"},
            fingerprint="c" * 64,
            transaction_id=None,
        )
    ]
    store._commit_keys[session_id] = "approve-transfer"
    writer = RecordingTransactionWriter()

    await CsvImportCommitService(
        store=store,
        transaction_writer=writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-transfer",
    )

    assert writer.payloads[0]["transaction_type"] == "transfer"
    assert writer.payloads[0]["source_account_id"] == source_id
    assert writer.payloads[0]["destination_account_id"] == destination_id
    assert writer.payloads[0]["external_ref"] == "cookie-transfer-1"


async def test_cookie_cross_currency_transfer_commits_once_with_both_legs() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session_id = UUID("00000000-0000-0000-0000-000000000811")
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000822"),
        status=CsvImportStatus.COMMITTING,
        filename="Cookie账单(1月1日-12月31日).csv",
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
        counts={"total": 2, "included": 1, "excluded": 1},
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
    source_id = "00000000-0000-0000-0000-000000000844"
    destination_id = "00000000-0000-0000-0000-000000000855"
    transfer_id = "51A8C329-B784-4DA6-AFC5-FB2D7866150A"
    store._rows[session_id] = [
        CsvImportRow(
            id=UUID("00000000-0000-0000-0000-000000000833"),
            row_number=424,
            raw_data={},
            normalized_data={
                "date": "2026-03-08",
                "description": "转出到「现金」",
                "amount": 2_477.40,
                "currency": "HKD",
                "transaction_type": "transfer",
                "external_id": transfer_id,
                "account": {"id": source_id, "name": "汇丰One(3197)"},
                "counter_account": {"id": destination_id, "name": "现金"},
                "original_amount": 2_477.40,
                "original_currency": "HKD",
                "settled_amount": 49_999.99,
                "settled_currency": "JPY",
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship={
                "layer": 1,
                "status": "auto_resolved",
                "classification": "transfer",
                "related_row_numbers": [423],
            },
            fingerprint="c" * 64,
            transaction_id=None,
        ),
        CsvImportRow(
            id=UUID("00000000-0000-0000-0000-000000000866"),
            row_number=423,
            raw_data={},
            normalized_data={
                "date": "2026-03-08",
                "description": "从「汇丰One」转入",
                "amount": 49_999.99,
                "currency": "JPY",
                "transaction_type": "income",
                "external_id": "642AA8CC-92DA-4D0F-8BC1-54EF18812834",
                "account": {"id": destination_id, "name": "现金"},
            },
            confidence=1,
            decision="exclude",
            issues=(),
            duplicate=None,
            relationship={
                "layer": 1,
                "status": "mirrored_row_excluded",
                "classification": "exclude",
                "related_row_numbers": [424],
            },
            fingerprint="d" * 64,
            transaction_id=None,
        ),
    ]
    store._commit_keys[session_id] = "approve-cookie-transfer"
    writer = RecordingTransactionWriter()

    committed = await CsvImportCommitService(
        store=store,
        transaction_writer=writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-cookie-transfer",
    )

    assert committed.status is CsvImportStatus.COMMITTED
    assert committed.counts["committed"] == 1
    assert len(writer.payloads) == 1
    assert writer.payloads[0] == {
        "transaction_type": "transfer",
        "transaction_date": "2026-03-08",
        "amount": 2_477.40,
        "currency": "HKD",
        "description": "转出到「现金」",
        "source_account_id": source_id,
        "destination_account_id": destination_id,
        "category_id": None,
        "external_ref": transfer_id,
        "source_type": "csv_import",
        "source_id": f"{session_id}:424",
        "original_amount": 2_477.40,
        "original_currency": "HKD",
        "settled_amount": 49_999.99,
        "settled_currency": "JPY",
    }
