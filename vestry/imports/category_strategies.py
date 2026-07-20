"""Preset category strategy trees offered during CSV import guided setup."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from vestry.onboarding.category_recommendations import (
    _BANK_FINANCIAL_FEES,
    _EDUCATION_DEVELOPMENT,
    _HOUSEHOLD_CARE,
    _HOUSEHOLD_CARE_BY_RESPONSIBILITY,
    _SHARED_SKELETON,
    _CatalogNode,
)

_DETAILED_EXTRAS: tuple[_CatalogNode, ...] = (
    _EDUCATION_DEVELOPMENT,
    _HOUSEHOLD_CARE,
    _HOUSEHOLD_CARE_BY_RESPONSIBILITY["dependent_children"],
    _HOUSEHOLD_CARE_BY_RESPONSIBILITY["pets"],
    _BANK_FINANCIAL_FEES,
)


def _nest(nodes: Sequence[_CatalogNode]) -> list[dict[str, Any]]:
    """Convert the flat catalog list (parents first) into a nested tree."""

    by_semantic_id: dict[str, dict[str, Any]] = {}
    roots: list[dict[str, Any]] = []
    for node in nodes:
        entry: dict[str, Any] = {
            "name": node.name,
            "category_type": node.category_type,
            "children": [],
        }
        by_semantic_id[node.semantic_id] = entry
        parent = (
            by_semantic_id.get(node.parent_semantic_id)
            if node.parent_semantic_id
            else None
        )
        if parent is not None:
            parent["children"].append(entry)
        else:
            roots.append(entry)
    return roots


def _essentials_tree() -> list[dict[str, Any]]:
    """Top-level skeleton groups; only income keeps its child categories."""

    nodes = [
        node
        for node in _SHARED_SKELETON
        if node.parent_semantic_id is None
        or node.parent_semantic_id == "income.sources"
    ]
    return _nest(nodes)


def _detailed_tree() -> list[dict[str, Any]]:
    return _nest((*_SHARED_SKELETON, *_DETAILED_EXTRAS))


def category_strategy_presets() -> tuple[dict[str, Any], ...]:
    return (
        {
            "id": "essentials",
            "name": "Essentials",
            "description": (
                "A compact starter tree: one group per spending area plus "
                "basic income sources. Best when you want quick, "
                "low-maintenance categorization."
            ),
            "tree": _essentials_tree(),
        },
        {
            "id": "detailed-lifestyle",
            "name": "Detailed lifestyle",
            "description": (
                "The full starter skeleton with sub-categories for housing, "
                "food, household care, education, and fees. Best when you "
                "want granular spending insight from day one."
            ),
            "tree": _detailed_tree(),
        },
    )


__all__ = ["category_strategy_presets"]
