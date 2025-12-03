"""
FastAPI Application Factory.

Creates and configures the FastAPI application.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from vestry.presentation.routers import agents, beancount, health, quant, transactions

if TYPE_CHECKING:
    pass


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
        # Development fallback - log warning
        import sys

        print(
            "[vestry] Warning: ALLOWED_ORIGINS not set. "
            "Using permissive CORS for development.",
            file=sys.stderr,
        )
        allowed_origins = ["*"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# Create app instance for uvicorn
app = create_app()

