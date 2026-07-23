"""Travel calculator handlers (per-domain factory)."""

from __future__ import annotations

from typing import Any

from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.orchestrator.tools.evidence import _attach_evidence


def _travel_tools():
    from vestry.agents.travel import tools

    return tools


def build_travel_handlers() -> dict[str, Any]:
    async def with_reporting_currency(arguments: dict[str, Any]) -> dict[str, Any]:
        reporting_currency = await LedgerRepository().get_reporting_currency()
        normalized = {**arguments, "currency": reporting_currency}
        scenarios = normalized.get("scenarios")
        if isinstance(scenarios, list):
            normalized["scenarios"] = [
                {**scenario, "currency": reporting_currency}
                if isinstance(scenario, dict)
                else scenario
                for scenario in scenarios
            ]
        return normalized

    async def travel_budget_builder(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _travel_tools().travel_budget_builder_impl(
            **(await with_reporting_currency(arguments))
        )
        return _attach_evidence("travel_budget_builder", result)

    async def travel_scenario_compare(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _travel_tools().travel_scenario_compare_impl(**arguments)
        return _attach_evidence("travel_scenario_compare", result)

    async def travel_budget_affordability_table(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await _travel_tools().travel_budget_affordability_table_impl(
            **(await with_reporting_currency(arguments))
        )
        return _attach_evidence("travel_budget_affordability_table", result)

    async def travel_recovery_plan(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _travel_tools().travel_recovery_plan_impl(
            **(await with_reporting_currency(arguments))
        )
        return _attach_evidence("travel_recovery_plan", result)

    return {
        "travel_budget_builder": travel_budget_builder,
        "travel_scenario_compare": travel_scenario_compare,
        "travel_budget_affordability_table": travel_budget_affordability_table,
        "travel_recovery_plan": travel_recovery_plan,
    }
