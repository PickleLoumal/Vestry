"""Production ASGI server process owner."""

from __future__ import annotations

import os
from collections.abc import Mapping

import uvicorn

_DEFAULT_PORT = 8000


def resolve_server_port(environ: Mapping[str, str] = os.environ) -> int:
    """Resolve the platform-provided HTTP port or Vestry's container default."""

    raw_port = environ.get("PORT")
    if raw_port is None:
        return _DEFAULT_PORT
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError("PORT must be an integer between 1 and 65535") from exc
    if not 1 <= port <= 65535:
        raise ValueError("PORT must be an integer between 1 and 65535")
    return port


def main() -> None:
    """Run the production FastAPI process with PID-owned signal handling."""

    uvicorn.run(
        "vestry.presentation.app:app",
        host="0.0.0.0",
        port=resolve_server_port(),
        log_level="info",
    )


if __name__ == "__main__":
    main()
