"""
FastAPI Dependencies.

Dependency injection functions for authentication, services, etc.
"""

from vestry.presentation.dependencies.auth import verify_bearer_token

__all__ = ["verify_bearer_token"]

