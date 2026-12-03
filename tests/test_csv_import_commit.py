from __future__ import annotations

import inspect
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.dialects import postgresql

from vestry.imports.commit import CsvImportCommitService
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.matching import ExistingAccount
from vestry.imports.store import (
    InMemoryCsvImportStore,
    PostgresCsvImportStore,
    _csv_import_audit_upsert_statement,
    _guard_cross_currency_transfers,
    _rows_are_commit_ready,
)


def test_csv_import_audit_upsert_is_idempotent_for_repeated_commit_attempts() -> None:
    statement = _csv_import_audit_upsert_statement(
        session_id=UUID(int=41),
        row_number=7,
        fingerprint="a" * 64,
        outcome="excluded",
        mapping_version=3,
        target_refs={"account_id": str(UUID(int=42))},
        transaction_id=None,
    )

    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert "ON CONFLICT (session_id, row_number) DO UPDATE" in compiled
    assert "outcome = excluded.outcome" in compiled
    assert "transaction_id = excluded.transaction_id" in compiled


class RecordingTransactionWriter:
    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def create(self, payload: dict, **_kwargs) -> dict:
        self.payloads.append(payload)
        return {
            "success": True,
            "transaction": {
                "id": "00000000-0000-0000-0000-000000000777",
            },
        }


class FailingRowTransactionWriter:
    """Rejects specific rows the way the ledger write service does."""

    def __init__(self, *, fail_source_ids: set[str]) -> None:
        self.payloads: list[dict] = []
        self._fail_source_ids = fail_source_ids

    async def create(self, payload: dict, **_kwargs) -> dict:
        self.payloads.append(payload)
        if payload["source_id"] in self._fail_source_ids:
            raise ValueError("JPY supports 0 minor units")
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
    unsettled_transfer = replace(
        incomplete_transfer,
        normalized_data={
            **incomplete_transfer.normalized_data,
            "counter_account": {"id": "destination"},
        },
        issues=(
            {
                "code": "cross_currency_transfer_missing_settlement",
                "message": "Actual received amount is required.",
                "field": "settled_amount",
            },
        ),
    )
    assert _rows_are_commit_ready([unsettled_transfer]) is False


def test_commit_guard_loads_native_currency_for_existing_account_ids() -> None:
    source_id = "00000000-0000-0000-0000-000000000444"
    destination_id = "00000000-0000-0000-0000-000000000555"
    row = CsvImportRow(
        id=UUID(int=1),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Currency transfer",
            "amount": 100,
            "currency": "HKD",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "HKD account"},
            "counter_account": {
                "id": destination_id,
                "name": "USD account",
            },
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    guarded, blocked = _guard_cross_currency_transfers(
        [row],
        account_matches=(),
        accounts=(
            ExistingAccount(source_id, "HKD account", "HKD"),
            ExistingAccount(destination_id, "USD account", "USD"),
        ),
    )

    assert blocked == 1
    assert guarded[0].decision == "include"
    assert guarded[0].issues[0]["code"] == (
        "cross_currency_transfer_missing_settlement"
    )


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
    assert (
        writer.payloads[0]["source_occurrence_id"]
        == f"csv_import:{session_id}:1"
    )


async def test_commit_isolates_row_failures_and_returns_them_to_review() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session_id = UUID("00000000-0000-0000-0000-000000000911")
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000922"),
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
        progress=CsvImportProgress(stage="committing", completed=0, total=2),
        task_id=None,
        counts={"total": 2, "included": 2, "excluded": 0, "issues": 0},
        mapping={"questions": []},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=b"x")
    account_id = "00000000-0000-0000-0000-000000000944"
    base = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000933"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Coffee",
            "amount": 42.5,
            "currency": "HKD",
            "transaction_type": "expense",
            "account": {"id": account_id},
            "category": {"id": str(UUID(int=945)), "name": "Dining"},
            "tags": ["Daily Expenses"],
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint="c" * 64,
        transaction_id=None,
    )
    failing = replace(
        base,
        id=UUID("00000000-0000-0000-0000-000000000934"),
        row_number=2,
        normalized_data={**base.normalized_data, "description": "Tokyo taxi"},
    )
    store._rows[session_id] = [base, failing]
    store._commit_keys[session_id] = "approve-partial"
    writer = FailingRowTransactionWriter(fail_source_ids={f"{session_id}:2"})

    result = await CsvImportCommitService(
        store=store,
        transaction_writer=writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-partial",
    )
    rows = await store.list_rows(
        session_id=session_id,
        owner_user_id="owner-1",
        page=1,
        page_size=10,
    )

    assert result.status is CsvImportStatus.NEEDS_INPUT
    assert result.counts["committed"] == 1
    # Failed row stays included — the ledger_rejected issue alone holds approve.
    assert result.counts["included"] == 2
    assert result.counts["pending"] == 1
    assert result.counts["issues"] == 1
    assert result.mapping["questions"] == [
        {
            "field": "rows",
            "question": "Resolve the issues on rows that need review before import.",
        }
    ]
    # The good row keeps its posted transaction so a re-approve skips it.
    assert rows is not None
    committed_row = next(row for row in rows.items if row.row_number == 1)
    failed_row = next(row for row in rows.items if row.row_number == 2)
    assert committed_row.transaction_id is not None
    assert failed_row.transaction_id is None
    assert failed_row.decision == "include"
    assert failed_row.issues[-1]["code"] == "ledger_rejected"
    assert failed_row.issues[-1]["reason_code"] == "amount_precision"
    assert failed_row.issues[-1]["owner"] == "ledger_precision"
    assert failed_row.issues[-1]["field"] == "amount"
    assert failed_row.issues[-1]["message"] == (
        "Import failed for this row: Adjust the amount to the currency's "
        "supported precision, then approve again."
    )
    assert len(writer.payloads) == 2

    pending = await store.list_rows(
        session_id=session_id,
        owner_user_id="owner-1",
        page=1,
        page_size=10,
        decision="include",
        pending_only=True,
    )
    assert pending is not None
    assert [row.row_number for row in pending.items] == [2]

    corrected = await store.update_row_details(
        session_id=session_id,
        owner_user_id="owner-1",
        version=result.version,
        row_id=failed_row.id,
        details={"description": "Tokyo taxi corrected"},
    )
    assert corrected.status is CsvImportStatus.READY
    claim = await store.begin_commit(
        session_id=session_id,
        owner_user_id="owner-1",
        version=corrected.version,
        idempotency_key="approve-remaining",
    )
    assert claim.session.progress.completed == 0
    assert claim.session.progress.total == 1
    retry_writer = RecordingTransactionWriter()
    completed = await CsvImportCommitService(
        store=store,
        transaction_writer=retry_writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=claim.session.version,
        idempotency_key="approve-remaining",
    )

    assert completed.status is CsvImportStatus.COMMITTED
    assert completed.counts["committed"] == 2
    assert completed.counts["pending"] == 0
    assert completed.counts["issues"] == 0
    assert completed.progress.completed == 1
    assert completed.progress.total == 1
    assert len(retry_writer.payloads) == 1


def test_postgres_commit_isolates_row_failures_with_savepoint_not_full_rollback() -> (
    None
):
    """A ledger rejection must not full-rollback the outer AsyncSession.

    Full ``session.rollback()`` expires every loaded ORM instance. The next
    sync attribute touch (``row.issues``) then raises MissingGreenlet (xd2s)
    and escalates a single-row currency rejection into Import paused.
    """

    source = inspect.getsource(PostgresCsvImportStore.commit_import)
    loop_start = source.index("committed = already_committed")
    loop_end = source.index(
        "counts = _with_to_review_count(",
        loop_start,
    )
    loop = source[loop_start:loop_end]
    assert "async with db.begin_nested()" in loop
    assert "await db.rollback()" not in loop


async def test_commit_blocks_minor_unit_precision_rows_before_posting() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session_id = UUID("00000000-0000-0000-0000-000000000a11")
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000a22"),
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
        counts={"total": 1, "included": 1, "excluded": 0, "issues": 0},
        mapping={"questions": []},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session_id] = [
        CsvImportRow(
            id=UUID("00000000-0000-0000-0000-000000000a33"),
            row_number=1,
            raw_data={},
            normalized_data={
                "date": "2026-07-01",
                "description": "Tokyo taxi",
                "amount": 19.41,
                "currency": "JPY",
                "transaction_type": "expense",
                "account": {"id": "00000000-0000-0000-0000-000000000a44"},
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint="c" * 64,
            transaction_id=None,
        )
    ]
    store._commit_keys[session_id] = "approve-jpy"
    writer = RecordingTransactionWriter()

    result = await CsvImportCommitService(
        store=store,
        transaction_writer=writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-jpy",
    )
    rows = await store.list_rows(
        session_id=session_id,
        owner_user_id="owner-1",
        page=1,
        page_size=10,
    )

    assert result.status is CsvImportStatus.NEEDS_INPUT
    assert writer.payloads == []
    assert rows is not None
    assert rows.items[0].decision == "include"
    precision_issue = next(
        issue
        for issue in rows.items[0].issues
        if issue["code"] == "amount_precision"
    )
    assert "JPY supports 0 decimal places" in precision_issue["message"]


async def test_commit_returns_cross_currency_transfer_to_row_review() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session_id = UUID("00000000-0000-0000-0000-000000000111")
    source_key = "account-source-hkd"
    destination_key = "account-destination-usd"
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
        counts={"total": 1, "included": 1, "excluded": 0, "issues": 0},
        mapping={"questions": []},
        account_matches=(
            {
                "proposal_key": source_key,
                "resolution": "create",
                "currency": "HKD",
            },
            {
                "proposal_key": destination_key,
                "resolution": "create",
                "currency": "USD",
            },
        ),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=b"x")
    store._rows[session_id] = [
        CsvImportRow(
            id=UUID("00000000-0000-0000-0000-000000000333"),
            row_number=1,
            raw_data={},
            normalized_data={
                "date": "2026-07-01",
                "description": "Currency transfer",
                "amount": 100,
                "currency": "HKD",
                "transaction_type": "transfer",
                "account": {
                    "id": None,
                    "name": "HKD account",
                    "proposal_key": source_key,
                },
                "counter_account": {
                    "id": None,
                    "name": "USD account",
                    "proposal_key": destination_key,
                },
            },
            confidence=1,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint="c" * 64,
            transaction_id=None,
        )
    ]
    store._commit_keys[session_id] = "approve-transfer"
    writer = RecordingTransactionWriter()

    result = await CsvImportCommitService(
        store=store,
        transaction_writer=writer,
    ).commit_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=session.version,
        idempotency_key="approve-transfer",
    )
    rows = await store.list_rows(
        session_id=session_id,
        owner_user_id="owner-1",
        page=1,
        page_size=10,
    )

    assert result.status is CsvImportStatus.NEEDS_INPUT
    # Decision stays include; the settlement issue alone holds approve.
    assert result.counts["included"] == 1
    assert result.counts["issues"] == 1
    assert result.mapping["questions"] == [
        {
            "field": "rows",
            "question": "Resolve the issues on rows that need review before import.",
        }
    ]
    assert writer.payloads == []
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].issues[0]["code"] == (
        "cross_currency_transfer_missing_settlement"
    )
    assert "actual received amount" in rows.items[0].issues[0]["message"]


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
    assert writer.payloads[0]["source_occurrence_id"] == "cookie-transfer-1"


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
                "settled_amount": 50_000.0,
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
                "amount": 50_000.0,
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
        "source_occurrence_id": transfer_id,
        "source_type": "csv_import",
        "source_id": f"{session_id}:424",
        "original_amount": 2_477.40,
        "original_currency": "HKD",
        "settled_amount": 50_000.0,
        "settled_currency": "JPY",
    }
