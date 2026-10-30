"""Bounded, reference-preserving model views for finance tools."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from vestry.attribution.references import model_evidence_cell


def _materialized_evidence(output: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = output.get("evidence")
    if not isinstance(evidence, list):
        return []
    return [entry for entry in evidence if isinstance(entry, dict)]


def _cell(entry: dict[str, Any]) -> dict[str, str] | None:
    handle = entry.get("handle")
    item = entry.get("item")
    if not isinstance(handle, dict) or not isinstance(item, dict):
        return None
    reference = str(entry.get("model_ref") or "").strip()
    value = str(handle.get("display_value") or item.get("display_value") or "").strip()
    if not reference or not value:
        return None
    return model_evidence_cell(reference, item)


def _item(entry: dict[str, Any]) -> dict[str, Any]:
    item = entry.get("item")
    return item if isinstance(item, dict) else {}


def _quantity(entry: dict[str, Any]) -> dict[str, Any]:
    quantity = _item(entry).get("quantity")
    return quantity if isinstance(quantity, dict) else {}


def _metadata(entry: dict[str, Any]) -> dict[str, Any]:
    metadata = _item(entry).get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _measure(entry: dict[str, Any]) -> str:
    quantity = _quantity(entry)
    metadata = _metadata(entry)
    semantic_key = quantity.get("semantic_key") or {}
    measure = str(
        metadata.get("metric_type")
        or semantic_key.get("metric_id")
        or quantity.get("measure")
        or ""
    ).strip()
    if measure:
        return measure
    locator = str(_item(entry).get("locator") or "").rstrip("/")
    return locator.rsplit("/", 1)[-1].rsplit(".", 1)[-1]


def _entity_scope(entry: dict[str, Any]) -> str:
    return str(
        _quantity(entry).get("entity_scope")
        or _metadata(entry).get("entity_scope")
        or ""
    ).strip()


def _metric_index(
    evidence: Iterable[dict[str, Any]],
) -> dict[tuple[str, str], dict[str, str]]:
    indexed: dict[tuple[str, str], dict[str, str]] = {}
    for entry in evidence:
        cell = _cell(entry)
        measure = _measure(entry)
        if cell is None or not measure:
            continue
        indexed[(_entity_scope(entry), measure)] = cell
    return indexed


def _locator_index(
    evidence: Iterable[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    indexed: dict[str, dict[str, str]] = {}
    for entry in evidence:
        cell = _cell(entry)
        locator = str(_item(entry).get("locator") or "").strip()
        if cell is not None and locator:
            indexed[locator] = cell
    return indexed


def _base_projection(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text") or "",
        "availability": output.get("availability"),
    }


_MACRO_STATE_FIELDS = ("source", "retrieved_at", "source_issues")


def _project_financial_evidence_entry(
    entry: dict[str, Any],
) -> dict[str, Any] | None:
    cell = _cell(entry)
    if cell is None:
        return None
    item = _item(entry)
    quantity = _quantity(entry)
    metadata = _metadata(entry)
    projected = {
        **cell,
        "label": item.get("label"),
        "kind": item.get("kind"),
        "field": item.get("locator"),
        "temporal_scope": quantity.get("temporal_scope"),
        "entity_scope": quantity.get("entity_scope") or metadata.get("entity_scope"),
        "measure": quantity.get("measure"),
        "aggregation": quantity.get("aggregation"),
        "scenario_id": quantity.get("scenario_id"),
    }
    return {key: value for key, value in projected.items() if value is not None}


def project_macro_indicators_for_model(output: Any) -> Any:
    """Project macro observations while keeping quantities reference-owned."""

    if not isinstance(output, dict):
        return output

    query_scope = output.get("query_scope")
    scope = (
        {
            key: query_scope.get(key)
            for key in (
                "ledger_id",
                "entity_scope",
                "tool_name",
                "as_of",
                "timezone",
                "reporting_currency",
                "start_date",
                "end_date",
                "category_range",
                "respect_ei_exclusion",
                "scope_fingerprint",
            )
            if query_scope.get(key) is not None
        }
        if isinstance(query_scope, dict)
        else None
    )
    health = output.get("health")
    health_projection = (
        {
            key: health.get(key)
            for key in (
                "status",
                "available_sources",
                "failed_sources",
                "missing_data_types",
                "stale_data_warning",
                "user_action_required",
            )
            if health.get(key) is not None
        }
        if isinstance(health, dict)
        else None
    )
    projection = {
        **_base_projection(output),
        "claim_constraints": output.get("claim_constraints") or [],
        "scope": scope,
        "health": health_projection,
        "state": {field: output.get(field) for field in _MACRO_STATE_FIELDS},
        "evidence": [
            projected
            for entry in _materialized_evidence(output)
            if (projected := _project_financial_evidence_entry(entry)) is not None
        ],
    }

    observations = output.get("observations")
    projection["observation_identity"] = [
        {
            key: observation.get(key)
            for key in (
                "metric_id",
                "unit",
                "entity_id",
                "observation_date",
                "provider",
                "source_key",
            )
        }
        for observation in observations or []
        if isinstance(observation, dict)
    ]
    return projection


_EXECUTION_CORE = {
    "allocated_amount": "budget",
    "spent": "spent",
    "remaining": "remaining",
    "utilization_pct": "utilization",
}
_EXECUTION_DETAIL = {
    "period_daily_budget_amount": "planned_daily_budget",
    "daily_budget_amount": "remaining_daily_budget",
    "allocation_pct": "allocation_share",
    "overspend_amount": "overspend_amount",
    "overspend_pct": "overspend_pct",
}


__all__ = [
    "project_macro_indicators_for_model",
]
