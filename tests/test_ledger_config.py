from __future__ import annotations

import os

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

    assert settings.ledger_db_dsn == "postgresql://user:pass@cloud-dsn.test:5432/postgres"
