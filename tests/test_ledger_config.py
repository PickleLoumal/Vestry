from __future__ import annotations

import os

import pytest

from vestry.config import Settings


def _settings_from_clean_env(env: dict[str, str]) -> Settings:
    previous = os.environ.copy()
    try:
        os.environ.clear()
        os.environ.update(env)
        return Settings(_env_file=[])
    finally:
        os.environ.clear()
        os.environ.update(previous)


def test_database_url_can_configure_custom_ledger_dsn() -> None:
    settings = _settings_from_clean_env(
        {"DATABASE_URL": "postgresql://user:pass@example.test:5432/postgres"}
    )

    assert settings.ledger_db_mode == "custom"
    assert settings.ledger_db_dsn == "postgresql://user:pass@example.test:5432/postgres"
    assert settings.ledger_db_schema is None


def test_database_url_can_configure_cloud_ledger_dsn() -> None:
    settings = _settings_from_clean_env(
        {
            "LEDGER_DB_MODE": "cloud",
            "DATABASE_URL": "postgresql://user:pass@example.test:5432/postgres",
        }
    )

    assert settings.ledger_db_dsn == "postgresql://user:pass@example.test:5432/postgres"
    assert settings.ledger_db_schema == "app"


def test_cloud_ledger_dsn_takes_precedence_over_database_url() -> None:
    settings = _settings_from_clean_env(
        {
            "LEDGER_DB_MODE": "cloud",
            "DATABASE_URL": "postgresql://user:pass@database-url.test:5432/postgres",
            "LEDGER_DB_CLOUD_DSN": "postgresql://user:pass@cloud-dsn.test:5432/postgres",
        }
    )

    assert (
        settings.ledger_db_dsn == "postgresql://user:pass@cloud-dsn.test:5432/postgres"
    )


def test_local_app_runtime_forces_local_ledger_and_rag_profiles() -> None:
    settings = _settings_from_clean_env(
        {
            "VESTRY_RUNTIME_MODE": "local_app",
            "LEDGER_DB_MODE": "cloud",
            "RUNTIME_DB_MODE": "cloud",
            "DATABASE_URL": "postgresql://user:pass@database-url.test:5432/postgres",
            "LEDGER_DB_CLOUD_DSN": "postgresql://user:pass@cloud-ledger.test:5432/postgres",
            "RUNTIME_DB_CLOUD_DSN": "postgresql://user:pass@cloud-rag.test:5432/postgres",
            "LEDGER_DB_LOCAL_DSN": "postgresql://local:pass@localhost:5434/vestry_ledger",
            "RUNTIME_DB_LOCAL_DSN": "postgresql://local:pass@localhost:5433/vestry_rag",
        }
    )

    assert settings.runtime_mode == "local_app"
    assert settings.is_local_app_runtime is True
    assert settings.ledger_db_mode == "local"
    assert settings.runtime_db_mode == "local"
    assert (
        settings.ledger_db_dsn == "postgresql://local:pass@localhost:5434/vestry_ledger"
    )
    assert settings.runtime_dsn == "postgresql://local:pass@localhost:5433/vestry_rag"
    assert settings.runtime_schema_bootstrap_enabled is True
    assert settings.memories.generate_memories is True
    assert settings.memories.use_memories is True


def test_cloud_rag_requires_session_capable_notification_dsn() -> None:
    with pytest.raises(ValueError, match="RUNTIME_DB_NOTIFICATION_DSN"):
        _settings_from_clean_env(
            {
                "RUNTIME_DB_MODE": "cloud",
                "RUNTIME_DB_CLOUD_DSN": (
                    "postgresql://user:pass@pooler.test:6543/postgres"
                ),
            }
        )

    settings = _settings_from_clean_env(
        {
            "RUNTIME_DB_MODE": "cloud",
            "RUNTIME_DB_CLOUD_DSN": ("postgresql://user:pass@pooler.test:6543/postgres"),
            "RUNTIME_DB_NOTIFICATION_DSN": (
                "postgresql://user:pass@pooler.test:5432/postgres"
            ),
        }
    )

    assert settings.runtime_db_notification_dsn.endswith(":5432/postgres")


def test_cors_origins_use_json_list_environment_contract() -> None:
    settings = _settings_from_clean_env(
        {"CORS_ALLOWED_ORIGINS": ('["http://127.0.0.1:8642", "http://localhost:5173"]')}
    )

    assert settings.cors_allowed_origins == [
        "http://127.0.0.1:8642",
        "http://localhost:5173",
    ]
    assert settings.cors_allowed_origin_regex is not None


def test_destructive_admin_reset_is_disabled_by_default() -> None:
    settings = _settings_from_clean_env({})

    assert settings.admin_destructive_reset_enabled is False


def test_destructive_admin_reset_requires_explicit_environment_flag() -> None:
    settings = _settings_from_clean_env(
        {"VESTRY_ADMIN_DESTRUCTIVE_RESET_ENABLED": "true"}
    )

    assert settings.admin_destructive_reset_enabled is True
