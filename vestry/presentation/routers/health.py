"""
Health check router.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Request

from vestry.ledger import health_check_ledger_db

router = APIRouter()
DESKTOP_SIDECAR_PROTOCOL = 2
_OPENAPI_METHODS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)


def _api_route_hash(request: Request) -> str:
    cached = getattr(request.app.state, "api_route_hash", None)
    if isinstance(cached, str) and cached:
        return cached
    routes: list[str] = []
    for path, path_item in request.app.openapi().get("paths", {}).items():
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
    request.app.state.api_route_hash = digest
    return digest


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
        "api_route_hash": _api_route_hash(request),
    }
