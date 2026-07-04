"""Desktop (Electron sidecar) runtime for Vestry.

This package hosts the launcher that turns the Vestry backend into a
self-contained local process: embedded PostgreSQL (pgvector included),
Alembic migrations, uvicorn on 127.0.0.1, and static hosting of the
built frontend so the Electron renderer stays same-origin with the API.
"""
