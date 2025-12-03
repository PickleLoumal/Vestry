"""
Vestry - AI-powered Personal Finance Intelligence Platform.

Architecture follows Clean Architecture principles:
- domain/: Core business entities and interfaces (pure Python)
- application/: Use cases and services
- infrastructure/: External system implementations
- presentation/: FastAPI routes and schemas
- agents/: AI agent implementations
"""

from vestry.presentation import create_app

__all__ = ["create_app"]
