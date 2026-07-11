"""Celery dispatch boundary for CSV import workflows."""

from __future__ import annotations

from celery import Celery

from vestry.imports.celery_app import celery_app

ANALYZE_IMPORT_TASK = "vestry.imports.tasks.analyze_import_session"
COMMIT_IMPORT_TASK = "vestry.imports.tasks.commit_import_session"


class CeleryCsvImportTaskDispatcher:
    def __init__(self, app: Celery | None = None) -> None:
        self._app = app or celery_app

    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str:
        result = self._app.send_task(
            ANALYZE_IMPORT_TASK,
            kwargs={
                "session_id": session_id,
                "version": version,
                "owner_user_id": owner_user_id,
            },
            queue="csv_import",
        )
        return str(result.id)

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        result = self._app.send_task(
            COMMIT_IMPORT_TASK,
            kwargs={
                "session_id": session_id,
                "version": version,
                "owner_user_id": owner_user_id,
                "idempotency_key": idempotency_key,
            },
            queue="csv_import",
        )
        return str(result.id)
