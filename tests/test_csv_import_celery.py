from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from vestry.config import Settings
from vestry.imports.celery_app import (
    CSV_IMPORT_QUEUE,
    create_csv_import_celery_app,
)

ROOT = Path(__file__).resolve().parents[1]


def test_csv_import_celery_app_uses_configured_broker_and_dedicated_queue() -> None:
    settings = Settings(
        _env_file=[],
        celery_broker_url="redis://redis.example.test:6379/4",
    )

    app = create_csv_import_celery_app(settings)

    assert app.conf.broker_url == "redis://redis.example.test:6379/4"
    assert app.conf.task_default_queue == CSV_IMPORT_QUEUE == "csv_import"
    assert app.conf.task_routes == {
        "vestry.imports.tasks.*": {"queue": CSV_IMPORT_QUEUE}
    }


def test_csv_import_celery_app_loads_worker_environment(monkeypatch) -> None:
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://redis.example.test:6379/5")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://redis.example.test:6379/6")
    monkeypatch.setenv("CELERY_RESULT_EXPIRES_SECONDS", "600")
    monkeypatch.setenv("CSV_IMPORT_TASK_SOFT_TIME_LIMIT_SECONDS", "51")
    monkeypatch.setenv("CSV_IMPORT_TASK_TIME_LIMIT_SECONDS", "59")

    app = create_csv_import_celery_app(Settings(_env_file=[]))

    assert app.conf.broker_url == "redis://redis.example.test:6379/5"
    assert app.conf.result_backend == "redis://redis.example.test:6379/6"
    assert app.conf.result_expires == 600
    assert app.conf.task_soft_time_limit == 51
    assert app.conf.task_time_limit == 59


def test_csv_import_celery_app_uses_json_and_configured_time_limits() -> None:
    settings = Settings(
        _env_file=[],
        csv_import_task_soft_time_limit_seconds=41,
        csv_import_task_time_limit_seconds=47,
    )

    app = create_csv_import_celery_app(settings)

    assert app.conf.task_serializer == "json"
    assert app.conf.result_serializer == "json"
    assert set(app.conf.accept_content) == {"json"}
    assert app.conf.task_soft_time_limit == 41
    assert app.conf.task_time_limit == 47


def test_default_csv_import_time_limits_allow_slow_deep_ai_review() -> None:
    settings = Settings(_env_file=[])

    assert settings.csv_import_task_soft_time_limit_seconds >= 6900
    assert settings.csv_import_task_time_limit_seconds >= 7200


def test_csv_import_time_limits_reject_hard_limit_before_soft_limit() -> None:
    with pytest.raises(ValidationError, match="must be greater"):
        Settings(
            _env_file=[],
            csv_import_task_soft_time_limit_seconds=60,
            csv_import_task_time_limit_seconds=60,
        )


def test_csv_import_celery_keeps_ephemeral_results_for_workflow_coordination() -> None:
    settings = Settings(
        _env_file=[],
        celery_result_backend="redis://redis.example.test:6379/6",
    )

    app = create_csv_import_celery_app(settings)

    assert app.conf.result_backend == "redis://redis.example.test:6379/6"
    assert app.conf.result_expires == 3600
    assert app.conf.task_ignore_result is False
    assert app.conf.broker_connection_retry_on_startup is True
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1


def test_csv_import_celery_module_does_not_boot_the_web_app() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import vestry.imports.celery_app; "
                "assert 'vestry.presentation.app' not in sys.modules"
            ),
        ],
        check=True,
        cwd=ROOT,
    )


def test_compose_runs_csv_worker_and_beat_against_healthy_redis() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    services = compose["services"]

    assert services["redis"]["healthcheck"]
    assert "redis_data:/data" in services["redis"]["volumes"]

    brain = services["vestry_brain"]
    assert brain["environment"]["CELERY_BROKER_URL"] == "redis://redis:6379/0"
    assert brain["environment"]["CELERY_RESULT_BACKEND"] == "redis://redis:6379/1"
    assert brain["depends_on"]["redis"]["condition"] == "service_healthy"

    worker = services["csv_worker"]
    assert worker["environment"]["CELERY_BROKER_URL"] == "redis://redis:6379/0"
    assert worker["environment"]["CELERY_RESULT_BACKEND"] == ("redis://redis:6379/1")
    assert worker["environment"]["RUNTIME_DB_MODE"] == "local"
    assert worker["environment"]["RUNTIME_DB_LOCAL_DSN"] == (
        "postgresql://vestry:vestry_password@runtime_db:5432/vestry_rag"
    )
    assert worker["depends_on"]["runtime_db"]["condition"] == "service_healthy"
    assert worker["depends_on"]["redis"]["condition"] == "service_healthy"
    assert worker["command"][:4] == [
        "celery",
        "--app=vestry.imports.celery_app:celery_app",
        "worker",
        "--loglevel=INFO",
    ]
    assert "--queues=csv_import" in worker["command"]

    beat = services["celery_beat"]
    assert beat["environment"]["CELERY_BROKER_URL"] == "redis://redis:6379/0"
    assert beat["environment"]["CELERY_RESULT_BACKEND"] == "redis://redis:6379/1"
    assert beat["depends_on"]["redis"]["condition"] == "service_healthy"
    assert beat["command"] == [
        "celery",
        "--app=vestry.imports.celery_app:celery_app",
        "beat",
        "--loglevel=INFO",
    ]
