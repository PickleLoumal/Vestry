"""
FastAPI Application Factory.

Creates and configures the FastAPI application.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vestry.presentation.routers import agents, beancount, health, quant, transactions

if TYPE_CHECKING:
    pass

# ============================================================
# Logging Configuration
# Suppress verbose third-party loggers to keep output clean
# ============================================================
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("yfinance").setLevel(logging.WARNING)
logging.getLogger("peewee").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("asyncio").setLevel(logging.WARNING)


def create_app() -> FastAPI:
    """
    Create and configure the FastAPI application.

    Returns:
        Configured FastAPI application instance.
    """
    # Load environment variables from config/.env.local
    env_path = Path("config/.env.local")
    if env_path.exists():
        load_dotenv(env_path)
        print(f"[vestry] Loaded environment from {env_path}")
    else:
        # Fallback to .env in current dir
        load_dotenv()

    app = FastAPI(
        title="Vestry Brain",
        description="AI-powered personal finance intelligence API",
        version="0.2.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # Configure CORS from environment
    _configure_cors(app)

    # Include routers
    app.include_router(health.router, tags=["Health"])
    app.include_router(transactions.router, prefix="/transactions", tags=["Transactions"])
    app.include_router(beancount.router, prefix="/beancount", tags=["Beancount"])
    app.include_router(quant.router, prefix="/quant", tags=["Quant"])
    app.include_router(agents.router, prefix="/agents", tags=["Agents"])

    return app


def _configure_cors(app: FastAPI) -> None:
    """
    Configure CORS middleware.

    Uses ALLOWED_ORIGINS environment variable in production.
    Falls back to permissive settings only in development.
    """
    allowed_origins_str = os.getenv("ALLOWED_ORIGINS", "")

    if allowed_origins_str:
        # Production: use configured origins
        allowed_origins = [o.strip() for o in allowed_origins_str.split(",") if o.strip()]
    else:
        # Development fallback - explicit localhost origins
        # Note: Cannot use "*" with allow_credentials=True
        import sys

        print(
            "[vestry] Warning: ALLOWED_ORIGINS not set. "
            "Using development CORS settings.",
            file=sys.stderr,
        )
        allowed_origins = [
            "http://localhost:5173",
            "http://localhost:5174",
            "http://localhost:5175",
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://127.0.0.1:5175",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# Create app instance for uvicorn
app = create_app()

