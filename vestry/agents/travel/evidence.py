from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.attribution.tool_evidence import (
    materialize_observations as _materialize_observations,
)


def _coerce_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = (
            value
            if isinstance(value, Decimal)
            else Decimal(str(value).replace(",", ""))
        )
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _fmt_currency(amount: Decimal, currency: str) -> str:
    return f"{currency} {amount:,.2f}"


def _fmt_months(months: Decimal) -> str:
    return f"{months:.1f}个月"


def _add_currency_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    currency: str,
    locator: str,
    url: str | None = None,
) -> None:
    numeric = _coerce_decimal(value)
    if numeric is None:
        return
    row = {
        "source": "calc",
        "kind": "derived",
        "label": label,
        "numeric_value": numeric,
        "display_value": _fmt_currency(numeric, currency),
        "unit": "currency",
        "currency": currency,
        "scope": "derived",
        "locator": locator,
        "calculation_method": "Travel advisor budget calculation",
    }
    if url:
        row["url"] = url
        row["source"] = "scout"
        row["scope"] = "external_market"
    rows.append(row)


def _add_month_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    locator: str,
) -> None:
    numeric = _coerce_decimal(value)
    if numeric is None:
        return
    rows.append(
        {
            "source": "calc",
            "kind": "simulation",
            "label": label,
            "numeric_value": numeric,
            "display_value": _fmt_months(numeric),
            "unit": "months",
            "scope": "derived",
            "locator": locator,
            "calculation_method": "Travel advisor recovery calculation",
        }
    )


def extract_travel_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = str(payload["currency"])

    for idx, scenario in enumerate(payload.get("scenarios") or []):
        if not isinstance(scenario, dict):
            continue
        name = str(scenario.get("name") or scenario.get("scenario_name") or idx)
        scenario_currency = str(scenario.get("currency") or currency)
        base_path = f"scenarios.{idx}"
        _add_currency_evidence(
            rows,
            label=f"Trip Total ({name})",
            value=scenario.get("trip_total"),
            currency=scenario_currency,
            locator=f"{base_path}.trip_total",
        )
        _add_currency_evidence(
            rows,
            label=f"Remaining To Pay ({name})",
            value=scenario.get("remaining_to_pay"),
            currency=scenario_currency,
            locator=f"{base_path}.remaining_to_pay",
        )
        _add_currency_evidence(
            rows,
            label=f"Contingency ({name})",
            value=scenario.get("contingency"),
            currency=scenario_currency,
            locator=f"{base_path}.contingency",
        )

    for idx, estimate in enumerate(payload.get("daily_cost_estimates") or []):
        if not isinstance(estimate, dict):
            continue
        source = estimate.get("source") or {}
        url = source.get("url") if isinstance(source, dict) else None
        label = str(estimate.get("label") or "Destination Daily Cost")
        _add_currency_evidence(
            rows,
            label=label,
            value=estimate.get("amount"),
            currency=str(estimate.get("currency") or currency),
            locator=f"daily_cost_estimates.{idx}.amount",
            url=url,
        )

    for idx, scenario in enumerate(payload.get("budget_scenarios") or []):
        if not isinstance(scenario, dict):
            continue
        name = str(scenario.get("name") or idx)
        scenario_currency = str(scenario.get("currency") or currency)
        source_urls = scenario.get("source_urls")
        url = (
            source_urls[0]
            if isinstance(source_urls, list)
            and source_urls
            and isinstance(source_urls[0], str)
            else None
        )
        base_path = f"budget_scenarios.{idx}"
        _add_currency_evidence(
            rows,
            label=f"Destination Budget Midpoint ({name})",
            value=scenario.get("amount_mid"),
            currency=scenario_currency,
            locator=f"{base_path}.amount_mid",
            url=url,
        )
        _add_currency_evidence(
            rows,
            label=f"Destination Budget Low ({name})",
            value=scenario.get("amount_low"),
            currency=scenario_currency,
            locator=f"{base_path}.amount_low",
            url=url,
        )
        _add_currency_evidence(
            rows,
            label=f"Destination Budget High ({name})",
            value=scenario.get("amount_high"),
            currency=scenario_currency,
            locator=f"{base_path}.amount_high",
            url=url,
        )

    for idx, table_row in enumerate(payload.get("rows") or []):
        if not isinstance(table_row, dict):
            continue
        name = str(table_row.get("label") or table_row.get("scenario_id") or idx)
        base_path = f"rows.{idx}"
        _add_currency_evidence(
            rows,
            label=f"Table Trip Total ({name})",
            value=table_row.get("trip_total"),
            currency=currency,
            locator=f"{base_path}.trip_total",
        )
        _add_currency_evidence(
            rows,
            label=f"Table Remaining To Pay ({name})",
            value=table_row.get("remaining_to_pay"),
            currency=currency,
            locator=f"{base_path}.remaining_to_pay",
        )
        _add_currency_evidence(
            rows,
            label=f"Table Post Trip Liquid Assets ({name})",
            value=table_row.get("post_trip_liquid_assets"),
            currency=currency,
            locator=f"{base_path}.post_trip_liquid_assets",
        )
        _add_month_evidence(
            rows,
            label=f"Table Recovery Months ({name})",
            value=table_row.get("recovery_months"),
            locator=f"{base_path}.recovery_months",
        )

    recovery = payload.get("recovery")
    if isinstance(recovery, dict):
        _add_currency_evidence(
            rows,
            label="Cash Recovery Gap",
            value=recovery.get("cash_recovery_gap"),
            currency=currency,
            locator="recovery.cash_recovery_gap",
        )
        _add_currency_evidence(
            rows,
            label="Monthly Recovery Capacity",
            value=recovery.get("monthly_recovery_capacity"),
            currency=currency,
            locator="recovery.monthly_recovery_capacity",
        )
        _add_month_evidence(
            rows,
            label="Cash Recovery Months",
            value=recovery.get("cash_recovery_months"),
            locator="recovery.cash_recovery_months",
        )
        _add_month_evidence(
            rows,
            label="Debt Payoff Months",
            value=recovery.get("debt_payoff_months"),
            locator="recovery.debt_payoff_months",
        )
        _add_month_evidence(
            rows,
            label="Overall Recovery Months",
            value=recovery.get("overall_recovery_months"),
            locator="recovery.overall_recovery_months",
        )

    return _materialize_observations(rows)
