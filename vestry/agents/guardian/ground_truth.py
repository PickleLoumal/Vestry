"""
Guardian Ground Truth Registry Builder.

Builds a flat list[GroundTruthEntry] from Quant and Scout data structures.
This is the "answer key" that the deterministic matcher compares extracted
numbers against.

Sources (from plan):
- QuantReport.metrics.net_worth.* (net_worth, total_assets, total_liabilities)
- QuantReport.metrics.burn_rate.* (mean, median)
- QuantReport.metrics.survival_runway.months
- QuantReport.metrics.cash_flow[] (income, expense, net per period)
- QuantReport.metrics.avg_monthly_income/expense/net_flow
- QuantReport.metrics.savings_rate
- QuantReport.metrics.shock_case.* (income_drop_pct, expense_increase_pct, recovery_months)
- Simulation: liquid_assets_pre/post, runway_pre/post_months
- IntelligencePayload.market_data[ticker].price/change_percent/pe_ratio
- IntelligencePayload.extracted_price
"""

from __future__ import annotations

import math
from typing import Any

from vestry.agents.guardian.verification import GroundTruthEntry
from vestry.logging import get_logger

logger = get_logger(__name__)


def build_registry(
    quant_data: dict[str, Any] | None = None,
    scout_data: dict[str, Any] | None = None,
) -> list[GroundTruthEntry]:
    """
    Build a flat ground truth registry from raw Quant and Scout dicts.

    Both inputs are the `.model_dump()` serializations of QuantReport
    and IntelligencePayload respectively. We traverse known paths
    and collect every numeric value worth verifying.

    Args:
        quant_data: Serialized QuantReport dict (or None).
        scout_data: Serialized IntelligencePayload dict (or None).

    Returns:
        Flat list of GroundTruthEntry for matcher consumption.
    """
    entries: list[GroundTruthEntry] = []

    if quant_data:
        entries.extend(_extract_quant(quant_data))

    if scout_data:
        entries.extend(_extract_scout(scout_data))

    logger.debug("ground_truth_built", entry_count=len(entries))
    return entries


# ---------------------------------------------------------------------------
# Quant extraction
# ---------------------------------------------------------------------------


def _extract_quant(data: dict[str, Any]) -> list[GroundTruthEntry]:
    """Extract ground truth entries from a QuantReport dict."""
    entries: list[GroundTruthEntry] = []
    metrics: dict[str, Any] = data.get("metrics", {})
    base_currency = "HKD"

    # --- Net Worth ---
    nw = metrics.get("net_worth")
    if isinstance(nw, dict):
        base_currency = str(nw.get("base_currency") or base_currency)
        currency_fmt = f"{base_currency} " + "{v:,.0f}"
        _add(entries, "Net Worth", nw.get("net_worth"), currency_fmt, "quant", base_currency)
        _add(entries, "Total Assets", nw.get("total_assets"), currency_fmt, "quant", base_currency)
        _add(entries, "Total Liabilities", nw.get("total_liabilities"), currency_fmt, "quant", base_currency)
        _add(entries, "MoM Change", nw.get("mom_change"), "{v:.1f}%", "quant", "%")

        # Asset breakdown items
        for item in nw.get("assets_breakdown", []):
            if isinstance(item, dict):
                _add(
                    entries,
                    item.get("name", "Asset"),
                    item.get("value"),
                    currency_fmt,
                    "quant",
                    base_currency,
                )
                _add(
                    entries,
                    f"{item.get('name', 'Asset')} Allocation",
                    item.get("allocation"),
                    "{v:.1f}%",
                    "quant",
                    "%",
                )

        # Financial structure
        fs = nw.get("financial_structure")
        if isinstance(fs, dict):
            _add(entries, "Operational Net Worth", fs.get("operational_net_worth"), currency_fmt, "quant", base_currency)
            _add(entries, "Liquidity Coverage", fs.get("liquidity_coverage_months"), "{v:.1f} months", "quant", "months")
            _add(entries, "Mortgage Debt", fs.get("mortgage_debt"), currency_fmt, "quant", base_currency)
            _add(entries, "Other Debt", fs.get("other_debt"), currency_fmt, "quant", base_currency)
            _add(entries, "Liquid Assets", fs.get("liquid_assets"), currency_fmt, "quant", base_currency)

    # --- Burn Rate ---
    br = metrics.get("burn_rate")
    if isinstance(br, dict):
        currency_fmt = f"{base_currency} " + "{v:,.0f}"
        _add(entries, "Burn Rate (Mean)", br.get("mean"), currency_fmt, "calc", base_currency)
        _add(entries, "Burn Rate (Median)", br.get("median"), currency_fmt, "calc", base_currency)

    # --- Survival Runway ---
    sr = metrics.get("survival_runway")
    if isinstance(sr, dict):
        _add(entries, "Runway", sr.get("months"), "{v:.1f} months", "calc", "months")

    # --- Cash Flow ---
    for cf in metrics.get("cash_flow", []):
        if isinstance(cf, dict):
            period = cf.get("period", "?")
            currency_fmt = f"{base_currency} " + "{v:,.0f}"
            _add(entries, f"Income ({period})", cf.get("income"), currency_fmt, "quant", base_currency)
            _add(entries, f"Expense ({period})", cf.get("expense"), currency_fmt, "quant", base_currency)
            _add(entries, f"Net ({period})", cf.get("net"), currency_fmt, "quant", base_currency)

    # --- Averages ---
    currency_fmt = f"{base_currency} " + "{v:,.0f}"
    _add(entries, "Avg Monthly Income", metrics.get("avg_monthly_income"), currency_fmt, "calc", base_currency)
    _add(entries, "Avg Monthly Expense", metrics.get("avg_monthly_expense"), currency_fmt, "calc", base_currency)
    _add(entries, "Avg Monthly Net Flow", metrics.get("avg_monthly_net_flow"), currency_fmt, "calc", base_currency)
    _add(entries, "Savings Rate", metrics.get("savings_rate"), "{v:.1f}%", "calc", "%")

    # --- Shock Case ---
    sc = metrics.get("shock_case")
    if isinstance(sc, dict):
        _add(entries, "Baseline Income", sc.get("baseline_income"), currency_fmt, "calc", base_currency)
        _add(entries, "Baseline Expense", sc.get("baseline_expense"), currency_fmt, "calc", base_currency)
        _add(entries, "Shock Income", sc.get("shock_income"), currency_fmt, "calc", base_currency)
        _add(entries, "Shock Expense", sc.get("shock_expense"), currency_fmt, "calc", base_currency)
        _add(entries, "Shock Burn", sc.get("shock_burn"), currency_fmt, "calc", base_currency)
        _add(entries, "Income Drop", sc.get("income_drop_pct"), "{v:.0f}%", "calc", "%")
        _add(entries, "Expense Increase", sc.get("expense_increase_pct"), "{v:.0f}%", "calc", "%")
        _add(entries, "Recovery Months", sc.get("recovery_months"), "{v} months", "calc", "months")

    # --- Simulation (SpendingSimulationReport) ---
    sim = data.get("simulation") or metrics.get("simulation")
    if isinstance(sim, dict):
        reporting_currency = sim.get("reporting_currency", "HKD")
        _add(entries, "Liquid Assets (Pre)", sim.get("liquid_assets_pre"), f"{reporting_currency} " + "{v:,.0f}", "calc", reporting_currency)
        _add(entries, "Liquid Assets (Post)", sim.get("liquid_assets_post"), f"{reporting_currency} " + "{v:,.0f}", "calc", reporting_currency)
        _add_if_numeric(entries, "Runway (Pre)", sim.get("runway_pre_months"), "{v:.1f} months", "calc", "months")
        _add_if_numeric(entries, "Runway (Post)", sim.get("runway_post_months"), "{v:.1f} months", "calc", "months")
        _add(entries, "Expense (Original)", sim.get("expense_original"), "{v:,.0f}", "quant", None)
        _add(
            entries,
            f"Expense ({reporting_currency})",
            sim.get("expense_reporting_amount", sim.get("expense_base_hkd")),
            f"{reporting_currency} " + "{v:,.0f}",
            "calc",
            reporting_currency,
        )
        _add(entries, "Safety Margin", sim.get("safety_margin_pct"), "{v:.0f}%", "calc", "%")

    return entries


# ---------------------------------------------------------------------------
# Scout extraction
# ---------------------------------------------------------------------------


def _extract_scout(data: dict[str, Any]) -> list[GroundTruthEntry]:
    """Extract ground truth entries from an IntelligencePayload dict."""
    entries: list[GroundTruthEntry] = []

    # --- Market Data ---
    for ticker, snapshot in data.get("market_data", {}).items():
        if not isinstance(snapshot, dict):
            continue

        currency = snapshot.get("currency", "USD")
        _add(entries, f"{ticker} Price", snapshot.get("price"), f"{currency} {{v:,.2f}}", "scout", currency)
        _add(entries, f"{ticker} Change", snapshot.get("change_percent"), "{v:.2f}%", "scout", "%")
        _add(entries, f"{ticker} P/E", snapshot.get("pe_ratio"), "{v:.2f}", "scout", None)

    # --- Extracted Price (affordability queries) ---
    _add(entries, "Extracted Price", data.get("extracted_price"), "HKD {v:,.0f}", "scout", "HKD")

    # --- Price Breakdown ---
    breakdown = data.get("price_breakdown")
    if isinstance(breakdown, dict):
        for component, amount in breakdown.items():
            _add(entries, f"Cost: {component}", amount, "HKD {v:,.0f}", "scout", "HKD")

    return entries


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _add(
    entries: list[GroundTruthEntry],
    label: str,
    value: Any,
    display_fmt: str,
    source: str,
    unit: str | None,
) -> None:
    """Add an entry if value is a valid finite number."""
    if value is None:
        return
    try:
        fval = float(value)
    except (TypeError, ValueError):
        return
    if not math.isfinite(fval):
        return

    display = display_fmt.format(v=fval)
    entries.append(
        GroundTruthEntry(
            label=label,
            value=fval,
            display_value=display,
            source=source,  # type: ignore[arg-type]
            unit=unit,
        )
    )


def _add_if_numeric(
    entries: list[GroundTruthEntry],
    label: str,
    value: Any,
    display_fmt: str,
    source: str,
    unit: str | None,
) -> None:
    """Like _add but also handles string 'Inf' from SimulationResult."""
    if value is None:
        return
    if isinstance(value, str):
        # SimulationResult.runway_pre/post_months can be "Inf"
        if value.lower() == "inf":
            return  # Skip infinite values — not verifiable
        try:
            value = float(value)
        except ValueError:
            return
    _add(entries, label, value, display_fmt, source, unit)
