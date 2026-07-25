"""
Application services package.

Use lazy imports here to avoid circular imports when lower layers reference
pure helper modules such as `journal` or `transaction_write`.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["AnalysisService"]


def __getattr__(name: str) -> Any:
    if name == "AnalysisService":
        return import_module("vestry.application.services.analysis").AnalysisService
    raise AttributeError(name)
