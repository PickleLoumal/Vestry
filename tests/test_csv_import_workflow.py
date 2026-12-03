from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
import structlog

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import (
    EMPTY_MODEL_PREFERENCES_REPOSITORY,
    StaticModelPreferencesRepository,
)
from vestry.imports import workflow as workflow_module
from vestry.imports.contracts import CsvImportStatus
from vestry.imports.errors import CsvImportStateError, CsvReviewResolutionLeaseConflict
from vestry.imports.parser import CsvImportParseError, CsvParseErrorCode
from vestry.imports.review_resolution_events import (
    CsvReviewResolutionTransportError,
)
from vestry.imports.review_resolver import CsvReviewResolutionResult
from vestry.logging import _wrap_for_formatter
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
)


@pytest.fixture
def workflow_logs(monkeypatch, caplog):
    logger = structlog.wrap_logger(
        logging.getLogger("test.csv.workflow"), processors=[_wrap_for_formatter]
    )
    monkeypatch.setattr(workflow_module, "logger", logger)
    return caplog


async def test_review_resolution_workflow_honors_actor_csv_model_preference(
    monkeypatch,
) -> None:
    completed_with: dict = {}
    working_with: dict = {}
    result_events: list[object] = []
    persisted_results: list[dict] = []
    heartbeats: list[dict] = []
    lease_signals: list[dict] = []
    resolved_row_id = UUID("00000000-0000-0000-0000-000000000125")

    class RecordingStore:
        async def mark_review_resolution_working(self, **kwargs):
            working_with.update(kwargs)
            return SimpleNamespace(
                id=UUID("00000000-0000-0000-0000-000000000124"),
                session_id=UUID("00000000-0000-0000-0000-000000000123"),
                base_session_version=4,
                selected_row_ids=(resolved_row_id,),
                provider="glm",
                model="glm-5.1",
                provider_mode="responses",
                lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
            )

        async def heartbeat_review_resolution_run(self, **kwargs):
            heartbeats.append(kwargs)
            return datetime.now(UTC) + timedelta(minutes=2)

        async def get_session(self, **_kwargs):
            return SimpleNamespace(
                version=4,
                ledger_id="ledger-1",
                account_matches=(),
                category_matches=(),
                mapping={},
            )

        async def get_rows_by_ids(self, **_kwargs):
            return {}

        async def record_review_resolution_result(self, **kwargs):
            persisted_results.append(kwargs)
            return SimpleNamespace(
                run_id=UUID("00000000-0000-0000-0000-000000000124"),
                session_id=UUID("00000000-0000-0000-0000-000000000123"),
                provider="glm",
                model="glm-5.1",
                affected_row_ids=kwargs["affected_row_ids"],
                items=kwargs["items"],
                row_statuses=kwargs["row_statuses"],
                resolution_status_counts={"ready": 1},
                persisted_at=datetime.now(UTC),
            )

        async def complete_review_resolution_run(self, **kwargs):
            completed_with.update(kwargs)
            return SimpleNamespace(
                status=SimpleNamespace(value="ready"),
                items=(),
                provider="glm",
                model="glm-5.1",
                token_usage=kwargs["token_usage"],
            )

    model_preferences_repository = StaticModelPreferencesRepository(
        UserModelPreferences(
            overrides={
                ModelSlot.CSV_IMPORT: SlotOverride(
                    provider="glm", model="glm-5.1", enabled=True
                )
            },
        )
    )

    class RecordingResolver:
        def __init__(self, *, provider: str, model: str, mode: str) -> None:
            self.provider = provider
            self.model = model
            self.mode = mode

        async def close(self) -> None:
            return None

    async def resolve_rows(**kwargs):
        assert kwargs["runtime"].model == "glm-5.1"
        await asyncio.sleep(0.02)
        await kwargs["on_resolution_result"](
            affected_row_ids=(resolved_row_id,),
            items=(),
            row_statuses={str(resolved_row_id): "ready"},
        )
        return CsvReviewResolutionResult(
            items=(),
            row_statuses={str(resolved_row_id): "ready"},
            trajectory=({"kind": "decision_validation", "row": "r0", "valid": True},),
        )

    @contextmanager
    def scope(_value):
        yield

    async def load_credentials(_owner_user_id: str):
        return {}

    async def load_context(_owner_user_id: str, _ledger_id):
        return None

    async def summarize_usage(**kwargs):
        assert kwargs == {
            "user_id": "owner-7",
            "run_id": "00000000-0000-0000-0000-000000000124",
            "session_id": "00000000-0000-0000-0000-000000000123",
        }
        return {"input_tokens": 12, "output_tokens": 4}

    class RecordingEventBus:
        async def publish_lease_signal(self, **kwargs):
            lease_signals.append(kwargs)

        async def publish_resolution_result(self, update):
            result_events.append(update)
            return {"published_at": datetime.now(UTC).isoformat()}

    monkeypatch.setattr(
        workflow_module,
        "get_csv_review_resolution_event_bus",
        lambda: RecordingEventBus(),
    )

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "load_actor_provider_credentials",
        load_credentials,
    )
    monkeypatch.setattr(workflow_module, "provider_credentials_scope", scope)
    monkeypatch.setattr(workflow_module, "ledger_owner_scope", scope)
    monkeypatch.setattr(
        workflow_module,
        "ConfiguredCsvResolutionRuntime",
        RecordingResolver,
    )
    monkeypatch.setattr(workflow_module, "resolve_selected_review_rows", resolve_rows)
    monkeypatch.setattr(
        workflow_module,
        "load_csv_import_analysis_context",
        load_context,
    )
    monkeypatch.setattr(
        workflow_module,
        "summarize_ai_usage_for_run",
        summarize_usage,
    )
    monkeypatch.setattr(
        workflow_module,
        "_REVIEW_RESOLUTION_HEARTBEAT_SECONDS",
        0.005,
    )

    result = await workflow_module.run_csv_review_resolution(
        model_preferences_repository=model_preferences_repository,
        run_id="00000000-0000-0000-0000-000000000124",
        session_id="00000000-0000-0000-0000-000000000123",
        owner_user_id="owner-7",
    )

    assert result["status"] == "ready"
    delivery_lease_owner = working_with["lease_owner"]
    assert str(UUID(delivery_lease_owner)) == delivery_lease_owner
    assert delivery_lease_owner != "00000000-0000-0000-0000-000000000124"
    assert "provider" not in completed_with
    assert "model" not in completed_with
    assert "prompt_version" not in completed_with
    assert completed_with["token_usage"]["input_tokens"] == 12
    assert completed_with["token_usage"]["resolved_rows"] == 1
    assert completed_with["token_usage"]["first_row_resolution_ms"] >= 0
    assert completed_with["trajectory"][0]["kind"] == "decision_validation"
    assert persisted_results == [
        {
            "run_id": UUID("00000000-0000-0000-0000-000000000124"),
            "owner_user_id": "owner-7",
            "affected_row_ids": (resolved_row_id,),
            "items": (),
            "row_statuses": {str(resolved_row_id): "ready"},
        }
    ]
    assert len(result_events) == 1
    assert result_events[0].resolution_status_counts == {"ready": 1}
    assert heartbeats
    assert len(lease_signals) == len(heartbeats) + 1
    assert all(
        value
        == {
            "run_id": UUID("00000000-0000-0000-0000-000000000124"),
            "owner_user_id": "owner-7",
            "lease_owner": delivery_lease_owner,
        }
        for value in heartbeats
    )


async def test_review_resolution_heartbeat_loss_cancels_the_provider_operation(
    monkeypatch,
) -> None:
    cancelled = False

    class LostLeaseStore:
        async def heartbeat_review_resolution_run(self, **_kwargs):
            raise RuntimeError("review lease lost")

    class RecordingEventBus:
        async def publish_lease_signal(self, **_kwargs):
            return None

    async def provider_operation():
        nonlocal cancelled
        try:
            await asyncio.Event().wait()
        finally:
            cancelled = True

    monkeypatch.setattr(
        workflow_module,
        "_REVIEW_RESOLUTION_HEARTBEAT_SECONDS",
        0.001,
    )

    try:
        await workflow_module._await_with_review_resolution_heartbeat(
            store=LostLeaseStore(),
            run_id=UUID("00000000-0000-0000-0000-000000000124"),
            owner_user_id="owner-7",
            lease_owner="00000000-0000-0000-0000-000000000124",
            session_id=UUID("00000000-0000-0000-0000-000000000123"),
            event_bus=RecordingEventBus(),
            operation=provider_operation(),
        )
    except RuntimeError as exc:
        assert str(exc) == "review lease lost"
    else:
        raise AssertionError("Lease loss must fail the provider operation")

    assert cancelled is True


async def test_duplicate_review_delivery_is_ignored_before_provider_start(
    monkeypatch,
) -> None:
    provider_started = False

    class ClaimedStore:
        async def mark_review_resolution_working(self, **_kwargs):
            raise CsvReviewResolutionLeaseConflict("already claimed")

        async def fail_review_resolution_run(self, **_kwargs):
            raise AssertionError("A duplicate delivery must not fail the active run")

    class ForbiddenResolver:
        def __init__(self, **_kwargs):
            nonlocal provider_started
            provider_started = True

    async def return_none(*_args, **_kwargs):
        return None

    @contextmanager
    def scope(*_args, **_kwargs):
        yield

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", ClaimedStore)
    monkeypatch.setattr(
        workflow_module,
        "ConfiguredCsvResolutionRuntime",
        ForbiddenResolver,
    )
    monkeypatch.setattr(
        workflow_module,
        "load_actor_provider_credentials",
        return_none,
    )
    monkeypatch.setattr(workflow_module, "preferences_scope", scope)
    monkeypatch.setattr(workflow_module, "provider_credentials_scope", scope)
    monkeypatch.setattr(workflow_module, "ledger_owner_scope", scope)

    result = await workflow_module.run_csv_review_resolution(
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        run_id="00000000-0000-0000-0000-000000000124",
        session_id="00000000-0000-0000-0000-000000000123",
        owner_user_id="owner-7",
    )

    assert result == {
        "run_id": "00000000-0000-0000-0000-000000000124",
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "duplicate_delivery_ignored",
    }
    assert provider_started is False


async def test_review_resolution_transport_failure_terminalizes_the_run(
    monkeypatch,
    workflow_logs,
) -> None:
    resolved_row_id = UUID("00000000-0000-0000-0000-000000000135")
    persisted = False
    failed_with: dict = {}
    resolver_closed = False

    class RecordingStore:
        async def mark_review_resolution_working(self, **_kwargs):
            return SimpleNamespace(
                id=UUID("00000000-0000-0000-0000-000000000134"),
                session_id=UUID("00000000-0000-0000-0000-000000000133"),
                base_session_version=2,
                selected_row_ids=(resolved_row_id,),
                provider="qwen",
                model="qwen3.6-plus",
                provider_mode="responses",
                lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
            )

        async def heartbeat_review_resolution_run(self, **_kwargs):
            return datetime.now(UTC) + timedelta(minutes=2)

        async def get_session(self, **_kwargs):
            return SimpleNamespace(
                version=2,
                ledger_id="ledger-1",
                account_matches=(),
                category_matches=(),
                mapping={},
            )

        async def get_rows_by_ids(self, **_kwargs):
            return {}

        async def record_review_resolution_result(self, **kwargs):
            nonlocal persisted
            persisted = True
            return SimpleNamespace(
                run_id=UUID("00000000-0000-0000-0000-000000000134"),
                session_id=UUID("00000000-0000-0000-0000-000000000133"),
                provider="qwen",
                model="qwen3.6-plus",
                affected_row_ids=kwargs["affected_row_ids"],
                items=kwargs["items"],
                row_statuses=kwargs["row_statuses"],
                resolution_status_counts={"ready": 1},
                persisted_at=datetime.now(UTC),
            )

        async def complete_review_resolution_run(self, **_kwargs):
            raise AssertionError("A transport-failed run cannot complete as ready")

        async def fail_review_resolution_run(self, **kwargs):
            failed_with.update(kwargs)
            return SimpleNamespace(
                id=UUID("00000000-0000-0000-0000-000000000134"),
                session_id=UUID("00000000-0000-0000-0000-000000000133"),
                selected_row_ids=(resolved_row_id,),
                items=(),
                row_statuses={str(resolved_row_id): "ready"},
                resolution_status_counts={"resolved": 1},
                provider="qwen",
                model="qwen3.6-plus",
                updated_at=datetime.now(UTC),
                status=SimpleNamespace(value="failed"),
            )

    class RecordingResolver:
        def __init__(self, *, provider: str, model: str, mode: str) -> None:
            self.provider = provider
            self.model = model
            self.mode = mode

        async def close(self) -> None:
            nonlocal resolver_closed
            resolver_closed = True

    class FailingEventBus:
        async def publish_lease_signal(self, **_kwargs):
            return None

        async def publish_resolution_result(self, _update):
            raise CsvReviewResolutionTransportError("Redis publish timed out after 1s")

    async def resolve_rows(**kwargs):
        await kwargs["on_resolution_result"](
            affected_row_ids=(resolved_row_id,),
            items=(),
            row_statuses={str(resolved_row_id): "ready"},
        )
        raise AssertionError("Transport failure must stop the resolver")

    async def return_none(*_args, **_kwargs):
        return None

    @contextmanager
    def scope(*_args, **_kwargs):
        yield

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "get_csv_review_resolution_event_bus",
        lambda: FailingEventBus(),
    )
    monkeypatch.setattr(
        workflow_module,
        "ConfiguredCsvResolutionRuntime",
        RecordingResolver,
    )
    monkeypatch.setattr(workflow_module, "resolve_selected_review_rows", resolve_rows)
    monkeypatch.setattr(
        workflow_module,
        "load_actor_provider_credentials",
        return_none,
    )
    monkeypatch.setattr(
        workflow_module,
        "load_csv_import_analysis_context",
        return_none,
    )
    monkeypatch.setattr(workflow_module, "preferences_scope", scope)
    monkeypatch.setattr(workflow_module, "provider_credentials_scope", scope)
    monkeypatch.setattr(workflow_module, "ledger_owner_scope", scope)
    monkeypatch.setattr(workflow_module, "ai_usage_scope", scope)

    result = await workflow_module.run_csv_review_resolution(
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        run_id="00000000-0000-0000-0000-000000000134",
        session_id="00000000-0000-0000-0000-000000000133",
        owner_user_id="owner-9",
    )

    assert persisted is True
    assert resolver_closed is True
    assert result["status"] == "failed"
    assert result["error"] == (
        "CSV review result was persisted but could not be delivered"
    )
    assert failed_with["run_id"] == UUID("00000000-0000-0000-0000-000000000134")
    assert failed_with["error"] == result["error"]
    errors = [r for r in workflow_logs.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert errors[0].msg["event"] == "csv_review_resolution_failed"
    assert isinstance(errors[0].exc_info[1], CsvReviewResolutionTransportError)
    assert errors[0].exc_info[1].__cause__ is not None


async def test_commit_workflow_constructs_writer_with_current_identity_contract(
    monkeypatch,
) -> None:
    writer_owner_ids: list[str] = []

    class RecordingStore:
        async def get_rows_by_numbers(self, **_kwargs):
            return {}

    class RecordingTransactionWriter:
        def __init__(
            self,
            *,
            market_data_provider: object,
            owner_user_id: str,
        ) -> None:
            assert market_data_provider is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            writer_owner_ids.append(owner_user_id)

    class RecordingCommitService:
        def __init__(self, *, store, transaction_writer) -> None:
            assert isinstance(store, RecordingStore)
            assert isinstance(transaction_writer, RecordingTransactionWriter)

        async def commit_import(self, **_kwargs):
            return SimpleNamespace(
                status=CsvImportStatus.COMMITTED,
                version=4,
                counts={"committed": 2},
            )

    async def no_recurring_proposals(**_kwargs):
        return SimpleNamespace(proposal_groups=(), warnings=())

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "LedgerTransactionModule",
        RecordingTransactionWriter,
    )
    monkeypatch.setattr(
        workflow_module,
        "CsvImportCommitService",
        RecordingCommitService,
    )
    monkeypatch.setattr(
        workflow_module,
        "recurring_candidate_row_numbers",
        lambda _session: set(),
    )
    monkeypatch.setattr(
        workflow_module,
        "create_csv_recurring_proposals",
        no_recurring_proposals,
    )

    result = await workflow_module.run_csv_import_commit(
        session_id="00000000-0000-0000-0000-000000000123",
        version=3,
        owner_user_id="owner-7",
        idempotency_key="commit-key",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert writer_owner_ids == ["owner-7"]
    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "committed",
        "version": 4,
        "committed": 2,
        "proposal_groups": 0,
    }


async def test_commit_workflow_returns_preflight_blocks_to_review(monkeypatch) -> None:
    recurring_called = False

    class RecordingStore:
        async def get_rows_by_numbers(self, **_kwargs):
            return {}

    class RecordingTransactionWriter:
        def __init__(self, **_kwargs) -> None:
            pass

    class PreflightBlockingCommitService:
        def __init__(self, **_kwargs) -> None:
            pass

        async def commit_import(self, **_kwargs):
            return SimpleNamespace(
                status=CsvImportStatus.NEEDS_INPUT,
                version=4,
                counts={"committed": 0},
            )

    async def recurring_should_not_run(**_kwargs):
        nonlocal recurring_called
        recurring_called = True
        return SimpleNamespace(proposal_groups=(), warnings=())

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "LedgerTransactionModule",
        RecordingTransactionWriter,
    )
    monkeypatch.setattr(
        workflow_module,
        "CsvImportCommitService",
        PreflightBlockingCommitService,
    )
    monkeypatch.setattr(
        workflow_module,
        "recurring_candidate_row_numbers",
        lambda _session: set(),
    )
    monkeypatch.setattr(
        workflow_module,
        "create_csv_recurring_proposals",
        recurring_should_not_run,
    )

    result = await workflow_module.run_csv_import_commit(
        session_id="00000000-0000-0000-0000-000000000123",
        version=3,
        owner_user_id="owner-7",
        idempotency_key="commit-key",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "needs_input",
        "version": 4,
        "committed": 0,
        "proposal_groups": 0,
    }
    assert recurring_called is False


@pytest.mark.parametrize(
    "error,event,level",
    [
        (
            RuntimeError("unexpected analysis failure"),
            "csv_import_analysis_failed",
            logging.ERROR,
        ),
        (
            CsvImportParseError(CsvParseErrorCode.EMPTY_FILE, "Empty CSV"),
            "csv_import_parse_failed",
            logging.WARNING,
        ),
    ],
)
async def test_analysis_workflow_persists_and_classifies_failure(
    monkeypatch,
    workflow_logs,
    error,
    event,
    level,
) -> None:
    failures: list[dict] = []

    class RecordingStore:
        async def mark_failed(self, **kwargs):
            failures.append(kwargs)
            return SimpleNamespace(status=CsvImportStatus.FAILED)

    class CrashingAnalysisService:
        def __init__(self, **_kwargs) -> None:
            pass

        async def analyze_import(self, **_kwargs):
            raise error

    async def load_credentials(_owner_user_id: str):
        return {}

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "load_actor_provider_credentials",
        load_credentials,
    )
    monkeypatch.setattr(
        workflow_module,
        "CsvImportAnalysisService",
        CrashingAnalysisService,
    )

    result = await workflow_module.run_csv_import_analysis(
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        session_id="00000000-0000-0000-0000-000000000123",
        version=3,
        owner_user_id="owner-7",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "failed",
        "error": str(error),
    }
    assert failures == [
        {
            "session_id": workflow_module.UUID("00000000-0000-0000-0000-000000000123"),
            "owner_user_id": "owner-7",
            "version": 3,
            "operation": "analysis",
            "error": str(error),
        }
    ]
    (record,) = [r for r in workflow_logs.records if r.name == "test.csv.workflow"]
    assert (record.levelno, record.msg["event"]) == (level, event)
    assert record.exc_info[1] is error


@pytest.mark.parametrize(
    "error,level",
    [
        (TypeError("unexpected commit failure"), logging.ERROR),
        (CsvImportStateError("CSV import is not being committed"), logging.WARNING),
    ],
)
async def test_commit_workflow_persists_and_classifies_failure(
    monkeypatch,
    workflow_logs,
    error,
    level,
) -> None:
    failures: list[dict] = []

    class RecordingStore:
        async def mark_failed(self, **kwargs):
            failures.append(kwargs)
            return SimpleNamespace(status=CsvImportStatus.FAILED)

    class RecordingTransactionWriter:
        def __init__(self, **_kwargs) -> None:
            pass

    class CrashingCommitService:
        def __init__(self, **_kwargs) -> None:
            pass

        async def commit_import(self, **_kwargs):
            raise error

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "LedgerTransactionModule",
        RecordingTransactionWriter,
    )
    monkeypatch.setattr(
        workflow_module,
        "CsvImportCommitService",
        CrashingCommitService,
    )

    result = await workflow_module.run_csv_import_commit(
        session_id="00000000-0000-0000-0000-000000000123",
        version=3,
        owner_user_id="owner-7",
        idempotency_key="commit-key",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "failed",
        "error": str(error),
    }
    assert failures == [
        {
            "session_id": workflow_module.UUID("00000000-0000-0000-0000-000000000123"),
            "owner_user_id": "owner-7",
            "version": 3,
            "operation": "commit",
            "error": str(error),
        }
    ]
    (record,) = [r for r in workflow_logs.records if r.name == "test.csv.workflow"]
    assert (record.levelno, record.msg["event"]) == (level, "csv_import_commit_failed")
    assert record.exc_info[1] is error


def test_duplicate_evidence_dependencies_do_not_expand_selected_rows():
    from tests.test_csv_import_review_resolver import _row

    row = _row(
        1,
        duplicate={
            "matches": [
                {"transaction_id": "csv-row:1"},
                {"transaction_id": "csv-row:2"},
                {"transaction_id": "ledger-id"},
                {"transaction_id": "csv-row:invalid"},
            ]
        },
    )
    assert workflow_module._review_resolution_dependency_row_numbers((row,), {}) == {2}
