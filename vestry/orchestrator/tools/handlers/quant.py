"""Handlers for canonical Quant reads."""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.models import VALID_DEEP_SCAN_WINDOWS, DeepScanWindow
from vestry.orchestrator.tools.handlers.financial import (
    contractualize_financial_tool_result,
    resolve_financial_tool_context,
)

_PROVIDER_DEEP_SCAN_WINDOWS: dict[str, DeepScanWindow] = {
    str(window): window for window in VALID_DEEP_SCAN_WINDOWS
}


def _provider_deep_scan_window(value: object) -> DeepScanWindow:
    if type(value) is not str or value not in _PROVIDER_DEEP_SCAN_WINDOWS:
        supported = ", ".join(_PROVIDER_DEEP_SCAN_WINDOWS)
        raise ValueError(f"cash_flow_months must be one of {supported}")
    return _PROVIDER_DEEP_SCAN_WINDOWS[value]


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


def build_quant_handlers(quant_agent) -> dict[str, Any]:
    async def quant_deep_scan(arguments: dict[str, Any]) -> dict[str, Any]:
        tool_arguments = dict(arguments)
        if "cash_flow_months" in tool_arguments:
            tool_arguments["cash_flow_months"] = _provider_deep_scan_window(
                tool_arguments["cash_flow_months"]
            )
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=tool_arguments.get("as_of"),
        )
        result = await _quant_tools().quant_deep_scan_impl(
            agent=quant_agent,
            **tool_arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_deep_scan",
            arguments=tool_arguments,
            result=result,
            context=context,
        )

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
        )
        result = await _quant_tools().quant_get_balance_impl(
            agent=quant_agent,
            **arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_get_balance",
            arguments=arguments,
            result=result,
            context=context,
        )

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
        )
        result = await _quant_tools().quant_get_expenses_impl(
            agent=quant_agent,
            **arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_get_expenses",
            arguments=arguments,
            result=result,
            context=context,
        )

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
        )
        result = await _quant_tools().quant_get_income_impl(
            agent=quant_agent,
            **arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_get_income",
            arguments=arguments,
            result=result,
            context=context,
        )

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
        )
        result = await _quant_tools().quant_get_cashflow_impl(
            agent=quant_agent,
            **arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_get_cashflow",
            arguments=arguments,
            result=result,
            context=context,
        )

    async def quant_account_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
        )
        result = await _quant_tools().quant_account_snapshot_impl(
            agent=quant_agent,
            **arguments,
        )
        return contractualize_financial_tool_result(
            tool_name="quant_account_snapshot",
            arguments=arguments,
            result=result,
            context=context,
        )

    return {
        "quant_deep_scan": quant_deep_scan,
        "quant_get_balance": quant_get_balance,
        "quant_get_expenses": quant_get_expenses,
        "quant_get_income": quant_get_income,
        "quant_get_cashflow": quant_get_cashflow,
        "quant_account_snapshot": quant_account_snapshot,
    }
