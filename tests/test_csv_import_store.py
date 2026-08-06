from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

from vestry.imports import store as store_module
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.errors import CsvImportStateError
from vestry.imports.parser import parse_csv
from vestry.imports.store import (
    InMemoryCsvImportStore,
    PostgresCsvImportStore,
    _resolution_status_counts,
    _resolution_status_matches,
    _rewrite_row_entity_references,
)


def test_category_resolution_replaces_stale_type_with_ledger_type() -> None:
    rewritten = _rewrite_row_entity_references(
        {
            "transaction_type": "income",
            "category": {
                "id": "old-category",
                "name": "Transfer",
                "type": "income",
            },
        },
        account_resolutions={},
        category_resolutions={
            "sv:transfer": {
                "id": "old-category",
                "name": "Transfer",
                "type": "expense",
            }
        },
    )

    assert rewritten is not None
    assert rewritten["category"]["type"] == "expense"


def test_resolution_status_filters_keep_failed_out_of_needs_user() -> None:
    assert _resolution_status_matches("failed", "failed")
    assert not _resolution_status_matches("failed", "needs_user")
    assert _resolution_status_matches("needs_user", "needs_user")
    assert _resolution_status_matches("stale", "needs_user")
    assert not _resolution_status_matches("stale", "failed")
    assert _resolution_status_matches(None, "unprocessed")
    assert _resolution_status_matches("unprocessed", "unprocessed")
    assert _resolution_status_matches("ready", "resolved")
    assert not _resolution_status_matches("accepted", "resolved")
    assert _resolution_status_matches("accepted", "applied")
    assert not _resolution_status_matches("ready", "applied")

    row_ids = [UUID(int=1), UUID(int=2), UUID(int=3), UUID(int=4), UUID(int=5)]
    counts = _resolution_status_counts(
        row_ids,
        {
            UUID(int=1): "failed",
            UUID(int=2): "needs_user",
            UUID(int=3): "ready",
            UUID(int=5): "accepted",
            # UUID(int=4) unprocessed
        },
    )
    assert counts == {
        "unprocessed": 1,
        "resolved": 1,
        "applied": 1,
        "needs_user": 1,
        "failed": 1,
    }


def _session(
    *,
    session_id: UUID,
    owner_user_id: str,
    status: CsvImportStatus = CsvImportStatus.QUEUED,
) -> CsvImportSession:
    now = datetime.now(timezone.utc)
    return CsvImportSession(
        id=session_id,
        owner_user_id=owner_user_id,
        ledger_id=UUID(int=2),
        status=status,
        filename="confidence.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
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
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )


def _row(*, row_number: int, confidence: float) -> CsvImportRow:
    return CsvImportRow(
        id=UUID(int=100 + row_number),
        row_number=row_number,
        raw_data={"confidence": str(confidence)},
        normalized_data={"description": str(confidence)},
        confidence=confidence,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )


async def test_in_memory_rows_use_fact_span_confidence_boundaries() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=1)
    owner_user_id = "confidence-owner"
    await store.create_session(
        _session(session_id=session_id, owner_user_id=owner_user_id),
        raw_bytes=b"confidence\n0.90\n0.85\n0.70\n0.69\n",
    )
    profile = parse_csv(
        b"confidence\n0.90\n0.85\n0.70\n0.69\n",
        filename="confidence.csv",
    )
    await store.complete_analysis(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=1,
        profile=profile,
        schema_fingerprint="b" * 64,
        mapping={},
        status=CsvImportStatus.READY,
        rows=tuple(
            _row(row_number=index, confidence=confidence)
            for index, confidence in enumerate((0.90, 0.85, 0.70, 0.69), start=1)
        ),
    )

    pages = {
        band: await store.list_rows(
            session_id=session_id,
            owner_user_id=owner_user_id,
            page=1,
            page_size=25,
            confidence=band,
        )
        for band in ("high", "medium", "low")
    }

    assert pages["high"] is not None
    assert pages["medium"] is not None
    assert pages["low"] is not None
    assert [row.confidence for row in pages["high"].items] == [0.90]
    assert [row.confidence for row in pages["medium"].items] == [0.85, 0.70]
    assert [row.confidence for row in pages["low"].items] == [0.69]


async def test_stale_in_progress_sessions_become_retryable() -> None:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    old_committing = replace(
        _session(
            session_id=UUID(int=20),
            owner_user_id="stale-owner",
            status=CsvImportStatus.COMMITTING,
        ),
        task_id="lost-task",
        updated_at=now - timedelta(hours=3),
    )
    recent_queued = replace(
        _session(
            session_id=UUID(int=21),
            owner_user_id="stale-owner",
            status=CsvImportStatus.QUEUED,
        ),
        updated_at=now - timedelta(minutes=5),
    )
    old_ready = replace(
        _session(
            session_id=UUID(int=22),
            owner_user_id="stale-owner",
            status=CsvImportStatus.READY,
        ),
        updated_at=now - timedelta(hours=3),
    )
    for session in (old_committing, recent_queued, old_ready):
        await store.create_session(session, raw_bytes=b"date,amount\n")

    recovered = await store.fail_stale_in_progress(
        stale_before=now - timedelta(hours=2)
    )

    assert recovered == 1
    stale = await store.get_session(
        session_id=old_committing.id,
        owner_user_id="stale-owner",
    )
    recent = await store.get_session(
        session_id=recent_queued.id,
        owner_user_id="stale-owner",
    )
    ready = await store.get_session(
        session_id=old_ready.id,
        owner_user_id="stale-owner",
    )
    assert stale is not None
    assert stale.status is CsvImportStatus.FAILED
    assert stale.mapping["failed_operation"] == "commit"
    assert stale.version == old_committing.version + 1
    assert stale.task_id is None
    assert stale.allowed_actions == ("retry", "delete_raw_data")
    assert recent is not None and recent.status is CsvImportStatus.QUEUED
    assert ready is not None and ready.status is CsvImportStatus.READY


async def test_reanalysis_claim_advances_generation_and_rejects_duplicate_claim() -> (
    None
):
    store = InMemoryCsvImportStore()
    session_id = UUID(int=23)
    owner_user_id = "generation-owner"
    ready = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.READY,
    )
    await store.create_session(ready, raw_bytes=b"date,amount\n")

    claimed = await store.queue_analysis(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=ready.version,
    )

    assert claimed.status is CsvImportStatus.QUEUED
    assert claimed.version == ready.version + 1
    with pytest.raises(CsvImportStateError, match="already being analyzed"):
        await store.queue_analysis(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=claimed.version,
        )


async def test_posted_rows_are_immutable_during_partial_import_recovery() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=230)
    owner_user_id = "partial-owner"
    session = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.NEEDS_INPUT,
    )
    await store.create_session(session, raw_bytes=b"date,amount\n")
    posted = replace(_row(row_number=1, confidence=1.0), transaction_id=UUID(int=231))
    store._rows[session_id] = [posted]

    with pytest.raises(CsvImportStateError, match=r"[Aa]lready imported"):
        await store.apply_row_decisions(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=session.version,
            decisions={posted.id: "exclude"},
        )

    assert store._rows[session_id][0].decision == "include"


async def test_excluding_last_pending_row_finalizes_partial_import() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=232)
    owner_user_id = "partial-owner"
    committing = replace(
        _session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            status=CsvImportStatus.COMMITTING,
        ),
        progress=CsvImportProgress(stage="committing", completed=1, total=2),
    )
    await store.create_session(committing, raw_bytes=b"date,amount\n")
    posted = replace(_row(row_number=1, confidence=1.0), transaction_id=UUID(int=233))
    pending = _row(row_number=2, confidence=1.0)
    store._rows[session_id] = [posted, pending]

    failed = await store.mark_failed(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=committing.version,
        operation="commit",
        error="worker stopped after one row",
    )
    recovered = await store.recover_failed_commit(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=failed.version,
    )
    completed = await store.apply_row_decisions(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=recovered.version,
        decisions={pending.id: "exclude"},
    )

    assert completed.status is CsvImportStatus.COMMITTED
    assert completed.counts["committed"] == 1
    assert completed.counts["pending"] == 0
    assert completed.allowed_actions == ("view", "delete_raw_data")


async def test_stale_analysis_completion_cannot_overwrite_committed_session() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=24)
    owner_user_id = "generation-owner"
    committed = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.COMMITTED,
    )
    await store.create_session(committed, raw_bytes=b"date,amount\n")

    result = await store.complete_analysis(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=committed.version,
        profile=parse_csv(b"date,amount\n2026-07-01,10\n", filename="stale.csv"),
        schema_fingerprint="c" * 64,
        mapping={"date": {"column": "date"}, "amount": {"column": "amount"}},
        status=CsvImportStatus.READY,
        rows=(_row(row_number=1, confidence=1.0),),
    )

    assert result.status is CsvImportStatus.COMMITTED
    page = await store.list_rows(
        session_id=session_id,
        owner_user_id=owner_user_id,
        page=1,
        page_size=25,
    )
    assert page is not None and page.total == 0


async def test_stale_worker_failure_cannot_overwrite_terminal_session() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=25)
    owner_user_id = "generation-owner"
    committed = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.COMMITTED,
    )
    await store.create_session(committed, raw_bytes=b"date,amount\n")

    result = await store.mark_failed(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=committed.version,
        operation="analysis",
        error="late duplicate worker failed",
    )

    assert result.status is CsvImportStatus.COMMITTED
    assert result.last_error is None


async def test_commit_claim_advances_generation_and_keeps_request_idempotent() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=26)
    owner_user_id = "generation-owner"
    ready = replace(
        _session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            status=CsvImportStatus.READY,
        ),
        counts={
            "total": 1,
            "included": 1,
            "excluded": 0,
            "duplicates": 0,
            "issues": 0,
        },
    )
    await store.create_session(ready, raw_bytes=b"date,amount\n")

    claim = await store.begin_commit(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=ready.version,
        idempotency_key="approval-26",
    )
    repeated = await store.begin_commit(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=ready.version,
        idempotency_key="approval-26",
    )

    assert claim.should_dispatch is True
    assert claim.session.version == ready.version + 1
    assert repeated.should_dispatch is False
    assert repeated.session == claim.session


async def test_late_task_id_cannot_be_written_after_generation_completed() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=27)
    owner_user_id = "generation-owner"
    committed = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.COMMITTED,
    )
    await store.create_session(committed, raw_bytes=b"date,amount\n")

    result = await store.set_task_id(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=committed.version,
        operation="commit",
        task_id="late-task",
    )

    assert result.status is CsvImportStatus.COMMITTED
    assert result.task_id is None


class _EmptyResult:
    def scalars(self) -> _EmptyResult:
        return self

    def all(self) -> list[object]:
        return []


class _SqliteFilterDatabase:
    def __init__(
        self,
        connection: Connection,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> None:
        self._connection = connection
        self._session_id = session_id
        self._owner_user_id = owner_user_id

    async def scalar(self, statement):
        if any(
            description.get("entity") is store_module.CsvImportSessionModel
            for description in getattr(statement, "column_descriptions", ())
        ):
            return SimpleNamespace(
                id=self._session_id,
                owner_user_id=self._owner_user_id,
                account_matches=[],
                mapping={},
            )
        return self._connection.execute(statement).scalar()

    async def execute(self, _statement) -> _EmptyResult:
        return _EmptyResult()

    async def flush(self) -> None:
        return None


async def test_postgres_rows_use_fact_span_confidence_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = UUID(int=1)
    owner_user_id = "confidence-owner"
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE csv_import_sessions "
                "(id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL)"
            )
        )
        connection.execute(
            text(
                "CREATE TABLE csv_import_rows "
                "(id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
                "row_number INTEGER NOT NULL, confidence NUMERIC)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO csv_import_sessions (id, owner_user_id) "
                "VALUES (:id, :owner_user_id)"
            ),
            {"id": session_id.hex, "owner_user_id": owner_user_id},
        )
        connection.execute(
            text(
                "INSERT INTO csv_import_rows "
                "(id, session_id, row_number, confidence) "
                "VALUES (:id, :session_id, :row_number, :confidence)"
            ),
            [
                {
                    "id": UUID(int=100 + index).hex,
                    "session_id": session_id.hex,
                    "row_number": index,
                    "confidence": confidence,
                }
                for index, confidence in enumerate((0.90, 0.85, 0.70, 0.69), start=1)
            ],
        )
        database = _SqliteFilterDatabase(
            connection,
            session_id=session_id,
            owner_user_id=owner_user_id,
        )

        @asynccontextmanager
        async def fake_session_scope():
            yield database

        monkeypatch.setattr(store_module, "session_scope", fake_session_scope)
        store = PostgresCsvImportStore()
        pages = {
            band: await store.list_rows(
                session_id=session_id,
                owner_user_id=owner_user_id,
                page=1,
                page_size=25,
                confidence=band,
            )
            for band in ("high", "medium", "low")
        }

    assert pages["high"] is not None
    assert pages["medium"] is not None
    assert pages["low"] is not None
    assert pages["high"].total == 1
    assert pages["medium"].total == 2
    assert pages["low"].total == 1


@pytest.mark.parametrize(
    "status",
    [CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED],
)
@pytest.mark.parametrize("operation", ["decisions", "mapping"])
async def test_in_memory_store_rejects_edits_after_approval(
    status: CsvImportStatus,
    operation: str,
) -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=10)
    owner_user_id = "approved-owner"
    session = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=status,
    )
    await store.create_session(session, raw_bytes=b"date,amount\n")

    with pytest.raises(
        CsvImportStateError,
        match="CSV import cannot be edited after approval",
    ):
        if operation == "decisions":
            await store.apply_row_decisions(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=session.version,
                decisions={},
            )
        else:
            await store.update_mapping(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=session.version,
                mapping={"date": {"column": "Date"}},
            )

    stored = await store.get_session(
        session_id=session_id,
        owner_user_id=owner_user_id,
    )
    assert stored is not None
    assert stored.status is status
    assert stored.version == session.version
    assert stored.mapping == session.mapping


async def test_in_memory_store_rejects_mapping_changes_after_partial_posting() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=12)
    owner_user_id = "partial-owner"
    session = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.READY,
    )
    await store.create_session(session, raw_bytes=b"date,amount\n")
    store._rows[session_id] = [
        replace(_row(row_number=1, confidence=1.0), transaction_id=UUID(int=901)),
        _row(row_number=2, confidence=1.0),
    ]

    with pytest.raises(
        CsvImportStateError,
        match="posted rows cannot change their mapping",
    ):
        await store.update_mapping(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=session.version,
            mapping={"date": {"column": "Date"}},
        )

    # Pending rows remain editable; only the mapping/reanalysis boundary is
    # frozen once a ledger transaction has been posted.
    updated = await store.apply_row_decisions(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=session.version,
        decisions={store._rows[session_id][1].id: "exclude"},
    )
    assert updated.counts["committed"] == 1
    assert store._rows[session_id][1].decision == "exclude"


async def test_in_memory_entity_confirmation_rewrites_only_pending_rows() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID(int=14)
    owner_user_id = "partial-owner"
    session = _session(
        session_id=session_id,
        owner_user_id=owner_user_id,
        status=CsvImportStatus.NEEDS_INPUT,
    )
    await store.create_session(session, raw_bytes=b"date,amount\n")
    unresolved_account = {
        "id": None,
        "name": "New destination",
        "source_value": "new-destination",
        "proposal_key": "account:new-destination",
    }
    posted = replace(
        _row(row_number=1, confidence=1.0),
        normalized_data={"account": unresolved_account},
        transaction_id=UUID(int=903),
    )
    pending = replace(
        _row(row_number=2, confidence=1.0),
        normalized_data={"account": unresolved_account},
    )
    store._rows[session_id] = [posted, pending]

    await store.confirm_accounts(
        session_id=session_id,
        owner_user_id=owner_user_id,
        version=session.version,
        assignments=[
            {
                "source_value": "new-destination",
                "proposal_key": "account:new-destination",
                "name": "New destination",
                "currency": "HKD",
            }
        ],
    )

    assert store._rows[session_id][0].normalized_data["account"]["id"] is None
    assert store._rows[session_id][1].normalized_data["account"]["id"] is not None


async def test_postgres_store_rejects_mapping_after_partial_posting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_id = UUID(int=13)
    session_row = SimpleNamespace(
        id=session_id,
        owner_user_id="partial-owner",
        version=3,
        status=CsvImportStatus.READY.value,
    )

    class _PartiallyPostedDatabase:
        def __init__(self) -> None:
            self.calls = 0

        async def scalar(self, _statement):
            self.calls += 1
            return session_row if self.calls == 1 else UUID(int=902)

    database = _PartiallyPostedDatabase()

    @asynccontextmanager
    async def fake_session_scope():
        yield database

    monkeypatch.setattr(store_module, "session_scope", fake_session_scope)

    store = PostgresCsvImportStore()
    with pytest.raises(
        CsvImportStateError,
        match="posted rows cannot change",
    ):
        await store.update_mapping(
            session_id=session_id,
            owner_user_id="partial-owner",
            version=3,
            mapping={},
        )


class _LockedSessionDatabase:
    def __init__(self, session_row: SimpleNamespace) -> None:
        self._session_row = session_row

    async def scalar(self, _statement) -> SimpleNamespace:
        return self._session_row


@pytest.mark.parametrize(
    "status",
    [CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED],
)
@pytest.mark.parametrize("operation", ["decisions", "mapping"])
async def test_postgres_store_rejects_edits_after_approval(
    monkeypatch: pytest.MonkeyPatch,
    status: CsvImportStatus,
    operation: str,
) -> None:
    session_id = UUID(int=11)
    owner_user_id = "approved-owner"
    session_row = SimpleNamespace(
        id=session_id,
        owner_user_id=owner_user_id,
        version=3,
        status=status.value,
    )
    database = _LockedSessionDatabase(session_row)

    @asynccontextmanager
    async def fake_session_scope():
        yield database

    monkeypatch.setattr(store_module, "session_scope", fake_session_scope)
    store = PostgresCsvImportStore()

    with pytest.raises(
        CsvImportStateError,
        match="CSV import cannot be edited after approval",
    ):
        if operation == "decisions":
            await store.apply_row_decisions(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=session_row.version,
                decisions={},
            )
        else:
            await store.update_mapping(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=session_row.version,
                mapping={"date": {"column": "Date"}},
            )

    assert session_row.status == status.value
    assert session_row.version == 3
