"""
Vestry Presentation Layer.

FastAPI routers, Pydantic schemas, and dependency injection.
This layer handles HTTP concerns and delegates to Application services.
"""

from vestry.presentation.app import create_app

__all__ = ["create_app"]

