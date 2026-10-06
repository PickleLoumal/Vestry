from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import health


def test_readiness_requires_ledger_rag_schema_and_runtime_resources(
    monkeypatch,
) -> None:
    async def ledger_ok() -> bool:
        return True

    monkeypatch.setattr(health, "health_check_ledger_db", ledger_ok)
    monkeypatch.setattr(health, "_runtime_resources_ok", lambda: True)

    app = FastAPI()
    app.include_router(health.router)
    app.state.startup_complete = True
    app.state.runtime_schema_ok = True

    with TestClient(app) as client:
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json()["checks"] == {
            "ledger_db": True,
            "rag_schema": True,
            "runtime_resources": True,
            "startup_complete": True,
        }

        app.state.runtime_schema_ok = False
        unavailable = client.get("/ready")
        assert unavailable.status_code == 503
        assert unavailable.json()["status"] == "unavailable"


def test_full_application_openapi_remains_valid_without_a_route_hash() -> None:
    from vestry.presentation.app import app

    app.openapi_schema = None
    schemas = app.openapi()["components"]["schemas"]
    runway_state = schemas["RunwayState"]

    assert runway_state["type"] == "string"
    assert runway_state["title"] == "RunwayState"
    assert runway_state["enum"] == [
        "finite",
        "not_depleting",
        "depleted",
        "unavailable",
    ]
