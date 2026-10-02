"""
Health check router.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, FastAPI, Request, Response

from vestry.ledger import health_check_ledger_db
from vestry.ledger.currencies import supported_currency_codes

router = APIRouter()
DESKTOP_SIDECAR_PROTOCOL = 3
_OPENAPI_METHODS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)


def api_route_hash(app: FastAPI) -> str:
    """Validate the complete API schema and cache its desktop route identity."""
    cached = getattr(app.state, "api_route_hash", None)
    if isinstance(cached, str) and cached:
        return cached
    routes: list[str] = []
    for path, path_item in app.openapi().get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method not in _OPENAPI_METHODS or not isinstance(operation, dict):
                continue
            routes.append(
                json.dumps(
                    [method.upper(), path, operation.get("operationId", "")],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
    digest = hashlib.sha256("\n".join(sorted(routes)).encode()).hexdigest()
    app.state.api_route_hash = digest
    return digest


def _runtime_resources_ok() -> bool:
    try:
        return "HKD" in supported_currency_codes()
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    """
    Health check endpoint.

    Returns:
        Health status with timestamp and service checks.
    """
    ledger_db_ok = await health_check_ledger_db()

    return {
        "status": "ok" if ledger_db_ok else "degraded",
        "timestamp": datetime.now(timezone.utc),
        "ledger_db_ok": ledger_db_ok,
        "vestry_sidecar": True,
        "desktop_sidecar_protocol": DESKTOP_SIDECAR_PROTOCOL,
        "desktop_build_id": os.environ.get("VESTRY_DESKTOP_BUILD_ID"),
        "api_route_hash": api_route_hash(request.app),
    }


@router.get("/ready")
async def readiness(request: Request, response: Response) -> dict[str, Any]:
    """Report whether every required local runtime dependency is usable."""
    checks = {
        "ledger_db": await health_check_ledger_db(),
        "rag_schema": bool(getattr(request.app.state, "runtime_schema_ok", False)),
        "runtime_resources": _runtime_resources_ok(),
        "startup_complete": bool(
            getattr(request.app.state, "startup_complete", False)
        ),
    }
    ready = all(checks.values())
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "unavailable",
        "timestamp": datetime.now(timezone.utc),
        "checks": checks,
        "vestry_sidecar": True,
        "desktop_sidecar_protocol": DESKTOP_SIDECAR_PROTOCOL,
        "desktop_build_id": os.environ.get("VESTRY_DESKTOP_BUILD_ID"),
        "api_route_hash": api_route_hash(request.app),
    }
