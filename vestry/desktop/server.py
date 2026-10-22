"""Uvicorn signal boundary for a launcher that owns local database children."""

from __future__ import annotations

import os
import signal
from contextlib import contextmanager

import uvicorn


class DesktopServer(uvicorn.Server):
    async def startup(self, sockets=None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            api_port = os.environ.get("VESTRY_DESKTOP_API_PORT")
            if api_port:
                # The application lifespan has completed AND the listener now
                # accepts connections. Electron still verifies /ready itself.
                print(f"VESTRY_DESKTOP_READY port={api_port}", flush=True)

    def handle_exit(self, sig, frame) -> None:
        # HTTP notification is best effort. Signals (including parent-pipe EOF)
        # must establish the same budget even when the API is unavailable.
        if os.environ.get("VESTRY_DESKTOP_LIFECYCLE") == "1":
            from vestry.desktop.lifecycle import admission

            admission.begin_shutdown()
        super().handle_exit(sig, frame)

    @contextmanager
    def capture_signals(self):
        # Uvicorn's default re-raise bypasses the launcher's finally/atexit.
        # Let normal control flow stop PostgreSQL after ASGI cleanup instead.
        originals = {
            sig: signal.signal(sig, self.handle_exit)
            for sig in (signal.SIGINT, signal.SIGTERM)
        }
        try:
            yield
        finally:
            for sig, handler in originals.items():
                signal.signal(sig, handler)
