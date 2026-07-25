from __future__ import annotations

import dataclasses
import math
from typing import Any

from pydantic import BaseModel

from vestry.agents.travel.calcs import (
    TravelBudgetInput,
    TravelScenarioInput,
    build_travel_budget,
    compare_travel_scenarios,
    compute_recovery_plan,
)
from vestry.attribution.anchors import (
    BLOCK_ANCHOR_RENDER_CONTRACT,
    artifact_anchor,
)

_TRAVEL_AFFORDABILITY_SCENARIO_ORDER = (
    "user_budget",
    "minimum",
    "economy",
    "comfortable",
)
_TRAVEL_AFFORDABILITY_COLUMNS = (
    {
        "key": "label",
        "label": "方案",
        "value_type": "text",
        "source": "input",
    },
    {
        "key": "trip_total",
        "label": "总预算",
        "value_type": "currency",
        "source": "input",
    },
    {
        "key": "remaining_to_pay",
        "label": "剩余待付",
        "value_type": "currency",
        "source": "backend",
    },
    {
        "key": "post_trip_liquid_assets",
        "label": "旅行后流动资产",
        "value_type": "currency",
        "source": "backend",
    },
    {
        "key": "spend_to_liquid_assets_ratio",
        "label": "占流动资产比例",
        "value_type": "percent",
        "source": "backend",
    },
    {
        "key": "recovery_months",
        "label": "恢复周期",
        "value_type": "months",
        "source": "backend",
    },
    {
        "key": "is_within_threshold",
        "label": "达标",
        "value_type": "boolean",
        "source": "backend",
    },
    {
        "key": "verdict",
        "label": "判断",
        "value_type": "text",
        "source": "llm_text",
    },
)


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    if isinstance(value, list):
        return [_normalize_output(item) for item in value]
    if isinstance(value, dict):
        return {k: _normalize_output(v) for k, v in value.items()}
    return value


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) and numeric >= 0 else None
    try:
        numeric = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) and numeric >= 0 else None


def _money(value: float) -> float:
    return round(float(value), 2)


def _format_percent(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _display_money(value: float, currency: str) -> str:
    return f"{currency} {_money(value):,.2f}"


def _scenario_label(scenario_id: str, fallback: str | None = None) -> str:
    labels = {
        "user_budget": "用户预算",
        "minimum": "最低",
        "economy": "经济",
        "comfortable": "舒适",
    }
    return labels.get(scenario_id, fallback or scenario_id)


def _normalize_scenario_id(value: Any) -> str:
    return str(value or "").strip()


def _travel_affordability_missing_inputs(
    *,
    scenarios: list[dict[str, Any]],
    liquid_assets: float | None,
) -> list[str]:
    missing: list[str] = []
    by_id = {_normalize_scenario_id(row.get("scenario_id")): row for row in scenarios}
    for scenario_id in _TRAVEL_AFFORDABILITY_SCENARIO_ORDER:
        row = by_id.get(scenario_id)
        if row is None:
            missing.append(f"scenario:{scenario_id}")
            continue
        if _coerce_float(row.get("trip_total")) is None:
            missing.append(f"trip_total:{scenario_id}")
    if liquid_assets is None:
        missing.append("liquid_assets")
    return missing


def _travel_affordability_artifact_id(destination: str | None = None) -> str:
    base = str(destination or "travel").strip().lower()
    slug = "".join(ch if ch.isalnum() else "_" for ch in base).strip("_")
    slug = "_".join(part for part in slug.split("_") if part)[:48] or "travel"
    return f"travel_budget_affordability_{slug}"


async def travel_budget_builder_impl(
    scenarios: list[dict[str, Any]],
    currency: str,
) -> dict[str, Any]:
    built = [
        _normalize_output(build_travel_budget(TravelBudgetInput(**scenario)))
        for scenario in scenarios
    ]
    return {"currency": currency, "scenarios": built}


async def travel_scenario_compare_impl(
    scenarios: list[dict[str, Any]],
    max_recovery_months: int | None = None,
    max_spend_to_liquid_assets_ratio: float | None = None,
    liquid_assets: float | None = None,
) -> dict[str, Any]:
    comparison = compare_travel_scenarios(
        [TravelScenarioInput(**scenario) for scenario in scenarios],
        max_recovery_months=max_recovery_months,
        max_spend_to_liquid_assets_ratio=max_spend_to_liquid_assets_ratio,
        liquid_assets=liquid_assets,
    )
    return _normalize_output(comparison)


async def travel_budget_affordability_table_impl(
    scenarios: list[dict[str, Any]],
    *,
    currency: str,
    liquid_assets: float | None = None,
    prepaid_amount: float = 0.0,
    monthly_recovery_capacity: float | None = None,
    max_recovery_months: int | None = None,
    max_spend_to_liquid_assets_ratio: float | None = None,
    destination: str | None = None,
) -> dict[str, Any]:
    normalized_liquid_assets = _coerce_float(liquid_assets)
    normalized_prepaid = _coerce_float(prepaid_amount) or 0.0
    normalized_capacity = _coerce_float(monthly_recovery_capacity)
    missing_inputs = _travel_affordability_missing_inputs(
        scenarios=scenarios,
        liquid_assets=normalized_liquid_assets,
    )
    if missing_inputs:
        return {
            "table_kind": "travel_budget_affordability",
            "currency": currency,
            "missing_inputs": missing_inputs,
            "artifact": None,
        }

    by_id = {_normalize_scenario_id(row.get("scenario_id")): row for row in scenarios}
    rows: list[dict[str, Any]] = []
    compare_inputs: list[dict[str, Any]] = []
    for scenario_id in _TRAVEL_AFFORDABILITY_SCENARIO_ORDER:
        source = by_id[scenario_id]
        trip_total = _coerce_float(source.get("trip_total")) or 0.0
        remaining_to_pay = _money(max(0.0, trip_total - normalized_prepaid))
        post_trip_assets = _money(
            max(0.0, (normalized_liquid_assets or 0.0) - remaining_to_pay)
        )
        ratio = (
            remaining_to_pay / normalized_liquid_assets
            if normalized_liquid_assets and normalized_liquid_assets > 0
            else None
        )
        recovery_months: int | None = None
        if normalized_capacity is not None and normalized_capacity > 0:
            recovery_months = math.ceil(remaining_to_pay / normalized_capacity)
        compare_inputs.append(
            {
                "name": scenario_id,
                "trip_total": remaining_to_pay,
                "recovery_months": recovery_months,
            }
        )
        rows.append(
            {
                "scenario_id": scenario_id,
                "label": str(source.get("label") or _scenario_label(scenario_id)),
                "trip_total": _money(trip_total),
                "trip_total_display": _display_money(trip_total, currency),
                "remaining_to_pay": remaining_to_pay,
                "remaining_to_pay_display": _display_money(remaining_to_pay, currency),
                "post_trip_liquid_assets": post_trip_assets,
                "post_trip_liquid_assets_display": _display_money(
                    post_trip_assets,
                    currency,
                ),
                "spend_to_liquid_assets_ratio": ratio,
                "spend_to_liquid_assets_ratio_display": _format_percent(ratio),
                "recovery_months": recovery_months,
                "recovery_months_display": (
                    f"{recovery_months} mo" if recovery_months is not None else "—"
                ),
                "verdict": str(source.get("verdict") or "").strip(),
                "source": source.get("source") or None,
            }
        )

    comparison = compare_travel_scenarios(
        [TravelScenarioInput(**scenario) for scenario in compare_inputs],
        max_recovery_months=max_recovery_months,
        max_spend_to_liquid_assets_ratio=max_spend_to_liquid_assets_ratio,
        liquid_assets=normalized_liquid_assets,
    )
    assessments = {row.name: row for row in comparison.scenarios}
    for row in rows:
        assessment = assessments.get(row["scenario_id"])
        row["is_within_threshold"] = (
            assessment.is_within_threshold if assessment is not None else False
        )
        row["is_within_threshold_display"] = (
            "Yes" if row["is_within_threshold"] else "No"
        )
        row["warnings"] = assessment.warnings if assessment is not None else []

    artifact = {
        "artifact_id": _travel_affordability_artifact_id(destination),
        "kind": "table",
        "title": "Travel budget affordability",
        "mime_type": "application/vnd.vestry.table+json",
        "data": {
            "table_kind": "travel_budget_affordability",
            "columns": list(_TRAVEL_AFFORDABILITY_COLUMNS),
            "rows": rows,
            "currency": currency,
        },
        "source_ids": [],
        "metadata": {
            "inline": True,
            "placement": "after_intro",
            "table_kind": "travel_budget_affordability",
        },
    }
    return {
        "table_kind": "travel_budget_affordability",
        "currency": currency,
        "missing_inputs": [],
        "recommended_scenario": comparison.recommended_scenario,
        "columns": list(_TRAVEL_AFFORDABILITY_COLUMNS),
        "rows": rows,
        "artifact": artifact,
        "_artifacts": [artifact],
        "answer_part": {
            "type": "artifact_ref",
            "artifact_id": artifact["artifact_id"],
        },
        "answer_token": artifact_anchor(str(artifact["artifact_id"])),
        "render_contract": (
            BLOCK_ANCHOR_RENDER_CONTRACT
            + " Do not recreate these rows as a Markdown table."
        ),
    }


async def travel_recovery_plan_impl(**kwargs: Any) -> dict[str, Any]:
    currency = str(kwargs.pop("currency"))
    recovery = compute_recovery_plan(**kwargs)
    return {
        "currency": currency,
        "recovery": _normalize_output(recovery),
    }
