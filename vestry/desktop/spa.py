"""Static hosting of the built frontend inside the local FastAPI process.

Serving the SPA from the same origin as the API keeps HttpOnly session
cookies, SSE, and WebSockets working exactly like the Vite dev proxy —
no file:// origin, no CORS, no SameSite exceptions.

Browser document navigations prefer the SPA even when a BrowserRouter path
collides with an API route. JSON API requests still reach the API router.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response


def mount_spa(app: FastAPI, static_root: Path) -> None:
    static_root = static_root.resolve()
    index_html = static_root / "index.html"
    if not index_html.exists():
        raise FileNotFoundError(
            f"Frontend build not found at {static_root} (missing index.html). "
            "Build it with: cd frontend && npm run build:desktop"
        )
    index_content = index_html.read_text(encoding="utf-8")

    @app.middleware("http")
    async def prefer_spa_for_browser_navigation(request, call_next):
        accept = request.headers.get("accept", "").lower()
        spa_path = request.url.path.lstrip("/")
        if (
            request.method in {"GET", "HEAD"}
            and "text/html" in accept
            and not _looks_like_asset(spa_path)
        ):
            return HTMLResponse(index_content)
        return await call_next(request)

    @app.get("/", include_in_schema=False)
    async def spa_index() -> HTMLResponse:
        return HTMLResponse(index_content)

    @app.get("/{spa_path:path}", include_in_schema=False)
    async def spa_catch_all(spa_path: str) -> Response:
        candidate = (static_root / spa_path).resolve()
        # Path-traversal guard: only serve files physically under the root.
        if candidate.is_file() and candidate.is_relative_to(static_root):
            return FileResponse(candidate)
        if _looks_like_asset(spa_path):
            raise HTTPException(status_code=404, detail="Not found")
        return HTMLResponse(index_content)


def _looks_like_asset(path: str) -> bool:
    """Missing hashed assets should 404, not silently return index.html."""
    last_segment = path.rsplit("/", 1)[-1]
    return "." in last_segment and not last_segment.endswith(".html")
