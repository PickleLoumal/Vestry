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
        - `quant`: Financial metrics, deep scan, simulations
        - `beancount`: Ledger query endpoints
        - `market`: Stock prices, market data
        - `health`: Health checks, readiness probes

    schemas/:
        Pydantic V2 models for request/response validation.
        All schemas use `strict=True` for type safety.
        Includes streaming chunk types with `@agent_event` decorator.

    dependencies/:
        FastAPI dependency injection functions.
        Provides service/agent instances to route handlers.

    presenters/:
        SDUI (Server-Driven UI) presenters. Transforms semantic intents
        from Strategist into concrete widget JSON for the frontend.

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

from vestry.presentation.app import create_app

__all__ = ["create_app"]
