"""Close local runtime admission atomically before an idle sidecar code swap."""

from __future__ import annotations

import hmac
import os
import time
from contextlib import contextmanager
from typing import Any

from starlette.responses import JSONResponse


class UpdateAdmission:
    def __init__(self) -> None:
        self.deadline = 0.0
        self.active = 0

    @property
    def draining(self) -> bool:
        return self.deadline > time.monotonic()

    @contextmanager
    def background_activity(self):
        admitted = not self.draining
        if admitted:
            self.active += 1
        try:
            yield admitted
        finally:
            if admitted:
                self.active -= 1


admission = UpdateAdmission()


def runtime_busy(app: Any) -> bool:
    from vestry.presentation.dependencies.providers import (
        get_analysis_workspace_service,
        get_memories,
    )

    manager = getattr(app.state, "session_manager", None)
    if manager is None or manager.has_update_work() or get_memories().has_update_work():
        return True
    if any(
        not job.done.is_set()
        for job in get_analysis_workspace_service().executions.values()
    ):
        return True
    if any(not task.done() for task in getattr(app.state, "background_tasks", ())):
        return True
    for name in ("durable_recovery_task", "provider_transport_prewarm_task"):
        task = getattr(app.state, name, None)
        if task is not None and not task.done():
            return True
    return not getattr(app.state, "startup_complete", False)


class BusinessUpdateAdmissionMiddleware:
    """Count full HTTP operations and WS message handling, including streams.

    Preparation closes admission and checks owners without yielding. Idle WS
    connections do not block a swap; late messages get a service-restart close.
    A lease prevents a dead Electron caller from leaving admission closed.
    """

    def __init__(self, app, *, runtime_app, token: str, gate=admission, busy=None):
        self.app = app
        self.token = token
        self.gate = gate
        self.busy = busy or (lambda: runtime_busy(runtime_app))

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        route = scope.get("path", "")
        if kind == "http" and route in {
            "/_desktop/business-update/prepare",
            "/_desktop/business-update/cancel",
        }:
            headers = dict(scope.get("headers", ()))
            supplied = headers.get(b"x-vestry-update-token", b"").decode(
                "ascii", "ignore"
            )
            if scope["method"] != "POST":
                response = JSONResponse({}, status_code=405)
            elif not self.token or not hmac.compare_digest(supplied, self.token):
                response = JSONResponse({}, status_code=403)
            elif route.endswith("/cancel"):
                self.gate.deadline = 0
                response = JSONResponse({"ready": True})
            elif self.gate.draining:
                response = JSONResponse({}, status_code=409)
            else:
                self.gate.deadline = time.monotonic() + 90
                try:
                    busy = self.gate.active > 0 or self.busy()
                except Exception:
                    self.gate.deadline = 0
                    raise
                if busy:
                    self.gate.deadline = 0
                response = JSONResponse(
                    {"ready": not busy}, status_code=409 if busy else 200
                )
            await response(scope, receive, send)
            return
        if kind not in {"http", "websocket"} or route in {"/health", "/ready"}:
            await self.app(scope, receive, send)
            return
        if self.gate.draining:
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1012})
            else:
                await JSONResponse(
                    {"detail": "Vestry is updating"},
                    status_code=503,
                    headers={"Retry-After": "2"},
                )(scope, receive, send)
            return
        self.gate.active += 1
        counted = True

        async def ws_receive():
            nonlocal counted
            if counted:
                self.gate.active -= 1
                counted = False
            message = await receive()
            if self.gate.draining and message["type"] != "websocket.disconnect":
                await send({"type": "websocket.close", "code": 1012})
                return {"type": "websocket.disconnect", "code": 1012}
            self.gate.active += 1
            counted = True
            return message

        try:
            await self.app(scope, ws_receive if kind == "websocket" else receive, send)
        finally:
            if counted:
                self.gate.active -= 1


def install_business_update_admission(app: Any) -> None:
    if os.environ.get("VESTRY_DESKTOP_BUSINESS_UPDATES") != "1":
        return
    token = os.environ.get("VESTRY_DESKTOP_STARTUP_TOKEN", "")
    if not token:
        raise RuntimeError("Desktop update admission requires a startup token")
    app.add_middleware(BusinessUpdateAdmissionMiddleware, runtime_app=app, token=token)
