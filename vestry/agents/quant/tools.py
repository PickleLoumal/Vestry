"""Quant tool implementations used by the Responses-native registry."""

from __future__ import annotations

import dataclasses
import math
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from vestry.agents.quant.analytics import cash_flow_has_activity
from vestry.agents.quant.calc import (
    FormulaError,
    formula_numeric_literals,
    formula_variable_names,
    positional_formula,
    safe_eval,
)
from vestry.agents.quant.engines.cashflow import validate_monte_carlo_controls
from vestry.agents.quant.engines.models import RunwayProjection, RunwayState
from vestry.agents.quant.reports import build_report
from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.formula_constants import normalize_typed_formula_constant
from vestry.attribution.formula_semantics import (
    declared_quantity_signature,
    formula_quantity_identity_error_details,
    infer_formula_quantity_signature,
    quantity_signature,
    quantity_signatures_compatible,
)
from vestry.attribution.scope import formula_evidence_scope_payload
from vestry.domain.financial_metrics import SavingsRate
from vestry.domain.health import DataHealthReport
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CashFlowWindow,
    CashFlowWindowMode,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.repositories.account import LedgerAccountRepository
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


def _require_matching_currency(
    value: object,
    *,
    expected: str,
    context: str,
) -> None:
    currency = _required_currency(value, context=context)
    if currency != expected:
        raise ValueError(
            f"{context} currency {currency} differs from ledger scope {expected}"
        )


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


def _flow_breakdown_has_source_activity(
    result: dict[str, Any],
    *,
    total_key: str,
    list_key: str,
) -> bool:
    source_count = result.get("source_transaction_count")
    if source_count is not None:
        return int(source_count) > 0
    return bool(result.get(list_key)) or float(result.get(total_key) or 0.0) != 0.0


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


async def _resolve_base_financials(
    agent: "QuantAgent",
    *,
    window: CashFlowWindow | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Query ledger for base financial metrics shared across multiple tools.

    Returns a dict with keys: liquid_assets, monthly_income, monthly_expense,
    net_worth, total_assets, total_liabilities, reporting_currency.
    """
    window = window or CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=6,
        as_of=ledger_business_date(),
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    from vestry.onboarding.baseline_resolver import FinancialBaselineResolver

    baseline = await FinancialBaselineResolver().resolve(
        owner_user_id=getattr(agent.sql_repo, "_owner_user_id", None),
        cash_flow=cash_flow,
        as_of=as_of,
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
    net_worth_data = await agent.sql_repo.get_net_worth(
        avg_monthly_expense=avg_expense,
        as_of=as_of,
    )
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
        "cash_flow_window": window.metadata(),
        "cash_flow_has_activity": cash_flow_has_activity(cash_flow),
        "baseline_source": baseline.get("source") if baseline is not None else None,
    }


async def _resolve_position_financials(
    agent: "QuantAgent",
    *,
    as_of: date,
) -> dict[str, float | str]:
    """Resolve point-in-time balance metrics without querying cash-flow history."""

    net_worth_data = await agent.sql_repo.get_net_worth(as_of=as_of)
    financial_structure = net_worth_data.get("financial_structure")
    if not isinstance(financial_structure, dict):
        raise RuntimeError("ledger financial structure is missing")
    return {
        "net_worth": _required_financial_float(
            net_worth_data,
            "net_worth",
            context="net worth",
        ),
        "liquid_assets": _required_financial_float(
            financial_structure,
            "liquid_assets",
            context="financial structure",
        ),
        "reporting_currency": _required_currency(
            net_worth_data.get("reporting_currency"),
            context="ledger reporting",
        ),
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


async def _financial_output(
    agent: "QuantAgent",
    value: Any,
    *,
    reporting_currency: str | None = None,
) -> Any:
    normalized = _normalize_output(value)
    if not isinstance(normalized, dict):
        return normalized
    currency = _required_currency(
        reporting_currency or await agent.sql_repo.get_reporting_currency(),
        context="ledger reporting",
    )
    normalized.setdefault("reporting_currency", currency)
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
    as_of: str | date | None = None,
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
            as_of=as_of,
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
        as_of=as_of,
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
    as_of: str | date | None = None,
) -> dict[str, Any]:
    analysis_date = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    net_worth = await (
        agent.sql_repo.get_net_worth(as_of=analysis_date)
        if analysis_date is not None
        else agent.sql_repo.get_net_worth()
    )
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
    if (
        isinstance(raw_financial_structure, dict)
        and financial_structure.get("liquid_assets") is not None
    ):
        balance_summary["financial_structure"] = financial_structure
    if include_breakdown:
        balance_summary["assets_breakdown"] = net_worth.get("assets_breakdown", [])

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
    trailing_months: int | None = None,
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
    currency = _required_currency(result.get("currency"), context="expense breakdown")

    calendar_window: CalendarMonthComparisonWindow | None = None
    if compare_categories and (compare_to or "").strip().lower() == "calendar_month":
        current_start = str(result.get("start_date") or "").strip()
        current_end = str(result.get("end_date") or "").strip()
        if not current_start or not current_end:
            raise ValueError("calendar-month comparison requires bounded current dates")
        calendar_window = CalendarMonthComparisonWindow.resolve(
            current_start_date=date.fromisoformat(current_start),
            current_end_date=date.fromisoformat(current_end),
            trailing_months=3 if trailing_months is None else trailing_months,
        )
        comparison = result.get("comparison")
        if not isinstance(comparison, dict):
            comparison = {}
            result["comparison"] = comparison
        previous_start, previous_end = calendar_window.trailing_periods[0]
        comparison.update(
            {
                "compare_to": "calendar_month",
                "current_start_date": current_start,
                "current_end_date": current_end,
                "previous_start_date": previous_start.isoformat(),
                "previous_end_date": previous_end.isoformat(),
            }
        )

    if compare_categories and isinstance(result.get("comparison"), dict):
        comparison = result["comparison"]
        previous_start = str(comparison.get("previous_start_date") or "").strip()
        previous_end = str(comparison.get("previous_end_date") or "").strip()
        if previous_start and previous_end:
            comparison_windows = [(previous_start, previous_end)]
            if calendar_window is not None:
                comparison_windows = [
                    (window_start.isoformat(), window_end.isoformat())
                    for window_start, window_end in calendar_window.trailing_periods
                ]

            trailing_results = []
            for window_start, window_end in comparison_windows:
                trailing_results.append(
                    await agent.sql_repo.get_expenses_by_period(
                        period="custom",
                        start_date=window_start,
                        end_date=window_end,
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
                )
            previous = trailing_results[0]
            category_comparison = _category_period_comparison(
                current=result.get("categories"),
                previous=previous.get("categories"),
                trailing=trailing_results if calendar_window is not None else None,
                limit=top_n,
                currency=currency,
            )
            comparison["categories"] = category_comparison
            if calendar_window is not None:
                trailing_totals = [
                    Decimal(str(item.get("total_expense") or 0))
                    for item in trailing_results
                ]
                trailing_average = quantize_currency_amount(
                    sum(trailing_totals, Decimal("0")) / Decimal(len(trailing_totals)),
                    currency,
                )
                current_total = Decimal(str(result.get("total_expense") or 0))
                previous_total = trailing_totals[0]
                change_from_previous = quantize_currency_amount(
                    current_total - previous_total,
                    currency,
                )
                change_from_average = quantize_currency_amount(
                    current_total - trailing_average,
                    currency,
                )
                comparison.update(
                    {
                        "prev_total": float(previous_total),
                        "change_amount": float(change_from_previous),
                        "change_pct": (
                            float(
                                (
                                    change_from_previous
                                    / previous_total
                                    * Decimal("100")
                                ).quantize(Decimal("0.01"))
                            )
                            if previous_total > 0
                            else None
                        ),
                        "percentage_state": (
                            "available" if previous_total > 0 else "unavailable"
                        ),
                        "percentage_unavailable_reason": (
                            None if previous_total > 0 else "zero_baseline"
                        ),
                        "alignment": calendar_window.alignment,
                        "trailing_months": len(trailing_results),
                        "trailing_average": float(trailing_average),
                        "change_from_trailing_average": float(change_from_average),
                        "change_from_trailing_average_pct": (
                            float(
                                (
                                    change_from_average
                                    / trailing_average
                                    * Decimal("100")
                                ).quantize(Decimal("0.01"))
                            )
                            if trailing_average > 0
                            else None
                        ),
                        "current_period_state": calendar_window.period_state.value,
                        "trailing_periods": [
                            {
                                "start_date": window_start,
                                "end_date": window_end,
                                "amount": float(total),
                            }
                            for (window_start, window_end), total in zip(
                                comparison_windows,
                                trailing_totals,
                                strict=True,
                            )
                        ],
                    }
                )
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
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if _flow_breakdown_has_source_activity(
                result,
                total_key="total_expense",
                list_key="categories",
            )
            else DataHealthReport.empty()
        ),
        "expense_breakdown": result,
        "summary_text": _qualitative_summary_text("expenses"),
    }


def _category_period_comparison(
    *,
    current: Any,
    previous: Any,
    trailing: list[dict[str, Any]] | None = None,
    limit: int,
    currency: str = "HKD",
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
    trailing_rows = [
        _rows_by_identity(item.get("categories")) for item in trailing or []
    ]
    comparisons: list[dict[str, Any]] = []
    identities = current_by_id.keys() | previous_by_id.keys()
    for rows in trailing_rows:
        identities |= rows.keys()
    for identity in identities:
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
        comparison = {
            "category_id": descriptor.get("category_id"),
            "root_category_id": descriptor.get("root_category_id"),
            "name": str(descriptor.get("name") or identity),
            "path": str(
                descriptor.get("path") or descriptor.get("name") or identity
            ),
            "category_view": str(descriptor.get("category_view") or "full_path"),
            "current_amount": float(current_amount),
            "previous_amount": float(previous_amount),
            "change_amount": float(change_amount),
            "change_pct": (
                float(change_percentage) if change_percentage is not None else None
            ),
            "current_percentage": float(current_percentage),
            "previous_percentage": float(previous_percentage),
            "share_change_points": float(current_percentage - previous_percentage),
        }
        if trailing_rows:
            period_amounts = [
                Decimal(str(rows.get(identity, {}).get("amount") or 0))
                for rows in trailing_rows
            ]
            trailing_average = quantize_currency_amount(
                sum(period_amounts, Decimal("0")) / Decimal(len(period_amounts)),
                currency,
            )
            change_from_average = quantize_currency_amount(
                current_amount - trailing_average,
                currency,
            )
            comparison.update(
                {
                    "trailing_average": float(trailing_average),
                    "change_from_trailing_average": float(change_from_average),
                    "change_from_trailing_average_pct": (
                        float(
                            (
                                change_from_average
                                / trailing_average
                                * Decimal("100")
                            ).quantize(Decimal("0.01"))
                        )
                        if trailing_average > 0
                        else None
                    ),
                    "trailing_periods": [
                        {
                            "start_date": str(item.get("start_date") or ""),
                            "end_date": str(item.get("end_date") or ""),
                            "amount": float(amount),
                        }
                        for item, amount in zip(
                            trailing or [],
                            period_amounts,
                            strict=True,
                        )
                    ],
                }
            )
        comparisons.append(comparison)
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
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if _flow_breakdown_has_source_activity(
                result,
                total_key="total_income",
                list_key="sources",
            )
            else DataHealthReport.empty()
        ),
        "income_breakdown": result,
        "summary_text": _qualitative_summary_text("income"),
    }


async def quant_get_cashflow_impl(
    agent: "QuantAgent",
    months: int = 6,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    analysis_date = (
        date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    ) or ledger_business_date()
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS,
        months=months,
        as_of=analysis_date,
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
            if cash_flow_has_activity(cash_flow)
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
    if not cash_flow_has_activity(cash_flow):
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
    fx_rate: float | None = None,
    safety_margin_pct: float = 0.05,
    source: str = "sql",
) -> dict[str, Any]:
    if not expense_currency:
        base = await _resolve_base_financials(agent)
        expense_currency = str(base["reporting_currency"])
    expense_currency = expense_currency.strip().upper()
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


async def quant_account_snapshot_impl(
    agent: "QuantAgent",
    account_id: str | None = None,
) -> dict[str, Any]:
    if not account_id or not str(account_id).strip():
        return {
            "account": None,
            "health": _health_to_dict(
                DataHealthReport.empty(action_required="select_account")
            ),
            "summary_text": "No account was selected.",
        }

    normalized_account_id = str(account_id).strip()
    ledger_id, owner_user_id = await _agent_ledger_scope(agent)
    preview = await LedgerAccountRepository(
        ledger_id=ledger_id,
        owner_user_id=owner_user_id,
    ).get_account_preview(normalized_account_id)
    if preview is None:
        return {
            "account": None,
            "health": _health_to_dict(
                DataHealthReport.empty(action_required="select_account")
            ),
            "summary_text": "The selected account was not found.",
        }

    account = preview["account"]
    currency = _required_currency(
        account.get("currency_code"), context="account"
    )
    balance = _required_financial_float(
        account, "current_balance", context="account"
    )
    name = str(account.get("name") or normalized_account_id)
    account_snapshot = {
        "id": account.get("id"),
        "name": name,
        "type": account.get("type"),
        "currency_code": currency,
        "current_balance": balance,
        "account_role": account.get("account_role"),
        "include_net_worth": bool(account.get("include_net_worth")),
        "card_network": str(account.get("card_network") or "generic"),
        "last_activity_date": account.get("last_activity_date"),
    }
    return _normalize_output(
        {
            "account": account_snapshot,
        }
    )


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


async def cashflow_project_runway_impl(
    agent: "QuantAgent",
    *,
    as_of: str,
    reporting_currency: str,
    liquid_assets: float | None = None,
    monthly_income: float | None = None,
    monthly_expense: float | None = None,
    monthly_burn: float | None = None,
) -> Any:
    resolved_as_of = date.fromisoformat(as_of)
    liquid_assets_was_explicit = liquid_assets is not None
    monthly_income_was_explicit = monthly_income is not None
    monthly_expense_was_explicit = monthly_expense is not None
    monthly_burn_was_explicit = monthly_burn is not None
    for name, value in (
        ("liquid_assets", liquid_assets),
        ("monthly_income", monthly_income),
        ("monthly_expense", monthly_expense),
        ("monthly_burn", monthly_burn),
    ):
        if value is not None and (
            isinstance(value, bool)
            or not math.isfinite(float(value))
            or float(value) < 0
        ):
            raise ValueError(f"{name} must be a non-negative finite number")
    if monthly_burn is not None and (
        monthly_income is not None or monthly_expense is not None
    ):
        raise ValueError(
            "monthly_burn cannot be combined with monthly_income or monthly_expense"
        )

    has_explicit_assumptions = any(
        value is not None
        for value in (
            liquid_assets,
            monthly_income,
            monthly_expense,
            monthly_burn,
        )
    )
    uses_ledger = False
    baseline_source: str | None = None
    cash_flow_window: dict[str, Any] | None = None

    needs_flow_resolution = monthly_burn is None and (
        monthly_income is None or monthly_expense is None
    )
    if needs_flow_resolution:
        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=6,
            as_of=resolved_as_of,
        )
        base = await _resolve_base_financials(
            agent,
            window=window,
            as_of=resolved_as_of,
        )
        _require_matching_currency(
            base["reporting_currency"],
            expected=reporting_currency,
            context="runway source",
        )
        uses_ledger = True
        cash_flow_window = dict(base["cash_flow_window"])
        baseline_source = (
            str(base["baseline_source"]) if base["baseline_source"] else None
        )
        liquid_assets = _resolve(liquid_assets, base["liquid_assets"], "liquid_assets")
        monthly_income = _resolve(
            monthly_income, base["monthly_income"], "monthly_income"
        )
        monthly_expense = _resolve(
            monthly_expense, base["monthly_expense"], "monthly_expense"
        )
        if not bool(base["cash_flow_has_activity"]) and baseline_source is None:
            unavailable = RunwayProjection(
                base_scenario_months=None,
                base_scenario_state=RunwayState.UNAVAILABLE,
                optimistic_scenario_months=None,
                optimistic_scenario_state=RunwayState.UNAVAILABLE,
                pessimistic_scenario_months=None,
                pessimistic_scenario_state=RunwayState.UNAVAILABLE,
                status="UNAVAILABLE",
                recommendation=(
                    "No ledger activity is available to estimate monthly net burn."
                ),
            )
            normalized = await _financial_output(
                agent,
                unavailable,
                reporting_currency=reporting_currency,
            )
            normalized["input_source"] = (
                "mixed" if has_explicit_assumptions else "ledger"
            )
            normalized["cash_flow_window"] = cash_flow_window
            normalized["baseline_source"] = None
            normalized["input_snapshot"] = {
                "liquid_assets": {
                    "value": liquid_assets,
                    "source": (
                        "explicit" if liquid_assets_was_explicit else "ledger"
                    ),
                },
                "monthly_income": {
                    "value": monthly_income,
                    "source": (
                        "explicit" if monthly_income_was_explicit else "ledger"
                    ),
                },
                "monthly_expense": {
                    "value": monthly_expense,
                    "source": (
                        "explicit" if monthly_expense_was_explicit else "ledger"
                    ),
                },
                "monthly_net_burn": {
                    "value": max(float(monthly_expense) - float(monthly_income), 0.0),
                    "source": "derived",
                },
            }
            normalized["health"] = _health_to_dict(DataHealthReport.empty())
            return normalized
    elif liquid_assets is None:
        position = await _resolve_position_financials(
            agent,
            as_of=resolved_as_of,
        )
        _require_matching_currency(
            position["reporting_currency"],
            expected=reporting_currency,
            context="runway position",
        )
        uses_ledger = True
        liquid_assets = float(position["liquid_assets"])

    if monthly_burn is not None:
        monthly_income = 0.0
        monthly_expense = 0.0
    if any(
        not math.isfinite(float(value)) or float(value) < 0
        for value in (liquid_assets, monthly_income, monthly_expense)
    ):
        raise ValueError("resolved runway inputs must be non-negative finite numbers")
    result = agent.cashflow_engine.project_runway(
        liquid_assets=liquid_assets,
        monthly_income=monthly_income,
        monthly_expense=monthly_expense,
        monthly_burn=monthly_burn,
    )
    normalized = await _financial_output(
        agent,
        result,
        reporting_currency=reporting_currency,
    )
    normalized["input_source"] = (
        "mixed"
        if baseline_source is not None or (uses_ledger and has_explicit_assumptions)
        else "ledger"
        if uses_ledger
        else "explicit"
    )
    normalized["cash_flow_window"] = cash_flow_window
    normalized["baseline_source"] = baseline_source
    auto_flow_source = "onboarding_baseline" if baseline_source else "ledger"
    normalized["input_snapshot"] = {
        "liquid_assets": {
            "value": liquid_assets,
            "source": "explicit" if liquid_assets_was_explicit else "ledger",
        },
        "monthly_income": (
            None
            if monthly_burn_was_explicit
            else {
                "value": monthly_income,
                "source": (
                    "explicit" if monthly_income_was_explicit else auto_flow_source
                ),
            }
        ),
        "monthly_expense": (
            None
            if monthly_burn_was_explicit
            else {
                "value": monthly_expense,
                "source": (
                    "explicit" if monthly_expense_was_explicit else auto_flow_source
                ),
            }
        ),
        "monthly_net_burn": {
            "value": (
                monthly_burn
                if monthly_burn_was_explicit
                else max(float(monthly_expense) - float(monthly_income), 0.0)
            ),
            "source": "explicit" if monthly_burn_was_explicit else "derived",
        },
    }
    available_sources = []
    if uses_ledger:
        available_sources.append("ledger_sql")
    if baseline_source is not None:
        available_sources.append("onboarding_baseline")
    if has_explicit_assumptions:
        available_sources.append("explicit_assumptions")
    normalized["health"] = _health_to_dict(
        DataHealthReport.healthy(sources=available_sources)
    )
    return normalized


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
    *,
    as_of: str,
    reporting_currency: str,
    portfolio_holdings: dict[str, float],
    current_net_worth: float | None = None,
    current_liquid_assets: float | None = None,
    scenario: str = "2020_covid",
) -> Any:
    if not portfolio_holdings:
        raise ValueError("portfolio_holdings must contain at least one position")
    if _normalize_market_tickers(list(portfolio_holdings)) != list(
        portfolio_holdings
    ):
        raise ValueError(
            "portfolio holding symbols must use canonical uppercase market symbols"
        )
    weights = [float(weight) for weight in portfolio_holdings.values()]
    if any(not math.isfinite(weight) or weight < 0 for weight in weights):
        raise ValueError("portfolio holding weights must be finite and non-negative")
    if not math.isclose(sum(weights), 1.0, rel_tol=0.0, abs_tol=1e-6):
        raise ValueError("portfolio holding weights must sum to 1")
    for name, value in (
        ("current_net_worth", current_net_worth),
        ("current_liquid_assets", current_liquid_assets),
    ):
        if value is not None and (
            isinstance(value, bool)
            or not math.isfinite(float(value))
            or float(value) < 0
        ):
            raise ValueError(f"{name} must be a non-negative finite number")

    supplied_base_values = sum(
        value is not None for value in (current_net_worth, current_liquid_assets)
    )
    uses_ledger = supplied_base_values < 2
    if current_net_worth is None or current_liquid_assets is None:
        base = await _resolve_position_financials(
            agent,
            as_of=date.fromisoformat(as_of),
        )
        _require_matching_currency(
            base["reporting_currency"],
            expected=reporting_currency,
            context="position",
        )
        current_net_worth = _resolve(current_net_worth, base["net_worth"], "net_worth")
        current_liquid_assets = _resolve(
            current_liquid_assets, base["liquid_assets"], "liquid_assets"
        )
    if any(
        not math.isfinite(float(value)) or float(value) < 0
        for value in (current_net_worth, current_liquid_assets)
    ):
        raise ValueError("resolved drawdown inputs must be non-negative finite numbers")
    result = await agent.risk_model_engine.analyze_historical_drawdown(
        portfolio_holdings=portfolio_holdings,
        current_net_worth=current_net_worth,
        current_liquid_assets=current_liquid_assets,
        scenario=scenario,
    )
    normalized = await _financial_output(
        agent,
        result,
        reporting_currency=reporting_currency,
    )
    normalized["input_source"] = (
        "ledger"
        if supplied_base_values == 0
        else "mixed"
        if uses_ledger
        else "explicit"
    )
    if normalized.get("calculation_method") == "benchmark_estimate":
        normalized["health"] = _health_to_dict(
            DataHealthReport.partial(
                available=["benchmark_catalog"],
                failed=["historical_market_data"],
                missing_types=["observed_crisis_returns"],
            )
        )
    else:
        normalized["health"] = _health_to_dict(
            DataHealthReport.healthy(sources=["historical_market_data"])
        )
    return normalized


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
    *,
    as_of: str,
    reporting_currency: str,
    prepay_amount: float,
    mortgage_rate: float,
    expected_return: float,
    years: int,
) -> Any:
    date.fromisoformat(as_of)
    result = agent.valuation_engine.compare_prepay_vs_invest(
        prepay_amount=prepay_amount,
        mortgage_rate=mortgage_rate,
        expected_return=expected_return,
        years=years,
    )
    normalized = await _financial_output(
        agent,
        result,
        reporting_currency=reporting_currency,
    )
    normalized["health"] = _health_to_dict(
        DataHealthReport.healthy(sources=["deterministic_valuation_engine"])
    )
    return normalized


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


async def market_macro_indicators_impl(
    agent: "QuantAgent",
    *,
    as_of: str,
    reporting_currency: str,
) -> Any:
    date.fromisoformat(as_of)
    result = await agent.market_data_engine.get_macro_indicators()
    normalized = _normalize_output(result)
    if not isinstance(normalized, dict):
        raise RuntimeError("macro indicator engine returned an invalid result")
    observations = normalized.get("observations")
    observations = observations if isinstance(observations, list) else []
    observed_metrics = {
        str(item.get("metric_id"))
        for item in observations
        if isinstance(item, dict)
    }
    available_count = len(observed_metrics)
    source = str(normalized.get("source") or "unavailable")
    if available_count == 3:
        health = DataHealthReport.healthy(sources=[source])
    elif available_count:
        health = DataHealthReport.partial(
            available=[source],
            failed=["macro_indicator_provider"],
            missing_types=[
                name
                for name in ("inflation_rate", "risk_free_rate", "gdp_growth")
                if name not in observed_metrics
            ],
        )
    else:
        health = DataHealthReport.unavailable(
            failed_sources=["macro_indicator_provider"]
        )
    normalized["reporting_currency"] = _required_currency(
        reporting_currency,
        context="ledger reporting",
    )
    normalized["health"] = _health_to_dict(health)
    return normalized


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
    *,
    as_of: str,
    reporting_currency: str,
    months: int = 12,
) -> Any:
    months = int(months)
    if months < 1 or months > 60:
        raise ValueError("months must be between 1 and 60")
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=months,
        as_of=date.fromisoformat(as_of),
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    cash_flow_window = window.metadata()
    source_transaction_count = sum(
        int(row.get("transaction_count") or 0) for row in cash_flow
    )
    observations: list[dict[str, Any]] = []
    for row in cash_flow:
        period = str(row.get("period") or "").strip()
        if len(period) != 7 or period[4] != "-":
            raise ValueError("cash-flow rows require a YYYY-MM period")
        observations.append(
            {
                "period": period,
                "burn": max(
                    -_required_financial_float(
                        row,
                        "net",
                        context="cash-flow row",
                    ),
                    0.0,
                ),
                "transaction_count": int(row.get("transaction_count") or 0),
            }
        )
    burn_series = [float(observation["burn"]) for observation in observations]
    if not burn_series:
        raise ValueError("burn_series must contain at least one monthly observation")
    normalized_series = [float(value) for value in burn_series]
    if any(not math.isfinite(value) or value < 0 for value in normalized_series):
        raise ValueError("burn_series values must be finite and non-negative")
    result = agent.scoring_engine.calculate_burn_stats(normalized_series)
    normalized = await _financial_output(
        agent,
        result,
        reporting_currency=reporting_currency,
    )
    normalized["input_source"] = "ledger"
    normalized["cash_flow_window"] = cash_flow_window
    normalized["observation_count"] = len(normalized_series)
    normalized["source_transaction_count"] = source_transaction_count
    normalized["observations"] = observations
    normalized["health"] = _health_to_dict(
        DataHealthReport.empty()
        if source_transaction_count == 0
        else DataHealthReport.healthy(sources=["ledger_sql"])
    )
    return normalized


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
                "source": "evidence",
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
            concrete_signatures = tuple(
                signature for signature in input_signatures if signature is not None
            )
            output_signature = declared_quantity_signature(
                unit=output_unit,
                currency=output_currency if output_unit == "currency" else None,
                per_unit=output_per_unit,
            )
            try:
                inferred_signature = infer_formula_quantity_signature(
                    attribution_expression,
                    concrete_signatures,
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
                        **formula_quantity_identity_error_details(
                            input_names=input_names,
                            input_signatures=concrete_signatures,
                            expected_signature=output_signature,
                            error=exc,
                        ),
                    }
                )
                continue

        relation = str(item.get("scope_relation") or "same_scope").strip().lower()
        evidence_input_names = [
            name
            for name in input_names
            if input_metadata[name].get("evidence_alias")
        ]
        try:
            derived_scope = formula_evidence_scope_payload(
                [
                    {
                        "semantic_role": canonical_quantity_context[
                            name
                        ].semantic_role,
                        "source_authority": (_scope_context or {})
                        .get(name, {})
                        .get("source_authority"),
                        "scope_payload": (_scope_context or {})
                        .get(name, {})
                        .get("scope_payload"),
                        "scope_fingerprint": (_scope_context or {})
                        .get(name, {})
                        .get("scope_fingerprint"),
                    }
                    for name in evidence_input_names
                ],
                relation=relation,
            )
        except ValueError as exc:
            message = str(exc)
            results.append(
                {
                    "formula": formula_str,
                    "label": label,
                    "ok": False,
                    "error_code": (
                        "formula_partial_scope"
                        if "mix scoped and unscoped" in message.lower()
                        else "formula_scope_mismatch"
                    ),
                    "error": message,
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

    success_count = sum(
        1 for result in results if isinstance(result, dict) and result.get("ok") is True
    )
    failure_count = len(results) - success_count
    batch_status = (
        "failed"
        if success_count == 0
        else "partial"
        if failure_count
        else "success"
    )
    payload = {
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
        "batch_status": batch_status,
        "success_count": success_count,
        "failure_count": failure_count,
    }
    if batch_status == "failed":
        payload.update(
            {
                "error": True,
                "error_code": "formula_batch_failed",
                "retryable": all(
                    str(result.get("error_code") or "")
                    in {
                        "formula_input_missing",
                        "formula_input_proof_failed",
                        "formula_invalid_expression",
                        "formula_output_currency_missing",
                        "formula_output_per_unit_invalid",
                        "formula_unattributed_numeric_literal",
                    }
                    for result in results
                    if isinstance(result, dict)
                ),
                "summary": (
                    "Formula evaluation failed; no computed result was produced."
                ),
            }
        )
    elif batch_status == "partial":
        payload["summary"] = (
            "Formula evaluation completed with some failed calculations."
        )
    else:
        payload["summary"] = "Formula evaluation completed."
    return payload
