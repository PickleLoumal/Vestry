"""Category visibility helpers for user-facing category pickers."""

from __future__ import annotations

from typing import Any

INTERNAL_CATEGORY_NAMES = frozenset({"fx_fee"})


def is_internal_category_name(name: Any) -> bool:
    return str(name or "").strip().casefold() in INTERNAL_CATEGORY_NAMES
