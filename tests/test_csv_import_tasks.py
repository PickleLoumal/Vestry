from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.config import Settings
from vestry.imports import dispatch as dispatch_module
from vestry.imports.dispatch import (
    ANALYZE_IMPORT_TASK,
    REVIEW_RESOLUTION_TASK,
    CeleryCsvImportTaskDispatcher,
    LocalCsvImportTaskDispatcher,
    create_csv_import_task_dispatcher,
)


class RecordingCeleryApp:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_task(
        self,
        name: str,
        *,
        kwargs: dict,
        queue: str,
        task_id: str | None = None,
    ):
        call = {"name": name, "kwargs": kwargs, "queue": queue}
        if task_id is not None:
            call["task_id"] = task_id
        self.sent.append(call)
        return SimpleNamespace(id=task_id or "celery-task-42")


class RecordingRecoveryStore:
    def __init__(self) -> None:
        self.stale_before: list[datetime] = []

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int:
        self.stale_before.append(stale_before)
        return 2


async def test_dispatcher_sends_owner_scoped_analysis_to_csv_queue() -> None:
    app = RecordingCeleryApp()
    dispatcher = CeleryCsvImportTaskDispatcher(app=app)  # type: ignore[arg-type]

    task_id = await dispatcher.enqueue_analysis(
        "00000000-0000-0000-0000-000000000123",
        3,
        "owner-7",
    )

    assert task_id == "celery-task-42"
    assert app.sent == [
        {
            "name": ANALYZE_IMPORT_TASK,
            "kwargs": {
                "session_id": "00000000-0000-0000-0000-000000000123",
                "version": 3,
                "owner_user_id": "owner-7",
            },
            "queue": "csv_import",
        }
    ]


async def test_dispatcher_preserves_claimed_review_resolution_task_id() -> None:
    app = RecordingCeleryApp()
    dispatcher = CeleryCsvImportTaskDispatcher(app=app)  # type: ignore[arg-type]

    task_id = await dispatcher.enqueue_review_resolution(
        "00000000-0000-0000-0000-000000000124",
        "00000000-0000-0000-0000-000000000123",
        "owner-7",
        "resolution-task-42",
    )

    assert task_id == "resolution-task-42"
    assert app.sent == [
        {
            "name": REVIEW_RESOLUTION_TASK,
            "kwargs": {
                "run_id": "00000000-0000-0000-0000-000000000124",
                "session_id": "00000000-0000-0000-0000-000000000123",
                "owner_user_id": "owner-7",
            },
            "queue": "csv_import",
            "task_id": "resolution-task-42",
        }
    ]


async def test_local_dispatcher_runs_analysis_without_celery(monkeypatch) -> None:
    completed = asyncio.Event()
    received: dict[str, object] = {}

    async def run_analysis(**kwargs) -> dict[str, object]:
        assert (
            kwargs.pop("market_data_provider") is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )
        assert (
            kwargs.pop("model_preferences_repository")
            is EMPTY_MODEL_PREFERENCES_REPOSITORY
        )
        received.update(kwargs)
        completed.set()
        return {"status": "ready"}

    monkeypatch.setattr("vestry.imports.workflow.run_csv_import_analysis", run_analysis)
    dispatcher = LocalCsvImportTaskDispatcher(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        recovery_store=RecordingRecoveryStore(),  # type: ignore[arg-type]
    )

    task_id = await dispatcher.enqueue_analysis(
        "00000000-0000-0000-0000-000000000123",
        3,
        "owner-7",
    )
    await asyncio.wait_for(completed.wait(), timeout=1)

    assert UUID(task_id)
    assert received == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "version": 3,
        "owner_user_id": "owner-7",
    }


async def test_local_dispatcher_recovers_previous_process_jobs_once() -> None:
    store = RecordingRecoveryStore()
    dispatcher = LocalCsvImportTaskDispatcher(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        recovery_store=store,  # type: ignore[arg-type]
    )
    before = datetime.now(UTC)

    await dispatcher.prepare()
    await dispatcher.prepare()

    after = datetime.now(UTC)
    assert len(store.stale_before) == 1
    assert before <= store.stale_before[0] <= after


async def test_local_dispatcher_enqueues_commit_without_waiting_for_workflow(
    monkeypatch,
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    completed = asyncio.Event()
    received: dict[str, object] = {}

    async def run_commit(**kwargs) -> dict[str, object]:
        assert (
            kwargs.pop("market_data_provider") is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )
        received.update(kwargs)
        started.set()
        await release.wait()
        completed.set()
        return {"status": "committed"}

    monkeypatch.setattr("vestry.imports.workflow.run_csv_import_commit", run_commit)
    dispatcher = LocalCsvImportTaskDispatcher(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        recovery_store=RecordingRecoveryStore(),  # type: ignore[arg-type]
    )

    task_id = await dispatcher.enqueue_commit(
        "00000000-0000-0000-0000-000000000123",
        3,
        "owner-7",
        "approve-42",
    )

    assert UUID(task_id)
    assert not completed.is_set()

    await asyncio.wait_for(started.wait(), timeout=1)
    assert not completed.is_set()
    assert received == {
        "session_id": "00000000-0000-0000-0000-000000000123",
        "version": 3,
        "owner_user_id": "owner-7",
        "idempotency_key": "approve-42",
    }

    release.set()
    await asyncio.wait_for(completed.wait(), timeout=1)


def test_dispatcher_factory_uses_local_runtime_without_broker() -> None:
    local = create_csv_import_task_dispatcher(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        resolved_settings=Settings(_env_file=[], runtime_mode="local_app"),
    )
    server = create_csv_import_task_dispatcher(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        resolved_settings=Settings(_env_file=[], runtime_mode="server"),
    )

    assert isinstance(local, LocalCsvImportTaskDispatcher)
    assert isinstance(server, CeleryCsvImportTaskDispatcher)


def test_worker_registers_analysis_and_cleanup_tasks() -> None:
    from vestry.imports.celery_app import celery_app
    from vestry.imports.tasks import (
        ANALYZE_TASK_NAME,
        CLEANUP_TASK_NAME,
        COMMIT_TASK_NAME,
    )

    assert ANALYZE_TASK_NAME in celery_app.tasks
    assert COMMIT_TASK_NAME in celery_app.tasks
    assert CLEANUP_TASK_NAME in celery_app.tasks
