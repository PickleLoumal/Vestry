"""
Vestry - AI-powered Personal Finance Intelligence Platform.

A comprehensive personal finance analysis system that combines ledger data analysis
with LLM-powered intelligence gathering and strategic advice generation.

Architecture:
    This project follows Clean Architecture with strict layer separation.
    Dependencies flow INWARD (Presentation → Application → Domain ← Infrastructure).

    **Layer Descriptions:**

    - **domain/**: Core business entities and interfaces (pure Python, no dependencies)
    - **application/**: Use cases and orchestration services
    - **infrastructure/**: External system adapters (DB, APIs, LLM clients)
    - **presentation/**: FastAPI routes, Pydantic schemas, and DI setup
    - **agents/**: Specialist implementations for Quant, Guardian, Ledger, and Dream
    - **orchestrator/**: Tool contracts, policy, scheduling, and runtime prompts
    - **prompts/**: Atomic prompt management system

Key Features:
    - **Vestry Loop**: Retrieval → model/tool loop → verification → finalization
    - **SDUI (Server-Driven UI)**: Backend controls UI rendering via semantic intents
    - **Data Health Reporting**: Graceful degradation with status feedback
    - **Cost-Controlled Search**: Request-scoped search and market reads with caching

Example:
    Start the API server::

        from vestry import create_app
        app = create_app()
        # Run with: uvicorn vestry:app --reload

See Also:
    - `vestry.presentation.app`: FastAPI application factory
    - `vestry.runtime.loop`: Vestry Loop execution
    - `vestry.orchestrator`: Tool policy, contracts, and scheduling
"""

from vestry._version import __version__

__all__ = ["__version__", "create_app"]


def __getattr__(name: str):
    """Lazy-load create_app so that CLI entry doesn't pull in FastAPI."""
    if name == "create_app":
        from vestry.presentation import create_app

        return create_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
