from __future__ import annotations

from typing import Any


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _fmt_currency(amount: float, currency: str) -> str:
    return f"{currency} {amount:,.2f}"


def _fmt_months(months: float) -> str:
    return f"{months:.1f}个月"


def _add_currency_fact(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    currency: str,
    field_path: str,
    url: str | None = None,
) -> None:
    numeric = _coerce_float(value)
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
        "fact_scope": "derived",
        "field_path": field_path,
        "calculation_method": "Travel advisor budget calculation",
    }
    if url:
        row["url"] = url
        row["source"] = "scout"
        row["fact_scope"] = "external_market"
    rows.append(row)


def _add_month_fact(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    field_path: str,
) -> None:
    numeric = _coerce_float(value)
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
            "fact_scope": "derived",
            "field_path": field_path,
            "calculation_method": "Travel advisor recovery calculation",
        }
    )


def extract_travel_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    currency = str(payload.get("currency") or "HKD")

    for idx, scenario in enumerate(payload.get("scenarios") or []):
        if not isinstance(scenario, dict):
            continue
        name = str(scenario.get("name") or scenario.get("scenario_name") or idx)
        scenario_currency = str(scenario.get("currency") or currency)
        base_path = f"scenarios.{idx}"
        _add_currency_fact(
            rows,
            label=f"Trip Total ({name})",
            value=scenario.get("trip_total"),
            currency=scenario_currency,
            field_path=f"{base_path}.trip_total",
        )
        _add_currency_fact(
            rows,
            label=f"Remaining To Pay ({name})",
            value=scenario.get("remaining_to_pay"),
            currency=scenario_currency,
            field_path=f"{base_path}.remaining_to_pay",
        )
        _add_currency_fact(
            rows,
            label=f"Contingency ({name})",
            value=scenario.get("contingency"),
            currency=scenario_currency,
            field_path=f"{base_path}.contingency",
        )

    for idx, estimate in enumerate(payload.get("daily_cost_estimates") or []):
        if not isinstance(estimate, dict):
            continue
        source = estimate.get("source") or {}
        url = source.get("url") if isinstance(source, dict) else None
        label = str(estimate.get("label") or "Destination Daily Cost")
        _add_currency_fact(
            rows,
            label=label,
            value=estimate.get("amount"),
            currency=str(estimate.get("currency") or currency),
            field_path=f"daily_cost_estimates.{idx}.amount",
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
        _add_currency_fact(
            rows,
            label=f"Destination Budget Midpoint ({name})",
            value=scenario.get("amount_mid"),
            currency=scenario_currency,
            field_path=f"{base_path}.amount_mid",
            url=url,
        )
        _add_currency_fact(
            rows,
            label=f"Destination Budget Low ({name})",
            value=scenario.get("amount_low"),
            currency=scenario_currency,
            field_path=f"{base_path}.amount_low",
            url=url,
        )
        _add_currency_fact(
            rows,
            label=f"Destination Budget High ({name})",
            value=scenario.get("amount_high"),
            currency=scenario_currency,
            field_path=f"{base_path}.amount_high",
            url=url,
        )

    for idx, table_row in enumerate(payload.get("rows") or []):
        if not isinstance(table_row, dict):
            continue
        name = str(table_row.get("label") or table_row.get("scenario_id") or idx)
        base_path = f"rows.{idx}"
        _add_currency_fact(
            rows,
            label=f"Table Trip Total ({name})",
            value=table_row.get("trip_total"),
            currency=currency,
            field_path=f"{base_path}.trip_total",
        )
        _add_currency_fact(
            rows,
            label=f"Table Remaining To Pay ({name})",
            value=table_row.get("remaining_to_pay"),
            currency=currency,
            field_path=f"{base_path}.remaining_to_pay",
        )
        _add_currency_fact(
            rows,
            label=f"Table Post Trip Liquid Assets ({name})",
            value=table_row.get("post_trip_liquid_assets"),
            currency=currency,
            field_path=f"{base_path}.post_trip_liquid_assets",
        )
        _add_month_fact(
            rows,
            label=f"Table Recovery Months ({name})",
            value=table_row.get("recovery_months"),
            field_path=f"{base_path}.recovery_months",
        )

    recovery = payload.get("recovery")
    if isinstance(recovery, dict):
        _add_currency_fact(
            rows,
            label="Cash Recovery Gap",
            value=recovery.get("cash_recovery_gap"),
            currency=currency,
            field_path="recovery.cash_recovery_gap",
        )
        _add_currency_fact(
            rows,
            label="Monthly Recovery Capacity",
            value=recovery.get("monthly_recovery_capacity"),
            currency=currency,
            field_path="recovery.monthly_recovery_capacity",
        )
        _add_month_fact(
            rows,
            label="Cash Recovery Months",
            value=recovery.get("cash_recovery_months"),
            field_path="recovery.cash_recovery_months",
        )
        _add_month_fact(
            rows,
            label="Debt Payoff Months",
            value=recovery.get("debt_payoff_months"),
            field_path="recovery.debt_payoff_months",
        )
        _add_month_fact(
            rows,
            label="Overall Recovery Months",
            value=recovery.get("overall_recovery_months"),
            field_path="recovery.overall_recovery_months",
        )

    return rows
