from __future__ import annotations

from uuid import UUID

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.imports.contracts import CsvImportRow, CsvImportStatus
from vestry.imports.parser import parse_csv
from vestry.imports.service import CsvImportService
from vestry.imports.store import InMemoryCsvImportStore


class SwitchableDispatcher:
    def __init__(self, *, fail_analysis: bool = False) -> None:
        self.fail_analysis = fail_analysis
        self.fail_commit = False
        self.analysis_versions: list[int] = []
        self.commit_versions: list[int] = []

    async def enqueue_analysis(
        self,
        _session_id: str,
        _version: int,
        _owner_user_id: str,
    ) -> str:
        self.analysis_versions.append(_version)
        if self.fail_analysis:
            raise ConnectionError("broker unavailable")
        return "analysis-task"

    async def enqueue_commit(
        self,
        _session_id: str,
        _version: int,
        _owner_user_id: str,
        _idempotency_key: str,
    ) -> str:
        self.commit_versions.append(_version)
        if self.fail_commit:
            raise ConnectionError("broker unavailable")
        return "commit-task"


class _SuccessfulWriter:
    async def create(self, _payload: dict) -> dict:
        return {
            "success": True,
            "transaction": {"id": "00000000-0000-0000-0000-000000000777"},
        }


class AckLostCommitDispatcher(SwitchableDispatcher):
    def __init__(self, store: InMemoryCsvImportStore) -> None:
        super().__init__()
        self.store = store

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        await self.store.commit_import(
            session_id=UUID(session_id),
            owner_user_id=owner_user_id,
            version=version,
            idempotency_key=idempotency_key,
            transaction_writer=_SuccessfulWriter(),
        )
        raise ConnectionError("publish acknowledgement lost")


async def _ledger_id(_owner_user_id: str) -> UUID:
    return UUID(int=42)


async def _confirm_required_entities(
    store: InMemoryCsvImportStore,
    session,
):
    accounts_confirmed = await store.confirm_accounts(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
        assignments=[],
    )
    return await store.confirm_categories(
        session_id=accounts_confirmed.id,
        owner_user_id=accounts_confirmed.owner_user_id,
        version=accounts_confirmed.version,
        source="new",
        strategy_id=None,
        tree=[],
    )


async def test_analysis_dispatch_failure_leaves_created_import_retryable() -> None:
    store = InMemoryCsvImportStore()
    dispatcher = SwitchableDispatcher(fail_analysis=True)
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )

    with pytest.raises(ConnectionError, match="broker unavailable"):
        await service.create_import(
            owner_user_id="owner-1",
            filename="statement.csv",
            content_type="text/csv",
            raw_bytes=b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
        )

    (session,) = await store.list_sessions(owner_user_id="owner-1", limit=10)
    assert session.status is CsvImportStatus.FAILED
    assert session.task_id is None
    assert session.allowed_actions == ("retry", "delete_raw_data")
    assert session.last_error == (
        "Unable to queue CSV import analysis: broker unavailable"
    )


async def test_commit_dispatch_failure_releases_committing_claim_for_retry() -> None:
    store = InMemoryCsvImportStore()
    dispatcher = SwitchableDispatcher()
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    created = await service.create_import(
        owner_user_id="owner-1",
        filename="statement.csv",
        content_type="text/csv",
        raw_bytes=b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
    )
    ready = await store.complete_analysis(
        session_id=created.id,
        owner_user_id="owner-1",
        version=created.version,
        profile=parse_csv(
            b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
            filename="statement.csv",
        ),
        schema_fingerprint="d" * 64,
        mapping={},
        status=CsvImportStatus.READY,
        rows=(
            CsvImportRow(
                id=UUID(int=778),
                row_number=1,
                raw_data={},
                normalized_data={
                    "date": "2026-07-01",
                    "description": "Coffee",
                    "amount": 42.0,
                    "currency": "HKD",
                    "transaction_type": "expense",
                    "tags": ["Daily Expenses"],
                    "account": {"id": str(UUID(int=779))},
                    "category": {
                        "id": str(UUID(int=784)),
                        "name": "Coffee",
                        "type": "expense",
                    },
                },
                confidence=1.0,
                decision="include",
                issues=(),
                duplicate=None,
                relationship=None,
                fingerprint="e" * 64,
                transaction_id=None,
            ),
        ),
    )
    assert ready.status is CsvImportStatus.READY
    ready = await _confirm_required_entities(store, ready)
    dispatcher.fail_commit = True

    with pytest.raises(ConnectionError, match="broker unavailable"):
        await service.approve(
            owner_user_id="owner-1",
            session_id=ready.id,
            version=ready.version,
            idempotency_key="approval-1",
        )

    session = await service.get_import(
        owner_user_id="owner-1",
        session_id=ready.id,
    )
    assert session is not None
    assert session.status is CsvImportStatus.FAILED
    assert session.task_id is None
    assert session.allowed_actions == ("retry", "delete_raw_data")
    assert session.last_error == "Unable to queue CSV import commit: broker unavailable"


async def test_background_dispatch_uses_the_claimed_generation() -> None:
    store = InMemoryCsvImportStore()
    dispatcher = SwitchableDispatcher()
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    created = await service.create_import(
        owner_user_id="owner-1",
        filename="statement.csv",
        content_type="text/csv",
        raw_bytes=b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
    )
    ready = await store.complete_analysis(
        session_id=created.id,
        owner_user_id="owner-1",
        version=created.version,
        profile=parse_csv(
            b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
            filename="statement.csv",
        ),
        schema_fingerprint="f" * 64,
        mapping={},
        status=CsvImportStatus.READY,
        rows=(
            CsvImportRow(
                id=UUID(int=780),
                row_number=1,
                raw_data={},
                normalized_data={
                    "date": "2026-07-01",
                    "description": "Coffee",
                    "amount": 42.0,
                    "currency": "HKD",
                    "transaction_type": "expense",
                    "tags": ["Daily Expenses"],
                    "account": {"id": str(UUID(int=781))},
                },
                confidence=1.0,
                decision="include",
                issues=(),
                duplicate=None,
                relationship=None,
                fingerprint="1" * 64,
                transaction_id=None,
            ),
        ),
    )

    queued = await service.reanalyze(
        owner_user_id="owner-1",
        session_id=ready.id,
        version=ready.version,
    )

    assert queued.version == ready.version + 1
    assert dispatcher.analysis_versions[-1] == queued.version


async def test_lost_publish_ack_preserves_completed_commit() -> None:
    store = InMemoryCsvImportStore()
    dispatcher = AckLostCommitDispatcher(store)
    service = CsvImportService(
        store=store,
        task_dispatcher=dispatcher,
        ledger_id_resolver=_ledger_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
    )
    created = await service.create_import(
        owner_user_id="owner-1",
        filename="statement.csv",
        content_type="text/csv",
        raw_bytes=b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
    )
    ready = await store.complete_analysis(
        session_id=created.id,
        owner_user_id="owner-1",
        version=created.version,
        profile=parse_csv(
            b"Date,Description,Amount\n2026-07-01,Coffee,-42.00\n",
            filename="statement.csv",
        ),
        schema_fingerprint="2" * 64,
        mapping={},
        status=CsvImportStatus.READY,
        rows=(
            CsvImportRow(
                id=UUID(int=782),
                row_number=1,
                raw_data={},
                normalized_data={
                    "date": "2026-07-01",
                    "description": "Coffee",
                    "amount": 42.0,
                    "currency": "HKD",
                    "transaction_type": "expense",
                    "tags": ["Daily Expenses"],
                    "account": {"id": str(UUID(int=783))},
                    "category": {
                        "id": str(UUID(int=785)),
                        "name": "Coffee",
                        "type": "expense",
                    },
                },
                confidence=1.0,
                decision="include",
                issues=(),
                duplicate=None,
                relationship=None,
                fingerprint="3" * 64,
                transaction_id=None,
            ),
        ),
    )
    ready = await _confirm_required_entities(store, ready)

    committed = await service.approve(
        owner_user_id="owner-1",
        session_id=ready.id,
        version=ready.version,
        idempotency_key="approval-ack-lost",
    )

    assert committed.status is CsvImportStatus.COMMITTED
    assert committed.last_error is None
