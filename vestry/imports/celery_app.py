"""Celery application for isolated CSV import workers."""

from __future__ import annotations

from celery import Celery

from vestry.config import Settings, get_settings

CSV_IMPORT_QUEUE = "csv_import"
CSV_IMPORT_TASK_PATTERN = "vestry.imports.tasks.*"


def create_csv_import_celery_app(settings: Settings | None = None) -> Celery:
    """Build the CSV import worker app without importing the FastAPI app."""
    resolved_settings = settings or get_settings()
    app = Celery(
        "vestry.csv_import",
        broker=resolved_settings.celery_broker_url,
        backend=resolved_settings.celery_result_backend,
    )
    app.conf.update(
        accept_content=["json"],
        broker_connection_retry_on_startup=True,
        result_expires=resolved_settings.celery_result_expires_seconds,
        result_serializer="json",
        task_serializer="json",
        task_acks_late=True,
        task_default_queue=CSV_IMPORT_QUEUE,
        task_reject_on_worker_lost=True,
        task_routes={CSV_IMPORT_TASK_PATTERN: {"queue": CSV_IMPORT_QUEUE}},
        task_soft_time_limit=(
            resolved_settings.csv_import_task_soft_time_limit_seconds
        ),
        task_time_limit=resolved_settings.csv_import_task_time_limit_seconds,
        worker_prefetch_multiplier=1,
        beat_schedule={
            "csv-import-clean-expired-raw-data": {
                "task": "vestry.imports.tasks.cleanup_expired_raw_data",
                "schedule": 3600.0,
            }
        },
    )
    app.autodiscover_tasks(["vestry.imports"])
    return app


celery_app = create_csv_import_celery_app()

__all__ = ["CSV_IMPORT_QUEUE", "celery_app", "create_csv_import_celery_app"]
