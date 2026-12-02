from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_production_server_owns_platform_port_resolution() -> None:
    from vestry.presentation.server import resolve_server_port

    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "PORT=8000" in dockerfile
    assert resolve_server_port({}) == 8000
    assert resolve_server_port({"PORT": "4317"}) == 4317
    with pytest.raises(ValueError, match="between 1 and 65535"):
        resolve_server_port({"PORT": "0"})


def test_production_server_passes_the_platform_port_to_uvicorn(monkeypatch) -> None:
    from vestry.presentation import server

    invocation: dict[str, object] = {}
    monkeypatch.setenv("PORT", "4317")
    monkeypatch.setattr(
        server.uvicorn,
        "run",
        lambda app, **kwargs: invocation.update(app=app, **kwargs),
    )

    server.main()

    assert invocation == {
        "app": "vestry.presentation.app:app",
        "host": "0.0.0.0",
        "port": 4317,
        "log_level": "info",
    }


def test_brain_dockerfile_matches_repo_python_runtime() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert (
        "FROM python:3.13.15-slim-trixie@sha256:"
        "7ce4b6dfe35e55397b7cda544f8a13f191b7ae28dc5aad71fe664dbc9bc2623f" in dockerfile
    )
    assert (
        "FROM ghcr.io/astral-sh/uv:0.7.13@sha256:"
        "6c1e19020ec221986a210027040044a5df8de762eb36d5240e382bc41d7a9043" in dockerfile
    )
    assert "ARG BUBBLEWRAP_VERSION=0.12.0-1~deb13u1" in dockerfile
    assert '"bubblewrap=${BUBBLEWRAP_VERSION}"' in dockerfile
    assert "dpkg-query -W -f='${Version}' bubblewrap" in dockerfile


def test_railway_config_runs_public_site_with_schema_predeploy() -> None:
    config = tomllib.loads((ROOT / "railway.toml").read_text())

    assert config["build"]["builder"] == "DOCKERFILE"
    assert config["build"]["dockerfilePath"] == "Dockerfile.brain"
    assert config["deploy"]["healthcheckPath"] == "/health"
    assert config["deploy"]["healthcheckTimeout"] >= 120
    assert "alembic upgrade head" in config["deploy"]["preDeployCommand"]
    assert "VESTRY_RUNTIME_MODE=public_site" in config["deploy"]["startCommand"]
    assert "python -m vestry.presentation.server" in config["deploy"]["startCommand"]
    assert "LEDGER_DB_MODE=cloud" not in config["deploy"]["startCommand"]
    assert "alembic upgrade head" not in config["deploy"]["startCommand"]


def test_brain_dockerfile_copies_migrations_and_distribution_notices() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "COPY alembic.ini /app/alembic.ini" in dockerfile
    assert "COPY alembic /app/alembic" in dockerfile
    assert "COPY LICENSE THIRD_PARTY_NOTICES.md /app/" in dockerfile


def test_public_site_runtime_does_not_expose_product_data_routes(monkeypatch) -> None:
    from vestry.presentation import app as app_module

    monkeypatch.setattr(app_module.settings, "runtime_mode", "public_site")

    app = app_module.create_app()
    paths = {route.path for route in app.routes if hasattr(route, "path")}

    assert "/health" in paths
    assert "/landing/access-requests" in paths
    assert "/feedback" not in paths
    assert "/transactions" not in paths
    assert "/financial/report" not in paths
    assert "/agents/ws" not in paths


def test_alembic_predeploy_commits_schema_search_path() -> None:
    env_py = (ROOT / "alembic" / "env.py").read_text()

    assert "SET search_path" in env_py
    assert "connection.commit()" in env_py
    assert "version_table_schema=schema" in env_py


def test_brain_dockerfile_installs_the_locked_production_dependency_graph() -> None:
    dockerfile = (ROOT / "Dockerfile.brain").read_text()

    assert "COPY pyproject.toml uv.lock /app/" in dockerfile
    assert "uv sync --locked --no-dev --no-install-project" in dockerfile
    assert 'PATH="/app/.venv/bin:$PATH"' in dockerfile
    assert "requirements.txt" not in dockerfile
    assert "ENTRYPOINT" not in dockerfile
    assert 'CMD ["python", "-m", "vestry.presentation.server"]' in dockerfile


def test_compose_and_railway_reuse_the_production_server_owner() -> None:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    railway = tomllib.loads((ROOT / "railway.toml").read_text())

    brain = compose["services"]["vestry_brain"]
    assert brain["environment"]["PORT"] == "8000"
    assert "command" not in brain
    assert brain["security_opt"] == ["seccomp=./docker/bwrap-seccomp.json"]
    assert "privileged" not in brain
    assert "cap_add" not in brain
    assert railway["deploy"]["startCommand"] == (
        "env VESTRY_RUNTIME_MODE=public_site python -m vestry.presentation.server"
    )


def test_compose_bwrap_seccomp_profile_extends_docker_default_narrowly() -> None:
    import json

    profile = json.loads((ROOT / "docker/bwrap-seccomp.json").read_text())
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"

    bwrap_rules = profile["syscalls"][:3]
    assert bwrap_rules[0]["names"] == ["mount", "pivot_root", "umount2"]
    assert bwrap_rules[1]["names"] == ["clone"]
    assert bwrap_rules[1]["args"] == [
        {
            "index": 0,
            "value": 0x7E020000,
            "valueTwo": 0x78020000,
            "op": "SCMP_CMP_MASKED_EQ",
        }
    ]
    assert bwrap_rules[1]["excludes"] == {"arches": ["s390", "s390x"]}


def test_analysis_preflight_is_owned_by_the_full_product_app_startup() -> None:
    compose = (ROOT / "docker-compose.yml").read_text()
    railway = tomllib.loads((ROOT / "railway.toml").read_text())
    app_source = (ROOT / "vestry/presentation/app.py").read_text()
    sandbox_source = (ROOT / "vestry/analysis_runtime/sandbox.py").read_text()

    assert "vestry.analysis_runtime.entrypoint" not in compose
    assert "vestry.analysis_runtime.entrypoint" not in railway["deploy"]["startCommand"]
    assert not (ROOT / "vestry/analysis_runtime/entrypoint.py").exists()
    assert "from vestry.analysis_runtime.sandbox import" in app_source
    assert "resolve_native_analysis_sandbox" in app_source
    assert "analysis_workspace_service.initialize" in app_source
    assert "def resolve_native_analysis_sandbox()" in sandbox_source


def test_railway_uses_the_public_site_runtime_contract() -> None:
    config = tomllib.loads((ROOT / "railway.toml").read_text())

    assert "VESTRY_RUNTIME_MODE=public_site" in config["deploy"]["startCommand"]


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
        assert "data/tool_results/" in ignore_lines
        assert "data-snapshots/" in ignore_lines
        assert "vestry-demo-assets/" in ignore_lines
        assert "packages/" in ignore_lines
        assert "backups/" in ignore_lines
        assert ".claude_code_leaked/" in ignore_lines

    docker_ignore_lines = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert "**/__pycache__/" in docker_ignore_lines
    assert "**/*.py[co]" in docker_ignore_lines
    assert "__pycache__/" not in docker_ignore_lines
    assert "*.pyc" not in docker_ignore_lines
