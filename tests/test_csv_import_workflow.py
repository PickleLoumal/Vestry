from __future__ import annotations

from types import SimpleNamespace

from vestry.imports import workflow as workflow_module
from vestry.imports.contracts import CsvImportStatus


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

    monkeypatch.setattr(workflow_module, "PostgresCsvImportStore", RecordingStore)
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
