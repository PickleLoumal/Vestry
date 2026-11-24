"""Close admission once; service owners and Uvicorn perform bounded shutdown."""

from __future__ import annotations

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
    """Reject new work from the moment the launcher receives its quit signal."""

    def __init__(self, app, *, gate=admission):
        self.app = app
        self.gate = gate

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        route = scope.get("path", "")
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
    app.add_middleware(RuntimeAdmissionMiddleware)
