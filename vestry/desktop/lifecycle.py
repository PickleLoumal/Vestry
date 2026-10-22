"""Close admission once; service owners and Uvicorn perform bounded shutdown."""

from __future__ import annotations

import hmac
import math
import os
import time
from contextlib import contextmanager
from typing import Any

from starlette.responses import JSONResponse

SHUTDOWN_SECONDS = 25.0
DATABASE_SHUTDOWN_RESERVE_SECONDS = 3.0


class RuntimeAdmission:
    def __init__(self) -> None:
        self.deadline = 0.0
        self.shutdown_failed = False

    @property
    def draining(self) -> bool:
        # Committed shutdown must never reopen admission when its budget expires.
        return self.deadline > 0

    def begin_shutdown(self, remaining_seconds: float = SHUTDOWN_SECONDS) -> None:
        deadline = time.monotonic() + remaining_seconds
        self.deadline = min(self.deadline, deadline) if self.draining else deadline

    @contextmanager
    def background_activity(self):
        yield not self.draining


admission = RuntimeAdmission()


class RuntimeAdmissionMiddleware:
    """Reject new work after one authenticated shutdown notification.

    Existing HTTP requests are drained/cancelled by Uvicorn, business work by
    its service owner. Idle WebSockets cannot admit a new turn while stopping.
    There is no global-idle poll or rollback after shutdown has committed.
    """

    def __init__(self, app, *, token: str, gate=admission):
        self.app = app
        self.token = token
        self.gate = gate

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        route = scope.get("path", "")
        if kind == "http" and route == "/_desktop/lifecycle/shutdown":
            headers = dict(scope.get("headers", ()))
            supplied = headers.get(b"x-vestry-startup-token", b"").decode(
                "ascii", "ignore"
            )
            if scope["method"] != "POST":
                response = JSONResponse({}, status_code=405)
            elif not self.token or not hmac.compare_digest(supplied, self.token):
                response = JSONResponse({}, status_code=403)
            else:
                try:
                    remaining = (
                        float(headers.get(b"x-vestry-deadline-ms", b"25000")) / 1000
                    )
                    if not math.isfinite(remaining) or remaining <= 0:
                        raise ValueError("Invalid shutdown deadline")
                except ValueError:
                    response = JSONResponse({}, status_code=400)
                else:
                    self.gate.begin_shutdown(min(SHUTDOWN_SECONDS, remaining))
                    response = JSONResponse({"stopping": True})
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
                    {"detail": "Vestry is shutting down"},
                    status_code=503,
                )(scope, receive, send)
            return

        async def ws_receive():
            message = await receive()
            if self.gate.draining and message["type"] != "websocket.disconnect":
                await send({"type": "websocket.close", "code": 1012})
                return {"type": "websocket.disconnect", "code": 1012}
            return message

        await self.app(scope, ws_receive if kind == "websocket" else receive, send)


def install_runtime_admission(app: Any) -> None:
    if os.environ.get("VESTRY_DESKTOP_LIFECYCLE") != "1":
        return
    token = os.environ.get("VESTRY_DESKTOP_STARTUP_TOKEN", "")
    if not token:
        raise RuntimeError("Desktop runtime admission requires a startup token")
    app.add_middleware(RuntimeAdmissionMiddleware, token=token)
