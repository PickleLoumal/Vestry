"""Quant tool handlers (per-domain factory).

Closures moved verbatim from the former ``create_tool_registry``; only the
enclosing scope changed (the captured agent is now a factory parameter).
"""

from __future__ import annotations

from typing import Any

from vestry.orchestrator.tools.evidence import _attach_evidence


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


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
        return _attach_evidence("quant_deep_scan", result)

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_balance_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_get_balance", result)

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_expenses_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_get_expenses", result)

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_income_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_get_income", result)

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_cashflow_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_get_cashflow", result)

    async def quant_get_budget_diagnostics(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        result = await _quant_tools().quant_get_budget_diagnostics_impl(
            agent=quant_agent,
            **{**arguments, "as_of": raw_as_of},
        )
        return _attach_evidence("quant_get_budget_diagnostics", result)

    async def quant_simulate_spending(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_simulate_spending_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_simulate_spending", result)

    async def quant_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_analyze_drawdown_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("quant_analyze_drawdown", result)

    async def quant_get_accounts(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_accounts_impl(agent=quant_agent)
        return _attach_evidence("quant_get_accounts", result)

    async def quant_account_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_account_snapshot_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_account_snapshot", result)

    async def quant_get_goals(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_get_goals_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_get_goals", result)

    async def quant_eval_formula(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().quant_eval_formula_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence("quant_eval_formula", result)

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
