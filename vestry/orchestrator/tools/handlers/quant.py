"""Handlers for normalized Quant tools."""

from __future__ import annotations

from typing import Any

from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.handlers.financial import (
    contractualize_financial_tool_result,
    resolve_financial_tool_context,
)


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


def build_quant_handlers(quant_agent) -> dict[str, Any]:
    async def quant_deep_scan(arguments: dict[str, Any]) -> dict[str, Any]:
        if "cash_flow_months" in arguments:
            arguments["cash_flow_months"] = int(arguments["cash_flow_months"])
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_deep_scan_impl(
            agent=quant_agent,
            **arguments,
        )
        result = contractualize_financial_tool_result(
            tool_name="quant_deep_scan",
            arguments=arguments,
            result=result,
            context=context,
        )
        return _attach_evidence("quant_deep_scan", result)

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_get_balance_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_balance",
            contractualize_financial_tool_result(
                tool_name="quant_get_balance",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_get_expenses_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_expenses",
            contractualize_financial_tool_result(
                tool_name="quant_get_expenses",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_get_income_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_income",
            contractualize_financial_tool_result(
                tool_name="quant_get_income",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_get_cashflow_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_get_cashflow",
            contractualize_financial_tool_result(
                tool_name="quant_get_cashflow",
                arguments=arguments,
                result=result,
                context=context,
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
        context = await resolve_financial_tool_context(
            quant_agent, as_of=raw_as_of
        )
        execution_arguments = {
            key: value for key, value in tool_arguments.items() if key != "detail"
        }
        result = await _quant_tools().quant_get_budget_diagnostics_impl(
            agent=quant_agent,
            **{**execution_arguments, "as_of": raw_as_of},
        )
        return _attach_evidence(
            "quant_get_budget_diagnostics",
            contractualize_financial_tool_result(
                tool_name="quant_get_budget_diagnostics",
                arguments=tool_arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_simulate_spending(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_simulate_spending_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_simulate_spending",
            contractualize_financial_tool_result(
                tool_name="quant_simulate_spending",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_analyze_drawdown_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_analyze_drawdown",
            contractualize_financial_tool_result(
                tool_name="quant_analyze_drawdown",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_account_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_account_snapshot_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_account_snapshot",
            contractualize_financial_tool_result(
                tool_name="quant_account_snapshot",
                arguments=arguments,
                result=result,
                context=context,
            ),
        )

    async def quant_eval_formula(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent, as_of=arguments.get("as_of")
        )
        result = await _quant_tools().quant_eval_formula_impl(
            agent=quant_agent, **arguments
        )
        return _attach_evidence(
            "quant_eval_formula",
            contractualize_financial_tool_result(
                tool_name="quant_eval_formula",
                arguments=arguments,
                result=result,
                context=context,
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
        "quant_account_snapshot": quant_account_snapshot,
        "quant_eval_formula": quant_eval_formula,
    }
