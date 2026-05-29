"""
Guardian Number Normalizer.

The extraction logic now lives in the import-light leaf module
`vestry.utils.number_extraction` so it can be shared by the Guardian
verification path and lightweight test harnesses without a single source of
drift. This module re-exports that surface to preserve the historical import
path (`vestry.agents.guardian.normalizer.extract_numbers`).
"""

from __future__ import annotations

from vestry.utils.number_extraction import (
    ExtractedNumber,
    extract_numbers,
    strip_markdown,
)

__all__ = ["ExtractedNumber", "extract_numbers", "strip_markdown"]
