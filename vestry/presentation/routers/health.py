"""
Health check router.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, Response

from vestry.ledger import health_check_ledger_db
from vestry.ledger.currencies import supported_currency_codes

router = APIRouter()
DESKTOP_SIDECAR_PROTOCOL = 3


def _runtime_resources_ok() -> bool:
    try:
        return "HKD" in supported_currency_codes()
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False


@router.get("/health")
async def health() -> dict[str, Any]:
    """
    Health check endpoint.

    Returns:
        Health status with timestamp and service checks.
    """
    ledger_db_ok = await health_check_ledger_db()

    return {
        "status": "ok" if ledger_db_ok else "degraded",
        "timestamp": datetime.now(UTC),
        "ledger_db_ok": ledger_db_ok,
        "vestry_sidecar": True,
        "desktop_sidecar_protocol": DESKTOP_SIDECAR_PROTOCOL,
        "desktop_build_id": os.environ.get("VESTRY_DESKTOP_BUILD_ID"),
        "business_bundle": os.environ.get("VESTRY_BUSINESS_BUNDLE_ID", "bundled"),
    }


@router.get("/ready")
async def readiness(request: Request, response: Response) -> dict[str, Any]:
    """Report whether every required local runtime dependency is usable."""
    checks = {
        "ledger_db": await health_check_ledger_db(),
        "rag_schema": bool(getattr(request.app.state, "runtime_schema_ok", False)),
        "runtime_resources": _runtime_resources_ok(),
        "startup_complete": bool(getattr(request.app.state, "startup_complete", False)),
    }
    ready = all(checks.values())
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "unavailable",
        "timestamp": datetime.now(UTC),
        "checks": checks,
        "execution_ready": bool(
            getattr(getattr(request.app.state, "execution_runtime", None), "ready", False)
        ),
        "vestry_sidecar": True,
        "desktop_sidecar_protocol": DESKTOP_SIDECAR_PROTOCOL,
        "desktop_build_id": os.environ.get("VESTRY_DESKTOP_BUILD_ID"),
        "business_bundle": os.environ.get("VESTRY_BUSINESS_BUNDLE_ID", "bundled"),
    }
