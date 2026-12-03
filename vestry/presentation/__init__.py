"""
Vestry Presentation Layer - API Entry Points.

The outermost layer handling HTTP concerns. Contains FastAPI routers,
Pydantic schemas (DTOs), and dependency injection setup.

Submodules:
    app:
        FastAPI application factory. Creates the ASGI app with middleware,
        CORS, exception handlers, and OpenAPI configuration.

    routers/:
        FastAPI route handlers grouped by domain.
        - `agents`: Chat analysis, streaming endpoints
        - `financial`: Canonical ledger-backed financial metrics
        - `market`: Stock prices, market data
        - `health`: Health checks, readiness probes

    schemas/:
        Pydantic V2 models for request/response validation.
        All schemas use `strict=True` for type safety.
        Includes strict request/response models for HTTP endpoints.

    dependencies/:
        FastAPI dependency injection functions.
        Provides service/agent instances to route handlers.


Dependency Rules:
    - ✅ Can import: Application (services), Domain (entities)
    - ✅ Can import: External packages (FastAPI, Pydantic)
    - ❌ Cannot import: Infrastructure directly (use DI instead)

Example:
    Creating the FastAPI app::

        from vestry.presentation import create_app

        app = create_app()  # Returns configured FastAPI instance
        # Run: uvicorn vestry.presentation:app --reload
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import FastAPI


def create_app() -> FastAPI:
    from vestry.presentation.app import create_app as _create_app

    return _create_app()


__all__ = ["create_app"]
