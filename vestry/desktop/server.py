"""Uvicorn signal boundary for a launcher that owns local database children."""

from __future__ import annotations

import os
import signal
from contextlib import contextmanager

import uvicorn


class DesktopServer(uvicorn.Server):
    async def startup(self, sockets=None) -> None:
        if self.should_exit:
            return
        await super().startup(sockets=sockets)
        # Uvicorn skips shutdown when should_exit becomes true during startup.
        # Pair a completed startup with its lifespan shutdown in this case.
        if self.started and self.should_exit:
            await self.shutdown(sockets=sockets)
            return
        if self.started:
            api_port = os.environ.get("VESTRY_DESKTOP_API_PORT")
            if api_port:
                # The application lifespan has completed AND the listener now
                # accepts connections. Electron still verifies /ready itself.
                print(f"VESTRY_DESKTOP_READY port={api_port}", flush=True)

    def handle_exit(self, sig, frame) -> None:
        # Stop admitting work before Uvicorn starts draining connections.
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
            from vestry.desktop.lifecycle import admission

            if admission.draining:
                self.should_exit = True
            yield
        finally:
            for sig, handler in originals.items():
                signal.signal(sig, handler)
