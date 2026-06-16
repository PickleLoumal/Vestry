from __future__ import annotations

import re
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]


def _requirement_name(requirement: str) -> str:
    return re.split(r"[<>=!~;\[]", requirement, maxsplit=1)[0].strip().lower()


def test_brain_dockerfile_listens_on_railway_port() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "PORT" in dockerfile
    assert "${PORT:-8000}" in dockerfile
    assert "0.0.0.0" in dockerfile


def test_brain_dockerfile_matches_repo_python_runtime() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "FROM python:3.13-slim" in dockerfile


def test_railway_config_uses_brain_dockerfile_and_healthcheck() -> None:
    config = tomllib.loads((ROOT / "railway.toml").read_text())

    assert config["build"]["builder"] == "DOCKERFILE"
    assert config["build"]["dockerfilePath"] == "Dockerfile.brain"
    assert config["deploy"]["healthcheckPath"] == "/health"
    assert config["deploy"]["healthcheckTimeout"] >= 120
    predeploy = config["deploy"]["preDeployCommand"]

    assert "LEDGER_DB_MODE=cloud" in predeploy
    assert "LEDGER_MIGRATION_DB_DSN" in predeploy
    assert "DATABASE_URL" in predeploy
    assert "Missing migration DB DSN" in predeploy
    assert "LEDGER_DB_CLOUD_SCHEMA=\"${LEDGER_DB_CLOUD_SCHEMA:-app}\"" in predeploy
    assert "alembic upgrade head" in predeploy
    assert "LEDGER_MIGRATION_DB_DSN:-${DATABASE_URL:-}" in predeploy


def test_brain_dockerfile_contains_alembic_runtime_for_predeploy() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "COPY alembic.ini /app/alembic.ini" in dockerfile
    assert "COPY alembic /app/alembic" in dockerfile


def test_alembic_predeploy_commits_schema_search_path() -> None:
    env_py = (ROOT / "alembic" / "env.py").read_text()

    assert "SET search_path" in env_py
    assert "connection.commit()" in env_py
    assert "version_table_schema=schema" in env_py


def test_docker_requirements_include_project_runtime_dependencies() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    project_dependencies = {
        _requirement_name(dependency)
        for dependency in project["project"]["dependencies"]
    }
    runtime_import_dependencies = {"chromadb"}

    requirement_dependencies = {
        _requirement_name(line)
        for line in (ROOT / "requirements.txt").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    missing = (
        project_dependencies | runtime_import_dependencies
    ) - requirement_dependencies
    assert missing == set()


def test_railway_upload_excludes_local_secrets_and_heavy_dev_artifacts() -> None:
    for ignore_file in (".railwayignore", ".dockerignore"):
        ignore_lines = {
            line.strip()
            for line in (ROOT / ignore_file).read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }

        assert ".env" in ignore_lines
        assert "config/" in ignore_lines
        assert "venv/" in ignore_lines
        assert "frontend/" in ignore_lines
        assert "frontend/node_modules/" in ignore_lines
        assert "data/" in ignore_lines
        assert "vestry-demo-assets/" in ignore_lines
        assert "packages/" in ignore_lines
        assert "backups/" in ignore_lines
