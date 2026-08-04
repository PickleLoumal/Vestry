from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace
from uuid import UUID

from vestry.imports import workflow as workflow_module
from vestry.imports.contracts import CsvImportStatus
from vestry.imports.review_resolver import CsvReviewResolutionResult
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    resolve,
)


async def test_review_resolution_workflow_honors_actor_csv_model_preference(
    monkeypatch,
) -> None:
    completed_with: dict = {}
    capacity_with: dict = {}
    terminal_events: list[dict] = []
    row_events: list[dict] = []
    resolved_row_id = UUID("00000000-0000-0000-0000-000000000125")

    class RecordingStore:
        async def mark_review_resolution_working(self, **_kwargs):
            return SimpleNamespace(
                base_session_version=4,
                selected_row_ids=(resolved_row_id,),
            )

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

        async def record_review_resolution_row(self, **kwargs):
            row_events.append({"store": kwargs})

        async def complete_review_resolution_run(self, **kwargs):
            completed_with.update(kwargs)
            return SimpleNamespace(
                status=SimpleNamespace(value="ready"),
                items=(),
                provider=kwargs["provider"],
                model=kwargs["model"],
                token_usage=kwargs["token_usage"],
            )

    async def load_preferences(_owner_user_id: str) -> UserModelPreferences:
        return UserModelPreferences(
            overrides={
                ModelSlot.CSV_IMPORT: SlotOverride(
                    provider="glm",
                    model="glm-5.1",
                    enabled=True,
                )
            }
        )

    class RecordingResolver:
        def __init__(self) -> None:
            binding = resolve(ModelSlot.CSV_IMPORT)
            self.provider = binding.provider
            self.model = binding.model

        async def close(self) -> None:
            return None

    async def resolve_rows(**kwargs):
        assert kwargs["runtime"].model == "glm-5.1"
        await kwargs["on_row_resolution"](resolved_row_id, (), "ready")
        return CsvReviewResolutionResult(
            items=(),
            row_statuses={str(resolved_row_id): "ready"},
            trajectory=({"kind": "decision_validation", "row": "r0", "valid": True},),
        )

    @asynccontextmanager
    async def capacity(**kwargs):
        capacity_with.update(kwargs)
        yield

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
        async def publish_row(self, **kwargs):
            row_events.append({"event": kwargs})

        async def publish_terminal(self, **kwargs):
            terminal_events.append(kwargs)
            raise ConnectionError("transport unavailable after durable completion")

    monkeypatch.setattr(
        workflow_module,
        "get_csv_review_resolution_event_bus",
        lambda: RecordingEventBus(),
    )

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "load_actor_model_preferences",
        load_preferences,
    )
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
    monkeypatch.setattr(workflow_module, "_csv_review_resolver_capacity", capacity)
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

    result = await workflow_module.run_csv_review_resolution(
        run_id="00000000-0000-0000-0000-000000000124",
        session_id="00000000-0000-0000-0000-000000000123",
        owner_user_id="owner-7",
    )

    assert result["status"] == "ready"
    assert capacity_with == {"provider": "glm", "model": "glm-5.1"}
    assert completed_with["provider"] == "glm"
    assert completed_with["model"] == "glm-5.1"
    assert completed_with["token_usage"]["input_tokens"] == 12
    assert completed_with["token_usage"]["resolved_rows"] == 1
    assert completed_with["token_usage"]["first_row_resolution_ms"] >= 0
    assert completed_with["trajectory"][0]["kind"] == "decision_validation"
    assert completed_with["prompt_version"]
    assert terminal_events == [
        {
            "run_id": UUID("00000000-0000-0000-0000-000000000124"),
            "session_id": UUID("00000000-0000-0000-0000-000000000123"),
            "status": "ready",
        }
    ]
    assert [next(iter(event)) for event in row_events] == ["store", "event"]


async def test_commit_workflow_constructs_writer_with_current_identity_contract(
    monkeypatch,
) -> None:
    writer_owner_ids: list[str] = []

    class RecordingStore:
        async def get_rows_by_numbers(self, **_kwargs):
            return {}

    class RecordingTransactionWriter:
        def __init__(self, *, owner_user_id: str) -> None:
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
        "TransactionWriteService",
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
        "TransactionWriteService",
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
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "needs_input",
        "version": 4,
        "committed": 0,
        "proposal_groups": 0,
    }
    assert recurring_called is False


async def test_analysis_workflow_persists_unexpected_worker_failure(
    monkeypatch,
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
            raise RuntimeError("unexpected analysis failure")

    async def load_preferences(_owner_user_id: str) -> UserModelPreferences:
        return UserModelPreferences()

    async def load_credentials(_owner_user_id: str):
        return {}

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "load_actor_model_preferences",
        load_preferences,
    )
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
        session_id="00000000-0000-0000-0000-000000000123",
        version=3,
        owner_user_id="owner-7",
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "failed",
        "error": "unexpected analysis failure",
    }
    assert failures == [
        {
            "session_id": workflow_module.UUID("00000000-0000-0000-0000-000000000123"),
            "owner_user_id": "owner-7",
            "version": 3,
            "operation": "analysis",
            "error": "unexpected analysis failure",
        }
    ]


async def test_commit_workflow_persists_unexpected_worker_failure(monkeypatch) -> None:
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
            raise TypeError("unexpected commit failure")

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
    monkeypatch.setattr(
        workflow_module,
        "TransactionWriteService",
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
    )

    assert result == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "status": "failed",
        "error": "unexpected commit failure",
    }
    assert failures == [
        {
            "session_id": workflow_module.UUID("00000000-0000-0000-0000-000000000123"),
            "owner_user_id": "owner-7",
            "version": 3,
            "operation": "commit",
            "error": "unexpected commit failure",
        }
    ]
