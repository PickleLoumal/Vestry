from __future__ import annotations

from types import SimpleNamespace

from vestry.imports.dispatch import (
    ANALYZE_IMPORT_TASK,
    CeleryCsvImportTaskDispatcher,
)


class RecordingCeleryApp:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_task(self, name: str, *, kwargs: dict, queue: str):
        self.sent.append({"name": name, "kwargs": kwargs, "queue": queue})
        return SimpleNamespace(id="celery-task-42")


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
