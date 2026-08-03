"""
Quant tools factory for the Responses-native orchestrator.

This module exposes:
- Explicit `*_impl` helpers reusable by non-LLM callers
- `BaseTool` wrappers that bind a `QuantAgent` via factory injection
"""

from __future__ import annotations

import dataclasses
import math
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel

from vestry.agents.quant.calc import (
    FormulaError,
    formula_numeric_literals,
    formula_variable_names,
    positional_formula,
    safe_eval,
)
from vestry.agents.quant.engines.cashflow import validate_monte_carlo_controls
from vestry.agents.quant.reports import build_report
from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.formula_constants import normalize_typed_formula_constant
from vestry.attribution.formula_semantics import (
    declared_quantity_signature,
    infer_formula_quantity_signature,
    quantity_signature,
    quantity_signatures_compatible,
)
from vestry.attribution.scope import formula_scope_payload
from vestry.domain.financial_metrics import SavingsRate
from vestry.domain.health import DataHealthReport
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.runtime_context import get_runtime_user_id

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent


import structlog

logger = structlog.get_logger(__name__)

DEFAULT_SHOCK_INCOME_DROP_PCT = 0.2
DEFAULT_SHOCK_EXPENSE_INCREASE_PCT = 0.15
MAX_MARKET_HISTORICAL_TICKERS = 10
_ALLOWED_MARKET_SYMBOL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-=^_")
_ALLOWED_MARKET_PERIODS = frozenset({"1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"})
SHOCK_PROFILE_PRESETS: dict[str, tuple[float, float]] = {
    "mild": (0.1, 0.05),
    "standard": (0.2, 0.15),
    "severe": (0.3, 0.2),
}


def _normalize_market_tickers(tickers: list[str]) -> list[str]:
    if not isinstance(tickers, list):
        raise ValueError("tickers must be a list")

    normalized: list[str] = []
    seen: set[str] = set()
    for raw in tickers:
        symbol = str(raw or "").strip().upper()
        if not symbol:
            continue
        if len(symbol) > 20 or any(
            ch not in _ALLOWED_MARKET_SYMBOL_CHARS for ch in symbol
        ):
            raise ValueError(f"Invalid ticker symbol: {symbol!r}")
        if symbol not in seen:
            normalized.append(symbol)
            seen.add(symbol)

    if not normalized:
        raise ValueError("At least one ticker is required")
    if len(normalized) > MAX_MARKET_HISTORICAL_TICKERS:
        raise ValueError(
            f"Too many tickers; maximum is {MAX_MARKET_HISTORICAL_TICKERS}"
        )
    return normalized


def _normalize_market_period(period: str) -> str:
    normalized = str(period or "").strip().lower()
    if normalized not in _ALLOWED_MARKET_PERIODS:
        raise ValueError(
            "Unsupported period; use one of "
            + ", ".join(sorted(_ALLOWED_MARKET_PERIODS))
        )
    return normalized


def _required_currency(value: object, *, context: str) -> str:
    currency = str(value or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise RuntimeError(f"{context} currency must be a three-letter code")
    return currency


def _required_financial_float(
    payload: dict[str, Any],
    key: str,
    *,
    context: str,
) -> float:
    value = payload.get(key)
    if value is None or isinstance(value, bool):
        raise RuntimeError(f"{context} {key} is missing")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{context} {key} is not numeric") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"{context} {key} is not finite")
    return number


def _health_to_dict(health: DataHealthReport) -> dict[str, Any]:
    return dataclasses.asdict(health)


# Fixed, number-free base phrases per tool kind. These become the model-visible
# summary once these tools are projected to evidence-only, so they must contain
# no visible quantities under the attribution parser.
_SUMMARY_TEXT_BASE: dict[str, str] = {
    "deep_scan": "Full financial health scan completed from ledger data.",
    "balance": "Net worth and balance sheet retrieved from the ledger.",
    "expenses": "Expense breakdown by category retrieved from the ledger.",
    "income": "Income breakdown by source retrieved from the ledger.",
    "cashflow": "Monthly cash flow series retrieved from the ledger.",
    "budget": "Budget-fit diagnostics computed from recent ledger activity.",
    "simulation": "Spending affordability simulation completed from ledger data.",
}


def _qualitative_status_clause(status: str | None) -> str:
    """Map a raw status string to a fixed, number-free clause.

    Never echoes the input verbatim, so numeric/percentage statuses can never
    leak through. Unknown statuses degrade to a generic qualitative clause.
    """
    if not status:
        return ""
    normalized = str(status).strip().lower()
    if not normalized:
        return ""
    clause_by_keyword: tuple[tuple[tuple[str, ...], str], ...] = (
        (("critical", "danger", "severe"), " Status reads as critical."),
        (("warning", "caution", "elevated", "risk"), " Status reads as elevated."),
        (("healthy", "stable", "good", "strong", "ok"), " Status reads as healthy."),
        (
            ("limited", "n/a", "unknown", "insufficient"),
            " Status is limited or unavailable.",
        ),
    )
    for keywords, clause in clause_by_keyword:
        if any(word in normalized for word in keywords):
            return clause
    return " A qualitative status is available."


def _qualitative_summary_text(
    kind: str,
    *,
    status: str | None = None,
) -> str:
    """Return a SHORT, qualitative, number-free summary for a quant tool kind.

    Derived only from non-numeric inputs (kind, qualitative status words).
    Deterministic and never interpolates a numeric field.
    """
    base = _SUMMARY_TEXT_BASE.get(kind, "Quant analysis completed from ledger data.")
    clause = _qualitative_status_clause(status)
    return (base + clause).strip()


async def _resolve_base_financials(agent: "QuantAgent") -> dict[str, float | str]:
    """Query ledger for base financial metrics shared across multiple tools.

    Returns a dict with keys: liquid_assets, monthly_income, monthly_expense,
    net_worth, total_assets, total_liabilities, reporting_currency.
    """
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=6,
        as_of=ledger_business_date(),
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    from vestry.onboarding.baseline_resolver import FinancialBaselineResolver

    baseline = await FinancialBaselineResolver().resolve(
        owner_user_id=getattr(agent.sql_repo, "_owner_user_id", None),
        cash_flow=cash_flow,
    )
    cash_flow_incomes = [
        _required_financial_float(row, "income", context="cash-flow row")
        for row in cash_flow
    ]
    cash_flow_expenses = [
        _required_financial_float(row, "expense", context="cash-flow row")
        for row in cash_flow
    ]
    avg_expense = (
        sum(cash_flow_expenses) / len(cash_flow_expenses)
        if cash_flow_expenses
        else 0.0
    )
    if baseline is not None:
        avg_expense = float(baseline["monthly_expense"])
    elif not cash_flow:
        raise RuntimeError("base financials require cash-flow or onboarding baseline")
    net_worth_data = await agent.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)
    reporting_currency = _required_currency(
        net_worth_data.get("reporting_currency"),
        context="ledger reporting",
    )
    fs = net_worth_data.get("financial_structure")
    if not isinstance(fs, dict):
        raise RuntimeError("ledger financial structure is missing")

    monthly_income = (
        sum(cash_flow_incomes) / len(cash_flow_incomes)
        if cash_flow_incomes
        else 0.0
    )
    monthly_expense = avg_expense
    if baseline is not None:
        monthly_income = float(baseline["monthly_income"])

    return {
        "liquid_assets": _required_financial_float(
            fs, "liquid_assets", context="financial structure"
        ),
        "monthly_income": monthly_income,
        "monthly_expense": monthly_expense,
        "net_worth": _required_financial_float(
            net_worth_data, "net_worth", context="net worth"
        ),
        "total_assets": _required_financial_float(
            net_worth_data, "total_assets", context="net worth"
        ),
        "total_liabilities": _required_financial_float(
            net_worth_data, "total_liabilities", context="net worth"
        ),
        "reporting_currency": reporting_currency,
    }


def _resolve(given: float | None, auto: float, name: str) -> float:
    """Use the LLM-provided value if present, otherwise fall back to auto-resolved."""
    if given is not None:
        return given
    logger.debug("auto_resolved_param", param=name, value=auto)
    return auto


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _model_dump_json_safe(value)
    if dataclasses.is_dataclass(value):
        return _normalize_output(dataclasses.asdict(value))
    try:
        import pandas as pd

        if isinstance(value, pd.DataFrame):
            return _normalize_output(value.to_dict(orient="list"))
    except Exception:
        pass
    if isinstance(value, dict):
        return {str(key): _normalize_output(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_normalize_output(item) for item in value]
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return _normalize_output(value.__dict__)
    return value


async def _financial_output(agent: "QuantAgent", value: Any) -> Any:
    normalized = _normalize_output(value)
    if not isinstance(normalized, dict):
        return normalized
    reporting_currency = _required_currency(
        await agent.sql_repo.get_reporting_currency(),
        context="ledger reporting",
    )
    normalized.setdefault("reporting_currency", reporting_currency)
    return normalized


def _model_dump_json_safe(value: Any) -> Any:
    if not hasattr(value, "model_dump"):
        return value
    try:
        return value.model_dump(mode="json")
    except TypeError:
        return value.model_dump()


def _build_light_report(
    agent: "QuantAgent",
    expenses: list[dict[str, Any]] | None = None,
    incomes: list[dict[str, Any]] | None = None,
    cash_flow: list[dict[str, float]] | None = None,
    net_worth: dict[str, Any] | None = None,
    tx_count: int = 0,
    meta: dict[str, Any] | None = None,
) -> Any:
    burn_series = [
        max(-_required_financial_float(cf, "net", context="cash-flow row"), 0.0)
        for cf in (cash_flow or [])
    ]
    scoring_engine = getattr(agent, "scoring_engine", None)
    if scoring_engine is not None:
        burn_stats = scoring_engine.calculate_burn_stats(burn_series)
    else:
        burn_stats = {
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "mad": 0.0,
            "volatility": "unknown",
        }

    report = build_report(
        expenses=expenses or [],
        incomes=incomes or [],
        cash_flow=cash_flow or [],
        burn_stats=burn_stats,
        runway={
            "months": None,
            "state": "unavailable",
            "status": "N/A - Limited Query",
            "recommendation": "",
        },
        shock_case={
            "baseline_income": 0.0,
            "baseline_expense": 0.0,
            "baseline_net": 0.0,
            "shock_income": 0.0,
            "shock_expense": 0.0,
            "shock_net": 0.0,
            "shock_burn": 0.0,
            "income_drop_pct": 0.0,
            "expense_increase_pct": 0.0,
            "recovery_months": 0,
        },
        anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
        tx_count=tx_count,
        net_worth=net_worth,
    )

    if meta:
        report.meta.update(meta)

    return report


_VALID_DEEP_SCAN_WINDOWS = (3, 6, 12)


def _annotate_deep_scan_report_dict(
    report_dict: dict[str, Any],
    *,
    cash_flow_months: int,
) -> dict[str, Any]:
    """Attach canonical context so downstream fact extraction can disambiguate runway."""
    meta = report_dict.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        report_dict["meta"] = meta
    meta["query_type"] = "deep_scan"
    meta["cash_flow_months"] = cash_flow_months
    return report_dict


def _to_dataframe(data: dict[str, Any]):
    import pandas as pd

    if isinstance(data, pd.DataFrame):
        return data
    if isinstance(data, dict):
        return pd.DataFrame(data)
    raise ValueError("historical_returns must be a dict or DataFrame")


def _extract_deep_scan_summary(report_dict: dict[str, Any]) -> dict[str, Any]:
    """Extract lightweight summary from a QuantReport dict for SSE metadata.

    The full ``report`` key is stripped by _HEAVY_KEYS in the orchestrator,
    so we surface the most useful numbers under a separate ``summary`` key
    that passes through to the frontend ThinkingBlock.
    """
    summary: dict[str, Any] = {}
    metrics = report_dict.get("metrics") or {}

    nw = metrics.get("net_worth") or {}
    if nw:
        for k in ("net_worth", "total_assets", "total_liabilities"):
            if k in nw:
                summary[k] = nw[k]
        fs = nw.get("financial_structure") or {}
        coverage = fs.get("liquidity_coverage") if isinstance(fs, dict) else None
        if isinstance(coverage, dict) and coverage.get("state") == "available":
            summary["zero_income_emergency_coverage_months"] = coverage.get("months")

    br = metrics.get("burn_rate") or {}
    if br:
        if "mean" in br:
            summary["avg_burn"] = br["mean"]
        if "volatility" in br:
            summary["volatility"] = br["volatility"]

    sr = metrics.get("survival_runway") or {}
    if sr:
        if "months" in sr:
            summary["net_burn_runway_months"] = sr["months"]
        if "state" in sr:
            summary["net_burn_runway_state"] = sr["state"]
        if "status" in sr:
            summary["net_burn_runway_status"] = sr["status"]

    savings_rate_percent = metrics.get("savings_rate_percent")
    if savings_rate_percent is not None:
        summary["savings_rate_percent"] = savings_rate_percent

    sc = metrics.get("shock_case") or {}
    if sc:
        if "shock_net" in sc:
            summary["shock_net"] = sc["shock_net"]
        if "recovery_months" in sc:
            summary["recovery_months"] = sc["recovery_months"]

    return summary


async def quant_deep_scan_impl(
    agent: "QuantAgent",
    cash_flow_series: list[float] | None = None,
    current_cash: float = 0.0,
    cash_flow_months: int = 3,
    shock_profile: str | None = None,
    shock_income_drop_pct: float | None = None,
    shock_expense_increase_pct: float | None = None,
    fx_rates: dict[str, float] | None = None,
) -> dict[str, Any]:
    if cash_flow_months not in _VALID_DEEP_SCAN_WINDOWS:
        cash_flow_months = min(
            _VALID_DEEP_SCAN_WINDOWS, key=lambda w: abs(w - cash_flow_months)
        )

    shock_profile_value = (
        shock_profile.strip().lower()
        if isinstance(shock_profile, str) and shock_profile.strip()
        else None
    )

    if shock_profile_value in SHOCK_PROFILE_PRESETS:
        default_income, default_expense = SHOCK_PROFILE_PRESETS[shock_profile_value]
        if shock_income_drop_pct is None:
            shock_income_drop_pct = default_income
        if shock_expense_increase_pct is None:
            shock_expense_increase_pct = default_expense

    if shock_income_drop_pct is None:
        shock_income_drop_pct = DEFAULT_SHOCK_INCOME_DROP_PCT
    if shock_expense_increase_pct is None:
        shock_expense_increase_pct = DEFAULT_SHOCK_EXPENSE_INCREASE_PCT

    # LLMs sometimes pass percentage integers (e.g. 20) instead of ratios (0.2)
    if shock_income_drop_pct > 1:
        shock_income_drop_pct = shock_income_drop_pct / 100
    if shock_expense_increase_pct > 1:
        shock_expense_increase_pct = shock_expense_increase_pct / 100

    if cash_flow_series is not None:
        report = await agent.perform_deep_scan(
            cash_flow_series=cash_flow_series,
            current_cash=current_cash,
            cash_flow_months=cash_flow_months,
            shock_income_drop_pct=shock_income_drop_pct,
            shock_expense_increase_pct=shock_expense_increase_pct,
            fx_rates=fx_rates,
        )
        report_dict = _annotate_deep_scan_report_dict(
            _model_dump_json_safe(report),
            cash_flow_months=cash_flow_months,
        )
        summary = _extract_deep_scan_summary(report_dict)
        return {
            "report": report_dict,
            "summary": summary,
            "summary_text": _qualitative_summary_text(
                "deep_scan", status=summary.get("net_burn_runway_status")
            ),
            "health": _health_to_dict(DataHealthReport.healthy()),
        }

    # Lazy import to avoid circular dependency in module import graph.
    from vestry.orchestrator.models import QuantDirectives

    directives = QuantDirectives(
        analysis_mode="deep_scan",
        time_window_months=cash_flow_months,
        shock_profile=shock_profile_value,
        shock_income_drop_pct=shock_income_drop_pct,
        shock_expense_increase_pct=shock_expense_increase_pct,
    )
    result = await agent.execute_with_health(directives)
    report_dict = _annotate_deep_scan_report_dict(
        _model_dump_json_safe(result.report),
        cash_flow_months=cash_flow_months,
    )
    summary = _extract_deep_scan_summary(report_dict)
    return {
        "report": report_dict,
        "summary": summary,
        "summary_text": _qualitative_summary_text(
            "deep_scan", status=summary.get("net_burn_runway_status")
        ),
        "health": _health_to_dict(result.health),
    }


async def quant_get_balance_impl(
    agent: "QuantAgent",
    include_breakdown: bool = False,
) -> dict[str, Any]:
    net_worth = await agent.sql_repo.get_net_worth()
    raw_financial_structure = net_worth.get("financial_structure")
    financial_structure = (
        raw_financial_structure
        if isinstance(raw_financial_structure, dict)
        else {}
    )
    required_balance_fields = ("total_assets", "total_liabilities", "net_worth")
    missing_fields = [
        field for field in required_balance_fields if net_worth.get(field) is None
    ]
    if financial_structure.get("liquid_assets") is None:
        missing_fields.append("liquid_assets")
    if not isinstance(raw_financial_structure, dict):
        missing_fields.append("financial_structure")
    balance_summary: dict[str, Any] = {
        "total_assets": net_worth.get("total_assets"),
        "total_liabilities": net_worth.get("total_liabilities"),
        "net_worth": net_worth.get("net_worth"),
        "liquid_assets": financial_structure.get("liquid_assets"),
        "currency": _required_currency(
            net_worth.get("reporting_currency"), context="ledger reporting"
        ),
    }
    if include_breakdown:
        balance_summary["assets_breakdown"] = net_worth.get("assets_breakdown", [])
        balance_summary["financial_structure"] = financial_structure

    report = _build_light_report(
        agent=agent,
        net_worth=net_worth if not missing_fields else None,
        tx_count=-1,
        meta={"query_type": "balance"},
    )
    return {
        "report": _model_dump_json_safe(report),
        "health": _health_to_dict(
            DataHealthReport.partial(
                available=["ledger_sql"],
                failed=[],
                missing_types=missing_fields,
            )
            if missing_fields
            else DataHealthReport.healthy()
        ),
        "balance": balance_summary,
        "summary_text": _qualitative_summary_text("balance"),
    }


async def quant_get_expenses_impl(
    agent: "QuantAgent",
    period: str = "last_month",
    start_date: str | None = None,
    end_date: str | None = None,
    compare_to: str | None = None,
    categories: list[str] | None = None,
    exclude_categories: list[str] | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    group_by: str = "category",
    sort_by: str = "amount",
    include_transactions: bool = False,
    top_n: int = 10,
    category_match: str = "exact",
    category_view: str | None = None,
) -> dict[str, Any]:
    compare_categories = bool(
        compare_to and (group_by or "category").strip().lower() == "category"
    )
    result = await agent.sql_repo.get_expenses_by_period(
        period=period,
        start_date=start_date,
        end_date=end_date,
        compare_to=compare_to,
        categories=categories,
        exclude_categories=exclude_categories,
        min_amount=min_amount,
        max_amount=max_amount,
        group_by=group_by,
        sort_by=sort_by,
        include_transactions=include_transactions,
        top_n=0 if compare_categories else top_n,
        category_match=category_match,
        category_view=category_view,
    )

    if compare_categories and isinstance(result.get("comparison"), dict):
        comparison = result["comparison"]
        previous_start = str(comparison.get("previous_start_date") or "").strip()
        previous_end = str(comparison.get("previous_end_date") or "").strip()
        if previous_start and previous_end:
            previous = await agent.sql_repo.get_expenses_by_period(
                period="custom",
                start_date=previous_start,
                end_date=previous_end,
                compare_to=None,
                categories=categories,
                exclude_categories=exclude_categories,
                min_amount=min_amount,
                max_amount=max_amount,
                group_by=group_by,
                sort_by=sort_by,
                include_transactions=False,
                top_n=0,
                category_match=category_match,
                category_view=category_view,
            )
            category_comparison = _category_period_comparison(
                current=result.get("categories"),
                previous=previous.get("categories"),
                limit=top_n,
            )
            comparison["categories"] = category_comparison
            current_rows = (
                result.get("categories")
                if isinstance(result.get("categories"), list)
                else []
            )
            current_by_id = {
                str(
                    item.get("category_id")
                    or item.get("path")
                    or item.get("name")
                    or ""
                ).strip(): item
                for item in current_rows
                if isinstance(item, dict)
            }
            result["categories"] = [
                current_by_id.get(
                    str(
                        item.get("category_id")
                        or item.get("path")
                        or item.get("name")
                        or ""
                    ).strip(),
                    {
                        "category_id": item.get("category_id"),
                        "root_category_id": item.get("root_category_id"),
                        "name": item.get("name"),
                        "path": item.get("path"),
                        "category_view": item.get("category_view"),
                        "amount": item.get("current_amount", 0),
                        "percentage": item.get("current_percentage", 0),
                    },
                )
                for item in category_comparison
            ]

    currency = _required_currency(result.get("currency"), context="expense breakdown")
    expenses = [
        {
            "category_id": item.get("category_id"),
            "root_category_id": item.get("root_category_id"),
            "name": str(item["name"]),
            "path": str(item.get("path") or item["name"]),
            "amount": _required_financial_float(
                item, "amount", context="expense category"
            ),
            "currency": currency,
            "category_view": str(item.get("category_view") or "full_path"),
        }
        for item in result.get("categories", [])
    ]

    meta: dict[str, Any] = {
        "query_type": "expense_breakdown",
        "period": result.get("period", period),
        "total_expense": _required_financial_float(
            result, "total_expense", context="expense breakdown"
        ),
        "group_by": group_by,
    }
    if result.get("comparison"):
        meta["comparison"] = result["comparison"]
    if result.get("trend"):
        meta["has_trend"] = True

    report = _build_light_report(
        agent=agent,
        expenses=expenses,
        tx_count=-1,
        meta=meta,
    )
    return {
        "report": _model_dump_json_safe(report),
        "health": _health_to_dict(DataHealthReport.healthy()),
        "expense_breakdown": result,
        "summary_text": _qualitative_summary_text("expenses"),
    }


def _category_period_comparison(
    *,
    current: Any,
    previous: Any,
    limit: int,
) -> list[dict[str, Any]]:
    """Join two producer category snapshots and calculate exact deltas."""

    def _rows_by_identity(raw: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(raw, list):
            return {}
        rows: dict[str, dict[str, Any]] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            identity = str(
                item.get("category_id")
                or item.get("path")
                or item.get("name")
                or ""
            ).strip()
            if identity:
                rows[identity] = item
        return rows

    current_by_id = _rows_by_identity(current)
    previous_by_id = _rows_by_identity(previous)
    comparisons: list[dict[str, Any]] = []
    for identity in current_by_id.keys() | previous_by_id.keys():
        current_row = current_by_id.get(identity, {})
        previous_row = previous_by_id.get(identity, {})
        descriptor = current_row or previous_row
        current_amount = Decimal(str(current_row.get("amount") or 0))
        previous_amount = Decimal(str(previous_row.get("amount") or 0))
        current_percentage = Decimal(str(current_row.get("percentage") or 0))
        previous_percentage = Decimal(str(previous_row.get("percentage") or 0))
        change_amount = current_amount - previous_amount
        change_percentage = (
            ((change_amount / previous_amount) * Decimal("100")).quantize(
                Decimal("0.01")
            )
            if previous_amount > 0
            else None
        )
        comparisons.append(
            {
                "category_id": descriptor.get("category_id"),
                "root_category_id": descriptor.get("root_category_id"),
                "name": str(descriptor.get("name") or identity),
                "path": str(
                    descriptor.get("path") or descriptor.get("name") or identity
                ),
                "category_view": str(
                    descriptor.get("category_view") or "full_path"
                ),
                "current_amount": float(current_amount),
                "previous_amount": float(previous_amount),
                "change_amount": float(change_amount),
                "change_pct": (
                    float(change_percentage)
                    if change_percentage is not None
                    else None
                ),
                "current_percentage": float(current_percentage),
                "previous_percentage": float(previous_percentage),
                "share_change_points": float(
                    current_percentage - previous_percentage
                ),
            }
        )
    comparisons.sort(
        key=lambda item: (
            abs(Decimal(str(item["change_amount"]))),
            str(item["path"]),
        ),
        reverse=True,
    )
    return comparisons if limit <= 0 else comparisons[:limit]


async def quant_get_income_impl(
    agent: "QuantAgent",
    period: str = "last_month",
    start_date: str | None = None,
    end_date: str | None = None,
    compare_to: str | None = None,
    categories: list[str] | None = None,
    exclude_categories: list[str] | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    group_by: str = "category",
    sort_by: str = "amount",
    include_transactions: bool = False,
    top_n: int = 10,
    category_match: str = "exact",
    category_view: str | None = None,
) -> dict[str, Any]:
    result = await agent.sql_repo.get_income_by_period(
        period=period,
        start_date=start_date,
        end_date=end_date,
        compare_to=compare_to,
        categories=categories,
        exclude_categories=exclude_categories,
        min_amount=min_amount,
        max_amount=max_amount,
        group_by=group_by,
        sort_by=sort_by,
        include_transactions=include_transactions,
        top_n=top_n,
        category_match=category_match,
        category_view=category_view,
    )
    currency = _required_currency(result.get("currency"), context="income breakdown")
    incomes = [
        {
            "category_id": item.get("category_id"),
            "root_category_id": item.get("root_category_id"),
            "name": str(item["name"]),
            "path": str(item.get("path") or item["name"]),
            "amount": _required_financial_float(
                item, "amount", context="income source"
            ),
            "currency": currency,
            "category_view": str(item.get("category_view") or "full_path"),
        }
        for item in result.get("sources", [])
    ]
    report = _build_light_report(
        agent=agent,
        incomes=incomes,
        tx_count=-1,
        meta={
            "query_type": "income_breakdown",
            "period": result.get("period", period),
            "total_income": _required_financial_float(
                result, "total_income", context="income breakdown"
            ),
        },
    )
    return {
        "report": _model_dump_json_safe(report),
        "health": _health_to_dict(DataHealthReport.healthy()),
        "income_breakdown": result,
        "summary_text": _qualitative_summary_text("income"),
    }


async def quant_get_cashflow_impl(
    agent: "QuantAgent",
    months: int = 6,
) -> dict[str, Any]:
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS,
        months=months,
        as_of=ledger_business_date(),
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    reporting_currency = _required_currency(
        await agent.sql_repo.get_reporting_currency(),
        context="ledger reporting",
    )
    report = _build_light_report(
        agent=agent,
        cash_flow=cash_flow,
        tx_count=-1,
        meta={
            "query_type": "cashflow",
            "months": months,
            "cash_flow_window": window.metadata(),
        },
    )
    income_total = sum(
        Decimal(str(item.get("income") or 0))
        for item in cash_flow
        if isinstance(item, dict)
    )
    expense_total = sum(
        Decimal(str(item.get("expense") or 0))
        for item in cash_flow
        if isinstance(item, dict)
    )
    return {
        "report": _model_dump_json_safe(report),
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if cash_flow
            else DataHealthReport.empty()
        ),
        "cash_flow": cash_flow,
        "cash_flow_summary": {
            "income_total": float(income_total),
            "expense_total": float(expense_total),
            "net_total": float(income_total - expense_total),
            "month_count": len(cash_flow),
        },
        "cash_flow_window": window.metadata(),
        "reporting_currency": reporting_currency,
        "summary_text": _qualitative_summary_text("cashflow"),
    }


async def quant_get_budget_diagnostics_impl(
    agent: "QuantAgent",
    months: int = 3,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    month_count = max(1, int(months or 3))
    analysis_date = (
        date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    ) or ledger_business_date()
    diagnostics = await agent.sql_repo.get_budget_category_diagnostics(
        months=month_count,
        as_of=analysis_date,
    )
    diagnostic_months = [
        str(month).strip()
        for month in diagnostics.get("months", [])
        if str(month).strip()
    ]
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=month_count,
        as_of=analysis_date,
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    if diagnostic_months and set(diagnostic_months) != set(window.periods):
        raise RuntimeError("budget diagnostics and cash-flow windows are misaligned")
    if not cash_flow:
        reporting_currency = _required_currency(
            diagnostics.get("currency"), context="budget diagnostics"
        )
        enriched = {
            **diagnostics,
            "cash_flow": [],
            "cash_flow_window": window.metadata(),
            "cash_flow_summary": None,
        }
        report = _build_light_report(
            agent=agent,
            cash_flow=[],
            tx_count=-1,
            meta={
                "query_type": "budget_diagnostics",
                "months": month_count,
                "period": enriched.get("period"),
                "cash_flow_window": window.metadata(),
            },
        )
        return {
            "report": _model_dump_json_safe(report),
            "health": _health_to_dict(DataHealthReport.empty()),
            "budget_diagnostics": enriched,
            "reporting_currency": reporting_currency,
            "summary_text": _qualitative_summary_text("budget"),
        }
    count = len(cash_flow)
    avg_income = sum(
        _required_financial_float(row, "income", context="cash-flow row")
        for row in cash_flow
    ) / count
    avg_expense = sum(
        _required_financial_float(row, "expense", context="cash-flow row")
        for row in cash_flow
    ) / count
    avg_net = sum(
        _required_financial_float(row, "net", context="cash-flow row")
        for row in cash_flow
    ) / count
    savings_rate = SavingsRate.from_flows(net=avg_net, income=avg_income)
    net_worth = await agent.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)
    financial_structure = net_worth.get("financial_structure") or {}
    categories = diagnostics.get("categories") or []
    fixed_candidate_expense = sum(
        _required_financial_float(row, "average", context="budget category")
        for row in categories
        if row.get("category_type") == "fixed_candidate"
    )
    enriched = {
        **diagnostics,
        "cash_flow": cash_flow,
        "cash_flow_window": window.metadata(),
        "cash_flow_summary": {
            "average_income": round(avg_income, 2),
            "average_expense": round(avg_expense, 2),
            "average_net": round(avg_net, 2),
            **savings_rate.rounded(),
            "fixed_candidate_share": (
                round(fixed_candidate_expense / avg_income, 4)
                if avg_income > 0
                else None
            ),
            "liquidity_coverage": financial_structure.get("liquidity_coverage"),
        },
    }
    report = _build_light_report(
        agent=agent,
        cash_flow=cash_flow,
        tx_count=-1,
        meta={
            "query_type": "budget_diagnostics",
            "months": month_count,
            "period": enriched.get("period"),
            "cash_flow_window": window.metadata(),
        },
    )
    reporting_currency = _required_currency(
        enriched.get("currency"), context="budget diagnostics"
    )
    return {
        "report": _model_dump_json_safe(report),
        "health": _health_to_dict(DataHealthReport.healthy()),
        "budget_diagnostics": enriched,
        "reporting_currency": reporting_currency,
        "summary_text": _qualitative_summary_text("budget"),
    }


async def quant_simulate_spending_impl(
    agent: "QuantAgent",
    expense_amount: float,
    expense_currency: str | None = None,
    fx_rate: float = 1.0,
    safety_margin_pct: float = 0.05,
    source: str = "sql",
) -> dict[str, Any]:
    if not expense_currency:
        base = await _resolve_base_financials(agent)
        expense_currency = str(base["reporting_currency"])
    report = await agent.simulate_spending_plan(
        expense_amount=expense_amount,
        expense_currency=expense_currency,
        fx_rate=fx_rate,
        safety_margin_pct=safety_margin_pct,
        source=source,
    )
    report_payload = _model_dump_json_safe(report)
    metrics = (
        report_payload.get("metrics") if isinstance(report_payload, dict) else None
    )
    simulation = (
        report_payload.get("simulation") if isinstance(report_payload, dict) else None
    )
    reporting_currency = _required_currency(
        simulation.get("reporting_currency")
        if isinstance(simulation, dict)
        else None,
        context="spending simulation",
    )
    failed = (isinstance(metrics, dict) and bool(metrics.get("error"))) or (
        isinstance(simulation, dict)
        and str(simulation.get("status") or "").strip().casefold() == "error"
    )
    return {
        "report": report_payload,
        "health": _health_to_dict(
            DataHealthReport.unavailable(
                failed_sources=["ledger_sql"],
                error="spending simulation inputs unavailable",
            )
            if failed
            else DataHealthReport.healthy()
        ),
        "reporting_currency": reporting_currency,
        "summary_text": _qualitative_summary_text("simulation"),
    }


async def quant_analyze_drawdown_impl(
    agent: "QuantAgent",
    scenario: str = "2020_covid",
    use_sql: bool = True,
) -> Any:
    result = await agent.analyze_historical_drawdown(scenario=scenario, use_sql=use_sql)
    return await _financial_output(agent, result)


async def quant_get_accounts_impl(agent: "QuantAgent") -> dict[str, Any]:
    categories = await agent.get_account_schema_summary()
    return {"categories": categories, "count": len(categories)}


async def quant_account_snapshot_impl(
    agent: "QuantAgent",
    account_id: str | None = None,
) -> dict[str, Any]:
    if not account_id or not str(account_id).strip():
        return {
            "error": True,
            "summary": "No account_id was provided for account snapshot.",
        }

    normalized_account_id = str(account_id).strip()
    ledger_id, owner_user_id = await _agent_ledger_scope(agent)
    preview = await LedgerAccountRepository(
        ledger_id=ledger_id,
        owner_user_id=owner_user_id,
    ).get_account_preview(normalized_account_id)
    if preview is None:
        return {
            "error": True,
            "account_id": normalized_account_id,
            "summary": f"Account {normalized_account_id} was not found.",
        }

    account = preview["account"]
    currency = _required_currency(
        account.get("currency_code"), context="account"
    )
    balance = _required_financial_float(
        account, "current_balance", context="account"
    )
    name = str(account.get("name") or normalized_account_id)
    recent_transactions = preview.get("recent_transactions", [])
    return _normalize_output(
        {
            "account": account,
            "recent_transactions": recent_transactions,
            "summary": f"Account snapshot for {name}: {currency} {balance:,.2f}",
        }
    )


_GOAL_OPERATOR_SYMBOL = {"gte": ">=", "lte": "<=", "eq": "="}


async def _agent_ledger_scope(agent: "QuantAgent") -> tuple[str, str | None]:
    sql_repo = getattr(agent, "sql_repo", None)
    ledger_resolver = getattr(sql_repo, "resolved_ledger_id", None)
    if not callable(ledger_resolver):
        raise RuntimeError("Quant ledger-backed reads require a scoped repository")
    ledger_id = str(await ledger_resolver()).strip()
    if not ledger_id:
        raise RuntimeError("Quant ledger-backed reads require a ledger identity")
    owner_user_id = (
        getattr(sql_repo, "_owner_user_id", None)
        or get_runtime_user_id()
        or get_ledger_owner_user_id()
    )
    return ledger_id, owner_user_id


async def _resolve_goal_repository(agent: "QuantAgent") -> LedgerGoalRepository:
    # Bind the goal read to the exact ledger resolved by this Quant agent.
    ledger_id, owner_user_id = await _agent_ledger_scope(agent)
    return LedgerGoalRepository(
        ledger_id=ledger_id,
        owner_user_id=owner_user_id,
    )


def _format_goal_metric(metric: dict[str, Any] | None) -> str | None:
    if not isinstance(metric, dict) or not metric:
        return None
    metric_id = str(metric.get("metric_id") or "metric")
    operator = _GOAL_OPERATOR_SYMBOL.get(str(metric.get("operator") or "gte"), ">=")
    target_value = metric.get("target_value")
    unit = str(metric.get("unit") or "").strip()
    text = f"{metric_id} {operator} {target_value}"
    return f"{text} {unit}".strip()


def _goal_payload(row: dict[str, Any]) -> dict[str, Any]:
    latest = row.get("latest_snapshot")
    current_status = None
    if isinstance(latest, dict):
        current_status = str(latest.get("status") or "").strip() or None
    kind = str(row.get("kind") or "quantified")
    payload = {
        "id": str(row.get("id") or ""),
        "title": str(row.get("title") or "Untitled goal"),
        "kind": kind,
        "status": str(row.get("status") or "unknown"),
        "priority": str(row.get("priority") or "standard"),
        "scope_type": str(row.get("scope_type") or "ledger"),
        "primary_metric": _format_goal_metric(row.get("primary_metric")),
        "primary_metric_detail": (
            dict(row["primary_metric"])
            if isinstance(row.get("primary_metric"), dict)
            else None
        ),
        "target_date": row.get("target_date"),
        "current_status": current_status or "not_evaluated",
    }
    savings = row.get("savings")
    if kind == "savings" and isinstance(savings, dict):
        account = savings.get("funding_account")
        funding_account = None
        if isinstance(account, dict):
            funding_account = {
                "id": str(account.get("id") or ""),
                "name": str(account.get("name") or "Goal account"),
                "currency_code": str(account.get("currency_code") or "").upper(),
                "is_virtual": bool(account.get("is_virtual", False)),
                "current_balance": account.get("current_balance"),
            }
        funded = bool(savings.get("funded", False))
        payload["savings"] = {
            "funding_mode": savings.get("funding_mode"),
            "funding_account": funding_account,
            "target_amount": savings.get("target_amount"),
            "current_amount": savings.get("current_amount"),
            "percentage": savings.get("percentage"),
            "funded": funded,
            "source_breakdown": [
                {
                    "source_id": str(source.get("source_id") or ""),
                    "account_id": source.get("account_id"),
                    "account_name": str(source.get("account_name") or ""),
                    "contributed_amount": source.get("contributed_amount"),
                    "outstanding_amount": source.get("outstanding_amount"),
                }
                for source in (savings.get("source_breakdown") or [])[:50]
                if isinstance(source, dict)
            ],
        }
        payload["current_status"] = "funded" if funded else "in_progress"
    return payload


async def quant_get_goals_impl(
    agent: "QuantAgent",
    include_inactive: bool = False,
) -> dict[str, Any]:
    """List the user's quantified and account-backed savings Goals.

    Deterministic read path so the agent never has to infer goals from
    balances, budgets, or transaction matches. Defaults to active goals only.
    """
    repository = await _resolve_goal_repository(agent)
    rows = await repository.list(active_only=not include_inactive)
    goals = [_goal_payload(row) for row in rows]
    scope_label = "goal" if len(goals) == 1 else "goals"
    if not goals:
        summary = (
            "No goals are recorded for this account."
            if include_inactive
            else "No active goals are recorded for this account."
        )
    else:
        qualifier = "" if include_inactive else "active "
        titles = ", ".join(goal["title"] for goal in goals[:5])
        summary = f"{len(goals)} {qualifier}{scope_label}: {titles}"
    return _normalize_output(
        {
            "goals": goals,
            "count": len(goals),
            "include_inactive": include_inactive,
            "summary": summary,
            "summary_text": (
                "Financial goals and their current progress were retrieved."
            ),
            "availability": "available",
        }
    )


async def cashflow_project_runway_impl(
    agent: "QuantAgent",
    liquid_assets: float | None = None,
    monthly_income: float | None = None,
    monthly_expense: float | None = None,
    monthly_burn: float | None = None,
    scenarios: list[dict[str, Any]] | None = None,
) -> Any:
    if liquid_assets is None or monthly_income is None or monthly_expense is None:
        base = await _resolve_base_financials(agent)
        liquid_assets = _resolve(liquid_assets, base["liquid_assets"], "liquid_assets")
        monthly_income = _resolve(
            monthly_income, base["monthly_income"], "monthly_income"
        )
        monthly_expense = _resolve(
            monthly_expense, base["monthly_expense"], "monthly_expense"
        )
    result = agent.cashflow_engine.project_runway(
        liquid_assets=liquid_assets,
        monthly_income=monthly_income,
        monthly_expense=monthly_expense,
        monthly_burn=monthly_burn,
        scenarios=scenarios,
    )
    return await _financial_output(agent, result)


async def cashflow_simulate_life_event_impl(
    agent: "QuantAgent",
    event_type: str,
    liquid_assets: float | None = None,
    monthly_income: float | None = None,
    monthly_expense: float | None = None,
    event_params: dict[str, Any] | None = None,
) -> Any:
    if liquid_assets is None or monthly_income is None or monthly_expense is None:
        base = await _resolve_base_financials(agent)
        liquid_assets = _resolve(liquid_assets, base["liquid_assets"], "liquid_assets")
        monthly_income = _resolve(
            monthly_income, base["monthly_income"], "monthly_income"
        )
        monthly_expense = _resolve(
            monthly_expense, base["monthly_expense"], "monthly_expense"
        )
    result = agent.cashflow_engine.simulate_life_event(
        event_type=event_type,
        liquid_assets=liquid_assets,
        monthly_income=monthly_income,
        monthly_expense=monthly_expense,
        event_params=event_params,
    )
    return await _financial_output(agent, result)


async def cashflow_bankruptcy_prob_impl(
    agent: "QuantAgent",
    liquid_assets: float | None = None,
    monthly_income: float | None = None,
    monthly_expense: float | None = None,
    num_simulations: int = 10000,
    months: int = 120,
) -> Any:
    num_simulations, months = validate_monte_carlo_controls(
        num_simulations=num_simulations,
        months=months,
    )
    if liquid_assets is None or monthly_income is None or monthly_expense is None:
        base = await _resolve_base_financials(agent)
        liquid_assets = _resolve(liquid_assets, base["liquid_assets"], "liquid_assets")
        monthly_income = _resolve(
            monthly_income, base["monthly_income"], "monthly_income"
        )
        monthly_expense = _resolve(
            monthly_expense, base["monthly_expense"], "monthly_expense"
        )
    result = agent.cashflow_engine.calculate_bankruptcy_probability(
        liquid_assets=liquid_assets,
        monthly_income=monthly_income,
        monthly_expense=monthly_expense,
        num_simulations=num_simulations,
        months=months,
    )
    return await _financial_output(agent, result)


async def risk_portfolio_analysis_impl(
    agent: "QuantAgent",
    holdings: dict[str, float],
    historical_returns: dict[str, Any] | None = None,
    period: str = "5y",
) -> Any:
    if historical_returns is None:
        tickers = list(holdings.keys())
        raw = await agent.market_data_engine.get_historical_returns(
            tickers=tickers, period=period
        )
        historical_returns = _normalize_output(raw)
    historical_returns_df = _to_dataframe(historical_returns)
    result = agent.risk_model_engine.calculate_portfolio_risk(
        holdings=holdings,
        historical_returns=historical_returns_df,
    )
    return _normalize_output(result)


async def risk_optimize_allocation_impl(
    agent: "QuantAgent",
    holdings: dict[str, float],
    historical_returns: dict[str, Any] | None = None,
    objective: str = "risk_parity",
    period: str = "5y",
) -> Any:
    if historical_returns is None:
        tickers = list(holdings.keys())
        raw = await agent.market_data_engine.get_historical_returns(
            tickers=tickers, period=period
        )
        historical_returns = _normalize_output(raw)
    historical_returns_df = _to_dataframe(historical_returns)
    result = agent.risk_model_engine.optimize_allocation(
        holdings=holdings,
        historical_returns=historical_returns_df,
        objective=objective,
    )
    return _normalize_output(result)


async def risk_stress_test_impl(
    agent: "QuantAgent",
    holdings: dict[str, float],
    scenario: str,
) -> Any:
    result = await agent.risk_model_engine.run_stress_test(
        holdings=holdings,
        scenario=scenario,
    )
    return await _financial_output(agent, result)


async def risk_analyze_drawdown_impl(
    agent: "QuantAgent",
    portfolio_holdings: dict[str, float],
    current_net_worth: float | None = None,
    current_liquid_assets: float | None = None,
    scenario: str = "2020_covid",
) -> Any:
    if current_net_worth is None or current_liquid_assets is None:
        base = await _resolve_base_financials(agent)
        current_net_worth = _resolve(current_net_worth, base["net_worth"], "net_worth")
        current_liquid_assets = _resolve(
            current_liquid_assets, base["liquid_assets"], "liquid_assets"
        )
    result = await agent.risk_model_engine.analyze_historical_drawdown(
        portfolio_holdings=portfolio_holdings,
        current_net_worth=current_net_worth,
        current_liquid_assets=current_liquid_assets,
        scenario=scenario,
    )
    return await _financial_output(agent, result)


async def valuation_debt_score_impl(
    agent: "QuantAgent",
    mortgage_principal: float,
    mortgage_rate: float,
    mortgage_term_years: int,
    other_debt_monthly: float = 0.0,
    monthly_income: float | None = None,
) -> Any:
    if monthly_income is None:
        base = await _resolve_base_financials(agent)
        monthly_income = base["monthly_income"]
    result = agent.valuation_engine.calculate_comprehensive_debt_score(
        mortgage_principal=mortgage_principal,
        mortgage_rate=mortgage_rate,
        mortgage_term_years=mortgage_term_years,
        other_debt_monthly=other_debt_monthly,
        monthly_income=monthly_income,
    )
    return await _financial_output(agent, result)


async def valuation_prepay_vs_invest_impl(
    agent: "QuantAgent",
    prepay_amount: float,
    mortgage_rate: float,
    expected_return: float,
    years: int,
) -> Any:
    result = agent.valuation_engine.compare_prepay_vs_invest(
        prepay_amount=prepay_amount,
        mortgage_rate=mortgage_rate,
        expected_return=expected_return,
        years=years,
    )
    return await _financial_output(agent, result)


async def market_fx_rates_impl(
    agent: "QuantAgent",
    base_currency: str | None = None,
) -> dict[str, Any]:
    if not base_currency:
        base = await _resolve_base_financials(agent)
        base_currency = str(base["reporting_currency"])
    raw_rates = await agent.market_data_engine.get_fx_rates(base_currency=base_currency)
    structured_rates: dict[str, float] = {}
    for currency, rate in (raw_rates or {}).items():
        structured_rates[f"{base_currency}_{currency}"] = round(rate, 6)
        if rate > 0:
            structured_rates[f"{currency}_{base_currency}"] = round(1 / rate, 6)
    return {"base_currency": base_currency, "rates": structured_rates}


async def market_macro_indicators_impl(agent: "QuantAgent") -> Any:
    result = await agent.market_data_engine.get_macro_indicators()
    return _normalize_output(result)


async def market_quote_history_impl(
    agent: "QuantAgent",
    tickers: list[str],
    period: str = "3mo",
) -> Any:
    tickers = _normalize_market_tickers(tickers)
    period = _normalize_market_period(period)
    result = await agent.market_data_engine.get_quote_history(
        tickers=tickers,
        period=period,
    )
    normalized = _normalize_output(result)
    if not normalized.get("market_data"):
        raise RuntimeError("No market quote or history data was returned")
    return normalized


async def market_historical_returns_impl(
    agent: "QuantAgent",
    tickers: list[str],
    period: str = "5y",
) -> Any:
    tickers = _normalize_market_tickers(tickers)
    period = _normalize_market_period(period)
    result = await agent.market_data_engine.get_historical_returns(
        tickers=tickers,
        period=period,
    )
    return _normalize_output(result)


async def scoring_anomaly_detection_impl(
    agent: "QuantAgent",
    values: list[float] | None = None,
    z_threshold: float = 2.5,
    labels: list[str] | None = None,
    months: int = 12,
) -> Any:
    if values is None:
        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=months,
            as_of=ledger_business_date(),
        )
        cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
        values = [
            _required_financial_float(cf, "expense", context="cash-flow row")
            for cf in cash_flow
        ]
        if labels is None:
            labels = [
                str(cf.get("month", f"M{i + 1}")) for i, cf in enumerate(cash_flow)
            ]
    result = agent.scoring_engine.detect_anomalies(
        values=values,
        z_threshold=z_threshold,
        labels=labels,
    )
    return (
        {"anomalies": _normalize_output(result)}
        if isinstance(result, list)
        else _normalize_output(result)
    )


async def scoring_burn_stats_impl(
    agent: "QuantAgent",
    burn_series: list[float] | None = None,
    months: int = 12,
) -> Any:
    if burn_series is None:
        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=months,
            as_of=ledger_business_date(),
        )
        cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
        burn_series = [
            max(
                -_required_financial_float(cf, "net", context="cash-flow row"),
                0.0,
            )
            for cf in cash_flow
        ]
    result = agent.scoring_engine.calculate_burn_stats(burn_series)
    return await _financial_output(agent, result)


async def quant_eval_formula_impl(
    agent: "QuantAgent",
    formulas: list[dict[str, Any]],
    extra_context: dict[str, Any] | None = None,
    _quantity_context: dict[str, dict[str, Any]] | None = None,
    _scope_context: dict[str, dict[str, Any]] | None = None,
    _input_errors: dict[str, str] | None = None,
) -> dict[str, Any]:
    del agent
    if extra_context is None:
        extra_context = {}

    def exact_decimal(value: Any, *, name: str) -> Decimal:
        if isinstance(value, bool):
            raise ValueError(f"Formula input {name!r} must be numeric")
        try:
            result = value if isinstance(value, Decimal) else Decimal(str(value))
        except Exception as exc:
            raise ValueError(f"Formula input {name!r} is not an exact decimal") from exc
        if not result.is_finite():
            raise ValueError(f"Formula input {name!r} must be finite")
        return result

    context: dict[str, Decimal] = {}
    input_metadata: dict[str, dict[str, Any]] = {}
    input_errors = {
        str(name): str(error)
        for name, error in (_input_errors or {}).items()
        if str(name).strip() and str(error).strip()
    }
    canonical_quantity_context = {
        name: CanonicalQuantity.model_validate(raw_quantity)
        for name, raw_quantity in (_quantity_context or {}).items()
    }

    for key, value in extra_context.items():
        if key in input_errors:
            continue
        if not isinstance(value, dict):
            input_errors[key] = (
                "extra_context values require attributed or typed constant objects"
            )
            continue
        alias = value.get("evidence_alias")
        if isinstance(alias, str) and alias.strip():
            allowed = {"value", "evidence_alias"}
            if set(value) - allowed:
                input_errors[key] = (
                    f"Formula input {key!r} mixes alias and constant fields"
                )
                continue
            canonical_quantity = canonical_quantity_context.get(key)
            if canonical_quantity is None:
                input_errors[key] = (
                    f"Formula input {key!r} evidence alias lacks runtime quantity proof"
                )
                continue
            try:
                supplied = exact_decimal(value.get("value"), name=key)
            except ValueError as exc:
                input_errors[key] = str(exc)
                continue
            if supplied != canonical_quantity.decimal_value:
                input_errors[key] = (
                    f"Formula input {key!r} value differs from its evidence alias"
                )
                continue
            context[key] = supplied
            input_metadata[key] = {
                "evidence_alias": alias.strip(),
                "unit": canonical_quantity.canonical_unit,
                "currency": canonical_quantity.currency,
                "quantity_identity": canonical_quantity.model_dump(mode="python"),
            }
            continue
        try:
            normalized, canonical_quantity = normalize_typed_formula_constant(
                key, value
            )
        except ValueError as exc:
            input_errors[key] = str(exc)
            continue
        context[key] = canonical_quantity.decimal_value
        input_metadata[key] = {
            **normalized,
            "quantity_identity": canonical_quantity.model_dump(mode="python"),
        }

    results: list[dict[str, Any]] = []
    for item in formulas:
        if not isinstance(item, dict):
            continue
        formula_str = item.get("formula")
        expected = item.get("expected")
        label = item.get("label", "")

        if not formula_str or not isinstance(formula_str, str):
            results.append(
                {
                    "formula": formula_str,
                    "ok": False,
                    "error": "Missing or invalid formula",
                }
            )
            continue

        try:
            input_names = formula_variable_names(formula_str)
            if not input_names:
                raise FormulaError("Formula requires at least one named input")
            invalid_inputs = [name for name in input_names if name in input_errors]
            if invalid_inputs:
                results.append(
                    {
                        "formula": formula_str,
                        "label": label,
                        "ok": False,
                        "error_code": "formula_input_proof_failed",
                        "error": "; ".join(
                            input_errors[name] for name in invalid_inputs
                        ),
                        "invalid_inputs": invalid_inputs,
                    }
                )
                continue
            missing_inputs = [name for name in input_names if name not in context]
            if missing_inputs:
                results.append(
                    {
                        "formula": formula_str,
                        "label": label,
                        "ok": False,
                        "error_code": "formula_input_missing",
                        "error": (
                            "Formula inputs are missing from extra_context: "
                            + ", ".join(missing_inputs)
                        ),
                        "invalid_inputs": missing_inputs,
                    }
                )
                continue
            unsupported_literals = tuple(
                literal
                for literal in formula_numeric_literals(formula_str)
                if literal not in {Decimal("0"), Decimal("1")}
            )
            if unsupported_literals:
                raise FormulaError(
                    "Numeric literals other than 0 and 1 require named typed inputs"
                )
            if not any(
                input_metadata.get(name, {}).get("evidence_alias")
                for name in input_names
            ):
                raise FormulaError(
                    "Formula requires at least one evidence-backed input"
                )
            computed = safe_eval(formula_str, context)
            attribution_expression = positional_formula(formula_str, input_names)
        except FormulaError as exc:
            error_code = (
                "formula_unattributed_numeric_literal"
                if "Numeric literals other than 0 and 1" in str(exc)
                else "formula_invalid_expression"
            )
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": error_code,
                    "error": str(exc),
                }
            )
            continue

        input_signatures = []
        for name in input_names:
            metadata = input_metadata[name]
            raw_quantity = metadata.get("quantity_identity")
            if isinstance(raw_quantity, dict):
                input_signatures.append(
                    quantity_signature(CanonicalQuantity.model_validate(raw_quantity))
                )
                continue
            input_signatures.append(None)

        output_unit = str(item.get("unit") or "scalar").strip().lower()
        output_currency = str(item.get("currency") or "").strip().upper()
        output_per_unit = str(item.get("per_unit") or "").strip().lower() or None
        if output_per_unit is not None and (
            output_unit != "currency"
            or output_per_unit not in {"day", "month", "year"}
        ):
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": "formula_output_per_unit_invalid",
                    "error": (
                        "per_unit is supported only for currency outputs and must "
                        "be day, month, or year"
                    ),
                }
            )
            continue
        if output_unit == "currency" and len(output_currency) != 3:
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": "formula_output_currency_missing",
                    "error": (
                        "currency formula output requires an explicit ISO currency"
                    ),
                }
            )
            continue
        if all(signature is not None for signature in input_signatures):
            try:
                inferred_signature = infer_formula_quantity_signature(
                    attribution_expression,
                    tuple(input_signatures),
                )
                output_signature = declared_quantity_signature(
                    unit=output_unit,
                    currency=output_currency if output_unit == "currency" else None,
                    per_unit=output_per_unit,
                )
                if not quantity_signatures_compatible(
                    inferred_signature,
                    output_signature,
                ):
                    raise ValueError(
                        "declared output identity does not match the expression result"
                    )
            except ValueError as exc:
                results.append(
                    {
                        "formula": formula_str,
                        "label": label,
                        "ok": False,
                        "error_code": "formula_quantity_identity_mismatch",
                        "error": str(exc),
                    }
                )
                continue

        relation = str(item.get("scope_relation") or "same_scope").strip().lower()
        evidence_input_names = [
            name
            for name in input_names
            if input_metadata[name].get("evidence_alias")
        ]
        scoped_input_names = [
            name
            for name in evidence_input_names
            if (_scope_context or {}).get(name, {}).get("scope_status") == "scoped"
        ]
        unscoped_input_names = [
            name
            for name in evidence_input_names
            if name not in scoped_input_names
        ]
        if scoped_input_names and unscoped_input_names:
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": "formula_partial_scope",
                    "error": (
                        "formula cannot mix scoped and unscoped evidence inputs"
                    ),
                }
            )
            continue
        try:
            derived_scope = formula_scope_payload(
                [
                    {
                        key: value
                        for key, value in (_scope_context or {})[name].items()
                        if key != "scope_status"
                    }
                    for name in scoped_input_names
                ],
                relation=relation,
            )
        except ValueError as exc:
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": "formula_scope_mismatch",
                    "error": str(exc),
                }
            )
            continue
        entry: dict[str, Any] = {
            "formula": formula_str,
            "attribution_expression": attribution_expression,
            "label": label,
            "ok": True,
            "computed": format(computed, "f"),
            "unit": output_unit,
            "currency": output_currency or None,
            "per_unit": output_per_unit,
            "scope_relation": relation,
            "derived_scope": derived_scope,
            "inputs": [
                {
                    "name": name,
                    "value": format(context[name], "f"),
                    **input_metadata[name],
                }
                for name in input_names
            ],
        }
        if expected is not None:
            try:
                exp = exact_decimal(expected, name="expected")
                rel_err = abs(computed - exp) / abs(exp) if exp != 0 else abs(computed)
                entry["expected"] = format(exp, "f")
                entry["rel_error"] = format(rel_err, "f")
                entry["match"] = rel_err <= Decimal("0.02")
            except (TypeError, ValueError):
                pass
        results.append(entry)

    return {
        "results": results,
        "context_snapshot": {
            key: format(value, "f") for key, value in list(context.items())[:20]
        },
        "reporting_currency": next(
            (
                quantity.currency
                for quantity in canonical_quantity_context.values()
                if quantity.currency is not None
            ),
            None,
        ),
    }


def create_quant_tools(agent: "QuantAgent") -> list[BaseTool]:
    """Create all Quant tools with the provided agent instance bound by closure."""

    @tool
    async def quant_deep_scan(
        cash_flow_series: list[float] | None = None,
        current_cash: float = 0.0,
        cash_flow_months: int = 3,
        shock_profile: str | None = None,
        shock_income_drop_pct: float | None = None,
        shock_expense_increase_pct: float | None = None,
        fx_rates: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Run a full financial health scan and return QuantReport plus health metadata."""
        return await quant_deep_scan_impl(
            agent=agent,
            cash_flow_series=cash_flow_series,
            current_cash=current_cash,
            cash_flow_months=cash_flow_months,
            shock_profile=shock_profile,
            shock_income_drop_pct=shock_income_drop_pct,
            shock_expense_increase_pct=shock_expense_increase_pct,
            fx_rates=fx_rates,
        )

    @tool
    async def quant_get_balance(include_breakdown: bool = False) -> dict[str, Any]:
        """Get current balance and net worth quickly from SQL snapshot."""
        return await quant_get_balance_impl(
            agent=agent,
            include_breakdown=include_breakdown,
        )

    @tool
    async def quant_get_expenses(
        period: str = "last_month",
        start_date: str | None = None,
        end_date: str | None = None,
        compare_to: str | None = None,
        categories: list[str] | None = None,
        exclude_categories: list[str] | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        group_by: str = "category",
        sort_by: str = "amount",
        include_transactions: bool = False,
        top_n: int = 10,
        category_match: str = "exact",
    ) -> dict[str, Any]:
        """Get expense breakdown with period filters and root category matching."""
        return await quant_get_expenses_impl(
            agent=agent,
            period=period,
            start_date=start_date,
            end_date=end_date,
            compare_to=compare_to,
            categories=categories,
            exclude_categories=exclude_categories,
            min_amount=min_amount,
            max_amount=max_amount,
            group_by=group_by,
            sort_by=sort_by,
            include_transactions=include_transactions,
            top_n=top_n,
            category_match=category_match,
        )

    @tool
    async def quant_get_income(
        period: str = "last_month",
        start_date: str | None = None,
        end_date: str | None = None,
        compare_to: str | None = None,
        categories: list[str] | None = None,
        exclude_categories: list[str] | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        group_by: str = "category",
        sort_by: str = "amount",
        include_transactions: bool = False,
        top_n: int = 10,
        category_match: str = "exact",
    ) -> dict[str, Any]:
        """Get income breakdown with period filters and transaction samples."""
        return await quant_get_income_impl(
            agent=agent,
            period=period,
            start_date=start_date,
            end_date=end_date,
            compare_to=compare_to,
            categories=categories,
            exclude_categories=exclude_categories,
            min_amount=min_amount,
            max_amount=max_amount,
            group_by=group_by,
            sort_by=sort_by,
            include_transactions=include_transactions,
            top_n=top_n,
            category_match=category_match,
        )

    @tool
    async def quant_get_cashflow(months: int = 6) -> dict[str, Any]:
        """Get monthly cash flow series for trend and burn analysis."""
        return await quant_get_cashflow_impl(agent=agent, months=months)

    @tool
    async def quant_get_budget_diagnostics(
        months: int = 3,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Get budget-fit diagnostics for recent complete months."""
        return await quant_get_budget_diagnostics_impl(
            agent=agent,
            months=months,
            as_of=as_of,
        )

    @tool
    async def quant_simulate_spending(
        expense_amount: float,
        expense_currency: str | None = None,
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
        source: str = "sql",
    ) -> dict[str, Any]:
        """Simulate affordability impact of a purchase and return risk-oriented report."""
        return await quant_simulate_spending_impl(
            agent=agent,
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
            safety_margin_pct=safety_margin_pct,
            source=source,
        )

    @tool
    async def quant_analyze_drawdown(
        scenario: str = "2020_covid",
        use_sql: bool = True,
    ) -> Any:
        """Analyze historical drawdown impact for crisis scenarios."""
        return await quant_analyze_drawdown_impl(
            agent=agent,
            scenario=scenario,
            use_sql=use_sql,
        )

    @tool
    async def quant_get_accounts() -> dict[str, Any]:
        """Get account schema summary (category structure only, no monetary values)."""
        return await quant_get_accounts_impl(agent=agent)

    @tool
    async def quant_account_snapshot(account_id: str | None = None) -> dict[str, Any]:
        """Get one account's current balance and recent transactions."""
        return await quant_account_snapshot_impl(agent=agent, account_id=account_id)

    @tool
    async def quant_get_goals(include_inactive: bool = False) -> dict[str, Any]:
        """List the user's quantified financial goals from the ledger."""
        return await quant_get_goals_impl(
            agent=agent, include_inactive=include_inactive
        )

    @tool
    async def cashflow_project_runway(
        liquid_assets: float | None = None,
        monthly_income: float | None = None,
        monthly_expense: float | None = None,
        monthly_burn: float | None = None,
        scenarios: list[dict[str, Any]] | None = None,
    ) -> Any:
        """Project financial runway. Auto-queries ledger for base data if not provided."""
        return await cashflow_project_runway_impl(
            agent=agent,
            liquid_assets=liquid_assets,
            monthly_income=monthly_income,
            monthly_expense=monthly_expense,
            monthly_burn=monthly_burn,
            scenarios=scenarios,
        )

    @tool
    async def cashflow_simulate_life_event(
        event_type: str,
        liquid_assets: float | None = None,
        monthly_income: float | None = None,
        monthly_expense: float | None = None,
        event_params: dict[str, Any] | None = None,
    ) -> Any:
        """Simulate life event impact on runway. Auto-queries ledger for base data if not provided."""
        return await cashflow_simulate_life_event_impl(
            agent=agent,
            event_type=event_type,
            liquid_assets=liquid_assets,
            monthly_income=monthly_income,
            monthly_expense=monthly_expense,
            event_params=event_params,
        )

    @tool
    async def cashflow_bankruptcy_prob(
        liquid_assets: float | None = None,
        monthly_income: float | None = None,
        monthly_expense: float | None = None,
        num_simulations: int = 10000,
        months: int = 120,
    ) -> Any:
        """Monte Carlo bankruptcy probability. Auto-queries ledger for base data if not provided."""
        return await cashflow_bankruptcy_prob_impl(
            agent=agent,
            liquid_assets=liquid_assets,
            monthly_income=monthly_income,
            monthly_expense=monthly_expense,
            num_simulations=num_simulations,
            months=months,
        )

    @tool
    async def risk_portfolio_analysis(
        holdings: dict[str, float],
        historical_returns: dict[str, Any] | None = None,
    ) -> Any:
        """Calculate CVaR, VaR, Sharpe, max drawdown for a portfolio. Auto-fetches returns from market data if not provided."""
        return await risk_portfolio_analysis_impl(
            agent=agent,
            holdings=holdings,
            historical_returns=historical_returns,
        )

    @tool
    async def risk_optimize_allocation(
        holdings: dict[str, float],
        historical_returns: dict[str, Any] | None = None,
        objective: str = "risk_parity",
    ) -> Any:
        """Optimize portfolio allocation (risk_parity/min_variance/max_sharpe). Auto-fetches returns if not provided."""
        return await risk_optimize_allocation_impl(
            agent=agent,
            holdings=holdings,
            historical_returns=historical_returns,
            objective=objective,
        )

    @tool
    async def risk_stress_test(
        holdings: dict[str, float],
        scenario: str,
    ) -> Any:
        """Run portfolio stress test under a named scenario."""
        return await risk_stress_test_impl(
            agent=agent,
            holdings=holdings,
            scenario=scenario,
        )

    @tool
    async def risk_analyze_drawdown(
        portfolio_holdings: dict[str, float],
        current_net_worth: float | None = None,
        current_liquid_assets: float | None = None,
        scenario: str = "2020_covid",
    ) -> Any:
        """Analyze historical drawdown impact. Auto-queries ledger for net worth and liquid assets if not provided."""
        return await risk_analyze_drawdown_impl(
            agent=agent,
            portfolio_holdings=portfolio_holdings,
            current_net_worth=current_net_worth,
            current_liquid_assets=current_liquid_assets,
            scenario=scenario,
        )

    @tool
    async def valuation_debt_score(
        mortgage_principal: float,
        mortgage_rate: float,
        mortgage_term_years: int,
        other_debt_monthly: float = 0.0,
        monthly_income: float | None = None,
    ) -> Any:
        """DSCR and 0-100 debt quality score from amortized mortgage + other debt. mortgage_rate is annual % (e.g. 3.5)."""
        return await valuation_debt_score_impl(
            agent=agent,
            mortgage_principal=mortgage_principal,
            mortgage_rate=mortgage_rate,
            mortgage_term_years=mortgage_term_years,
            other_debt_monthly=other_debt_monthly,
            monthly_income=monthly_income,
        )

    @tool
    async def valuation_prepay_vs_invest(
        prepay_amount: float,
        mortgage_rate: float,
        expected_return: float,
        years: int,
    ) -> Any:
        """Prepay vs invest NPV: mortgage_rate is annual %; expected_return is decimal annual (e.g. 0.08)."""
        return await valuation_prepay_vs_invest_impl(
            agent=agent,
            prepay_amount=prepay_amount,
            mortgage_rate=mortgage_rate,
            expected_return=expected_return,
            years=years,
        )

    @tool
    async def market_fx_rates(base_currency: str | None = None) -> dict[str, Any]:
        """Fetch FX rates and return both direct and reverse currency pairs."""
        return await market_fx_rates_impl(agent=agent, base_currency=base_currency)

    @tool
    async def market_macro_indicators() -> Any:
        """Fetch macro indicators through market data engine."""
        return await market_macro_indicators_impl(agent=agent)

    @tool
    async def market_quote_history(
        tickers: list[str],
        period: str = "3mo",
    ) -> Any:
        """Fetch latest quotes and historical trend summaries in one request."""
        return await market_quote_history_impl(
            agent=agent,
            tickers=tickers,
            period=period,
        )

    @tool
    async def market_historical_returns(
        tickers: list[str],
        period: str = "5y",
    ) -> Any:
        """Fetch historical returns for tickers and time period."""
        return await market_historical_returns_impl(
            agent=agent,
            tickers=tickers,
            period=period,
        )

    @tool
    async def scoring_anomaly_detection(
        values: list[float] | None = None,
        z_threshold: float = 2.5,
        labels: list[str] | None = None,
        months: int = 12,
    ) -> Any:
        """Detect spending anomalies. Auto-queries ledger for monthly expenses if values not provided."""
        return await scoring_anomaly_detection_impl(
            agent=agent,
            values=values,
            z_threshold=z_threshold,
            labels=labels,
            months=months,
        )

    @tool
    async def scoring_burn_stats(
        burn_series: list[float] | None = None,
        months: int = 12,
    ) -> Any:
        """Burn-rate descriptive statistics. Auto-queries ledger for monthly burn if series not provided."""
        return await scoring_burn_stats_impl(
            agent=agent, burn_series=burn_series, months=months
        )

    return [
        quant_deep_scan,
        quant_get_balance,
        quant_get_expenses,
        quant_get_income,
        quant_get_cashflow,
        quant_get_budget_diagnostics,
        quant_simulate_spending,
        quant_analyze_drawdown,
        quant_get_accounts,
        quant_account_snapshot,
        quant_get_goals,
        cashflow_project_runway,
        cashflow_simulate_life_event,
        cashflow_bankruptcy_prob,
        risk_portfolio_analysis,
        risk_optimize_allocation,
        risk_stress_test,
        risk_analyze_drawdown,
        valuation_debt_score,
        valuation_prepay_vs_invest,
        market_fx_rates,
        market_macro_indicators,
        market_quote_history,
        market_historical_returns,
        scoring_anomaly_detection,
        scoring_burn_stats,
    ]
