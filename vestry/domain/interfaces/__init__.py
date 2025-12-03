"""
Domain Interfaces.

Abstract interfaces (Protocols) that define contracts for infrastructure implementations.
These interfaces follow the Dependency Inversion Principle (DIP).
"""

from vestry.domain.interfaces.repositories import (
    IBeancountRepository,
    ITransactionRepository,
)
from vestry.domain.interfaces.clients import IMarketDataClient

__all__ = [
    "IBeancountRepository",
    "IMarketDataClient",
    "ITransactionRepository",
]

