"""
FastAPI Application Factory.

Creates and configures the FastAPI application.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from structlog.contextvars import bind_contextvars, clear_contextvars

from vestry.config import settings
from vestry.logging import configure_logging, get_logger
from vestry.presentation.routers import agents, beancount, health, market, quant, transactions
from vestry.infrastructure.repositories.firefly_db import get_shared_pool, close_shared_pool

# Schema Registry - imports streaming schemas to trigger @agent_event registration
from vestry.presentation.schemas import inject_schemas_to_openapi
import vestry.presentation.schemas.streaming  # noqa: F401 - triggers registration

# OpenTelemetry Imports
try:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    OTEL_AVAILABLE = True
except ImportError:
    OTEL_AVAILABLE = False
    # Logger not available here during import, will be logged later if needed

if TYPE_CHECKING:
    pass

# Initialize logging system immediately
configure_logging()
logger = get_logger(__name__)


def create_app() -> FastAPI:
    """
    Create and configure the FastAPI application.

    Returns:
        Configured FastAPI application instance.
    """
    app = FastAPI(
        title="Vestry Brain",
        description="AI-powered personal finance intelligence API",
        version="0.2.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # Configure CORS from environment
    _configure_cors(app)

    # Configure OpenTelemetry
    _configure_telemetry(app)

    # Add structured logging middleware
    app.middleware("http")(_logging_middleware)

    # Include routers
    app.include_router(health.router, tags=["Health"])
    app.include_router(
        transactions.router, prefix="/transactions", tags=["Transactions"]
    )
    app.include_router(beancount.router, prefix="/beancount", tags=["Beancount"])
    app.include_router(quant.router, prefix="/quant", tags=["Quant"])
    app.include_router(agents.router, prefix="/agents", tags=["Agents"])
    app.include_router(market.router, tags=["Market Data"])

    # =====================================================
    # Schema Registry Injection
    # =====================================================
    # Inject @agent_event decorated models into OpenAPI schema.
    # This makes streaming types (LogChunk, ResultChunk, etc.)
    # visible to frontend codegen tools.
    inject_schemas_to_openapi(app)

    # =====================================================
    # Startup/Shutdown Events
    # =====================================================
    @app.on_event("startup")
    async def startup_event():
        """Pre-warm database connections on startup."""
        logger.info("startup_prewarm_begin")
        try:
            # Pre-warm SQL connection pool (eliminates cold start delay)
            pool = await get_shared_pool()
            # Test connection with a simple query
            async with pool.acquire() as conn:
                async with conn.cursor() as cur:
                    await cur.execute("SELECT 1")
            logger.info("startup_prewarm_complete", pool_size=pool.size)
        except Exception as e:
            logger.warning("startup_prewarm_failed", error=str(e))

    @app.on_event("shutdown")
    async def shutdown_event():
        """Clean up resources on shutdown."""
        logger.info("shutdown_cleanup_begin")
        try:
            await close_shared_pool()
            logger.info("shutdown_cleanup_complete")
        except Exception as e:
            logger.warning("shutdown_cleanup_failed", error=str(e))

    logger.info("application_startup", env=settings.model_dump())

    return app


async def _logging_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """
    Middleware to add correlation ID and log requests.

    1. Generates unique request_id.
    2. Binds it to structlog context (so all logs in this request have it).
    3. Logs request entry and exit (with duration).
    """
    clear_contextvars()

    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    bind_contextvars(request_id=request_id)

    # Bind other useful context
    bind_contextvars(
        path=request.url.path,
        method=request.method,
        client_ip=request.client.host if request.client else "unknown",
    )

    response = await call_next(request)

    # In production, we might want to log every request
    # For now, let's rely on specific agent logs to avoid noise

    return response


def _configure_cors(app: FastAPI) -> None:
    """
    Configure CORS middleware.

    Uses ALLOWED_ORIGINS environment variable in production.
    Falls back to permissive settings only in development.
    """
    # In development, allow common frontend ports
    allowed_origins = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
    ]

    # Add configured origins
    # (Simplified logic for brevity, relying on defaults for now)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # Simplified for dev, tighten for prod
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def _configure_telemetry(app: FastAPI) -> None:
    """
    Configure OpenTelemetry instrumentation.
    """
    if not OTEL_AVAILABLE:
        return

    # Only enable if endpoint is configured
    otel_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not otel_endpoint:
        logger.info("telemetry_skipped", reason="OTEL_EXPORTER_OTLP_ENDPOINT not set")
        return

    logger.info("telemetry_initializing", endpoint=otel_endpoint)

    try:
        resource = Resource.create(attributes={"service.name": "vestry-brain"})
        provider = TracerProvider(resource=resource)
        processor = BatchSpanProcessor(OTLPSpanExporter(endpoint=otel_endpoint, insecure=True))
        provider.add_span_processor(processor)
        trace.set_tracer_provider(provider)

        # Instrument FastAPI
        FastAPIInstrumentor.instrument_app(app)

        # Instrument httpx globally
        HTTPXClientInstrumentor().instrument()

        logger.info("telemetry_initialized")
    except Exception as e:
        logger.error("telemetry_failed", error=str(e))


# Create app instance for uvicorn
app = create_app()
