"""Quant tool handlers (per-domain factory).

Closures moved verbatim from the former ``create_tool_registry``; only the
enclosing scope changed (the captured agent is now a factory parameter).
"""

from __future__ import annotations

from typing import Any

from pydantic_core import to_jsonable_python

from vestry.application.services.quant_tool_contract import (
    make_quant_query_scope,
    validate_quant_tool_result,
)
from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.orchestrator.tools.evidence import _attach_evidence


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


_SUMMARY_TEXT: dict[str, str] = {
    "quant_deep_scan": "Full financial health scan completed from ledger data.",
    "quant_get_balance": "Net worth and balance sheet retrieved from the ledger.",
    "quant_get_expenses": "Expense breakdown retrieved from the ledger.",
    "quant_get_income": "Income breakdown retrieved from the ledger.",
    "quant_get_cashflow": "Cash flow history retrieved from the ledger.",
    "quant_get_budget_diagnostics": (
        "Budget-fit diagnostics completed from ledger history."
    ),
    "quant_simulate_spending": "Spending affordability simulation completed.",
    "quant_analyze_drawdown": "Historical drawdown analysis completed.",
    "quant_get_accounts": "Expense category names were retrieved from the ledger.",
    "quant_account_snapshot": "The selected account snapshot was retrieved.",
    "quant_get_goals": "Financial goals and their current progress were retrieved.",
    "quant_eval_formula": "Requested financial formulas were evaluated.",
}

_CLAIM_CONSTRAINTS: dict[str, list[str]] = {
    "quant_get_balance": [
        "This result is one point-in-time balance observation.",
        (
            "Do not claim net-worth growth, decline, or income conversion into net "
            "worth unless another dated net-worth observation with the same scope "
            "is available."
        ),
    ],
    "quant_get_cashflow": [
        (
            "Cash flow can establish income, expense, and net-saving changes; it "
            "cannot by itself establish a change in net worth."
        ),
    ],
    "quant_get_expenses": [
        (
            "Expense patterns do not establish motives, relationship state, "
            "psychological mechanisms, or future behavior; label any such "
            "interpretation as a hypothesis."
        ),
    ],
    "quant_get_income": [
        (
            "Income changes do not establish their cause unless the returned source "
            "breakdown directly identifies that cause."
        ),
    ],
}


def _nested_mapping(payload: dict[str, Any], *path: str) -> dict[str, Any]:
    value: Any = payload
    for key in path:
        if not isinstance(value, dict):
            return {}
        value = value.get(key)
    return value if isinstance(value, dict) else {}


def _quant_category_range(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    breakdown: dict[str, Any],
) -> tuple[dict[str, Any] | None, bool | None]:
    if tool_name not in {"quant_get_expenses", "quant_get_income"}:
        return None, None
    filters = _nested_mapping(breakdown, "filters")

    def labels(name: str) -> list[str]:
        raw = filters.get(name, arguments.get(name))
        if not isinstance(raw, list):
            return []
        normalized: list[str] = []
        seen: set[str] = set()
        for value in raw:
            label = str(value).strip()
            identity = label.casefold()
            if label and identity not in seen:
                normalized.append(label)
                seen.add(identity)
        return normalized

    match = str(
        filters.get("category_match") or arguments.get("category_match") or "exact"
    ).strip()
    view = str(
        filters.get("category_view")
        or arguments.get("category_view")
        or ("root" if match == "root" else "full_path")
    ).strip()
    return (
        {
            "include": labels("categories"),
            "exclude": labels("exclude_categories"),
            "match": match,
            "view": view,
        },
        bool(filters.get("exclude_from_ei", True)),
    )


async def _contractualize_quant_result(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    result: Any,
    quant_agent: Any,
) -> dict[str, Any]:
    if not isinstance(result, dict):
        result = {"result": result}
    if result.get("error") is True:
        return result
    result = to_jsonable_python(
        result,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )

    repository = getattr(quant_agent, "sql_repo", None)
    ledger_resolver = getattr(repository, "resolved_ledger_id", None)
    if not callable(ledger_resolver):
        raise RuntimeError("normalized Quant tools require a ledger-scoped repository")
    ledger_id = str(await ledger_resolver()).strip()

    currency_candidates = (
        result.get("reporting_currency"),
        _nested_mapping(result, "balance").get("currency"),
        _nested_mapping(result, "expense_breakdown").get("currency"),
        _nested_mapping(result, "income_breakdown").get("currency"),
        _nested_mapping(result, "budget_diagnostics").get("currency"),
        _nested_mapping(result, "report", "metrics", "net_worth").get(
            "reporting_currency"
        ),
        _nested_mapping(result, "report", "meta", "analysis_scope").get(
            "reporting_currency"
        ),
    )
    reporting_currency = next(
        (
            str(value).strip().upper()
            for value in currency_candidates
            if isinstance(value, str) and len(value.strip()) == 3
        ),
        "",
    )
    if not reporting_currency:
        currency_resolver = getattr(repository, "get_reporting_currency", None)
        if not callable(currency_resolver):
            raise RuntimeError("normalized Quant result requires reporting currency")
        reporting_currency = str(await currency_resolver()).strip().upper()

    cash_flow_window = result.get("cash_flow_window")
    if not isinstance(cash_flow_window, dict):
        cash_flow_window = _nested_mapping(result, "budget_diagnostics").get(
            "cash_flow_window"
        )
    if not isinstance(cash_flow_window, dict):
        analysis_scope = _nested_mapping(result, "report", "meta", "analysis_scope")
        cash_flow_window = analysis_scope.get("window")
    if not isinstance(cash_flow_window, dict):
        cash_flow_window = {}

    breakdown = _nested_mapping(result, "expense_breakdown") or _nested_mapping(
        result, "income_breakdown"
    )
    as_of = str(
        arguments.get("as_of")
        or cash_flow_window.get("as_of")
        or ledger_business_date().isoformat()
    )
    start_date = (
        str(
            cash_flow_window.get("start_date") or breakdown.get("start_date") or ""
        ).strip()
        or None
    )
    end_date = (
        str(
            cash_flow_window.get("end_date") or breakdown.get("end_date") or as_of
        ).strip()
        or None
    )
    public_arguments = {
        key: value for key, value in arguments.items() if not str(key).startswith("_")
    }
    canonical_arguments = to_jsonable_python(
        public_arguments,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )
    category_range, exclude_from_ei = _quant_category_range(
        tool_name=tool_name,
        arguments=canonical_arguments,
        breakdown=breakdown,
    )
    query_scope = make_quant_query_scope(
        ledger_id=ledger_id,
        tool_name=tool_name,
        as_of=as_of,
        timezone=normalize_timezone_name(
            _nested_mapping(result, "report", "meta", "analysis_scope").get("timezone")
            or get_actor_timezone()
        ),
        reporting_currency=reporting_currency,
        arguments=canonical_arguments,
        start_date=start_date,
        end_date=end_date,
        category_range=category_range,
        exclude_from_ei=exclude_from_ei,
    )

    health = result.get("health")
    health_status = (
        str(health.get("status") or "").strip().lower()
        if isinstance(health, dict)
        else ""
    )
    availability = {
        "partial": "partial",
        "empty": "empty",
        "unavailable": "unavailable",
    }.get(health_status, "available")
    summary_text = str(result.get("summary_text") or _SUMMARY_TEXT[tool_name]).strip()
    if availability == "partial":
        summary_text = f"{summary_text} Some required data is missing."
    elif availability == "empty":
        summary_text = "No ledger records were available for this analysis."
    elif availability == "unavailable":
        summary_text = "Financial data is currently unavailable for this analysis."
    enriched = {
        **result,
        "reporting_currency": reporting_currency,
        "availability": availability,
        "query_scope": query_scope,
        "scope_fingerprint": query_scope["scope_fingerprint"],
        "summary_text": summary_text,
        "claim_constraints": _CLAIM_CONSTRAINTS.get(tool_name, []),
    }
    return validate_quant_tool_result(tool_name, enriched)


async def quant_deep_scan_impl(**kwargs: Any) -> Any:
    """Compatibility seam that keeps the implementation import lazy."""

    return await _quant_tools().quant_deep_scan_impl(**kwargs)


def build_quant_handlers(quant_agent) -> dict[str, Any]:
    async def quant_deep_scan(arguments: dict[str, Any]) -> dict[str, Any]:
        if "cashflow_months" in arguments and "cash_flow_months" not in arguments:
            arguments["cash_flow_months"] = arguments.pop("cashflow_months")
        if "cash_flow_months" in arguments:
            arguments["cash_flow_months"] = int(arguments["cash_flow_months"])
        result = await quant_deep_scan_impl(agent=quant_agent, **arguments)
        result = await _contractualize_quant_result(
            tool_name="quant_deep_scan",
            arguments=arguments,
            result=result,
            quant_agent=quant_agent,
        )
        return _attach_evidence("quant_deep_scan", result)

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_balance_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_balance",
            await _contractualize_quant_result(
                tool_name="quant_get_balance",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_expenses_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_expenses",
            await _contractualize_quant_result(
                tool_name="quant_get_expenses",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_income_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_income",
            await _contractualize_quant_result(
                tool_name="quant_get_income",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_cashflow_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_cashflow",
            await _contractualize_quant_result(
                tool_name="quant_get_cashflow",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_budget_diagnostics(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        tool_arguments = dict(arguments)
        detail = str(tool_arguments.get("detail") or "summary").strip()
        if detail not in {"summary", "monthly"}:
            raise ValueError("detail must be summary or monthly")
        tool_arguments["detail"] = detail
        execution_arguments = {
            key: value for key, value in tool_arguments.items() if key != "detail"
        }
        result = await _quant_tools().quant_get_budget_diagnostics_impl(
            agent=quant_agent,
            **{**execution_arguments, "as_of": raw_as_of},
        )
        return _attach_evidence(
            "quant_get_budget_diagnostics",
            await _contractualize_quant_result(
                tool_name="quant_get_budget_diagnostics",
                arguments=tool_arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_simulate_spending(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_simulate_spending_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_simulate_spending",
            await _contractualize_quant_result(
                tool_name="quant_simulate_spending",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_analyze_drawdown_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_analyze_drawdown",
            await _contractualize_quant_result(
                tool_name="quant_analyze_drawdown",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_accounts(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_accounts_impl(agent=quant_agent)
        return _attach_evidence(
            "quant_get_accounts",
            await _contractualize_quant_result(
                tool_name="quant_get_accounts",
                arguments={},
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_account_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_account_snapshot_impl(
            agent=quant_agent, **arguments
        )
        if result.get("error") is True:
            return result
        return _attach_evidence(
            "quant_account_snapshot",
            await _contractualize_quant_result(
                tool_name="quant_account_snapshot",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_get_goals(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_goals_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_goals",
            await _contractualize_quant_result(
                tool_name="quant_get_goals",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    async def quant_eval_formula(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_eval_formula_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_eval_formula",
            await _contractualize_quant_result(
                tool_name="quant_eval_formula",
                arguments=arguments,
                result=result,
                quant_agent=quant_agent,
            ),
        )

    return {
        "quant_deep_scan": quant_deep_scan,
        "quant_get_balance": quant_get_balance,
        "quant_get_expenses": quant_get_expenses,
        "quant_get_income": quant_get_income,
        "quant_get_cashflow": quant_get_cashflow,
        "quant_get_budget_diagnostics": quant_get_budget_diagnostics,
        "quant_simulate_spending": quant_simulate_spending,
        "quant_analyze_drawdown": quant_analyze_drawdown,
        "quant_get_accounts": quant_get_accounts,
        "quant_account_snapshot": quant_account_snapshot,
        "quant_get_goals": quant_get_goals,
        "quant_eval_formula": quant_eval_formula,
    }
