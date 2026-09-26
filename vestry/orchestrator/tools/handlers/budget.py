"""Budget read handlers.

Budget reads are deliberately separate from approval-gated budget mutations.
The repository owns ledger resolution and calculations; this adapter returns
the normalized domain payload. ToolDef runtime owns evidence and model views.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.application.services.budget_history import BudgetCategoryHistoryService
from vestry.application.services.budget_plan import (
    BudgetPlanService,
    budget_plan_definition_from_read,
)
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.market.tools import MarketDataProvider
from vestry.orchestrator.tools.handlers.financial import (
    contractualize_financial_tool_result,
    make_actor_financial_repository,
    resolve_repository_financial_tool_context,
)


def build_budget_handlers(
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    def parse_scope(arguments: dict[str, Any]) -> tuple[str, date]:
        month = str(arguments.get("month") or "").strip()
        try:
            date.fromisoformat(f"{month}-01")
        except ValueError as exc:
            raise ValueError("month must use YYYY-MM") from exc

        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        try:
            as_of = date.fromisoformat(raw_as_of)
        except ValueError as exc:
            raise ValueError("as_of must use YYYY-MM-DD") from exc
        return month, as_of

    async def read_plan(arguments: dict[str, Any]):
        month, as_of = parse_scope(arguments)
        return await BudgetPlanService(
            LedgerBudgetRepository(market_data_provider=market_data_provider)
        ).get_plan(
            month=month,
            as_of_date=as_of,
        )

    def focus_values(arguments: dict[str, Any], key: str) -> list[str]:
        raw = arguments.get(key)
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError(f"{key} must be an array")
        values = [str(value).strip() for value in raw if str(value).strip()]
        if len(values) > 12:
            raise ValueError(f"{key} accepts at most 12 values")
        if len({value.casefold() for value in values}) != len(values):
            raise ValueError(f"{key} values must be unique")
        return values

    async def budget_get_plan(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        del session_id, actor
        result_model = budget_plan_definition_from_read(await read_plan(arguments))
        result = result_model.model_dump(mode="json")
        available = result.get("availability") == "available"
        result["summary_text"] = (
            "An effective ledger budget plan is available for the requested month."
            if available
            else "No effective ledger budget plan is available for the requested month."
        )
        return result

    async def budget_analyze_execution(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        del session_id, actor
        projection_focus = {
            "category_ids": focus_values(arguments, "focus_category_ids"),
            "category_names": focus_values(arguments, "focus_categories"),
            "tags": focus_values(arguments, "focus_tags"),
        }
        result = (await read_plan(arguments)).model_dump(mode="json")
        result["projection_focus"] = projection_focus
        available = result.get("availability") == "available"
        result["summary_text"] = (
            "Current-month budget execution was analyzed at the requested cut-off."
            if available
            else "No effective budget plan is available to analyze for this month."
        )
        return result

    async def budget_history_read(arguments: dict[str, Any]) -> dict[str, Any]:
        tool_arguments = dict(arguments)
        raw_as_of = str(tool_arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        months = int(tool_arguments.get("months", 12))
        tool_arguments["months"] = months
        repository = make_actor_financial_repository(
            market_data_provider=market_data_provider,
        )
        context = await resolve_repository_financial_tool_context(
            repository,
            as_of=raw_as_of,
            require_as_of=True,
        )
        result = await BudgetCategoryHistoryService(repository).read(
            months=months,
            as_of=date.fromisoformat(raw_as_of),
        )
        return contractualize_financial_tool_result(
            tool_name="budget_history_read",
            arguments=tool_arguments,
            result=result,
            context=context,
        )

    return {
        "budget_get_plan": budget_get_plan,
        "budget_analyze_execution": budget_analyze_execution,
        "budget_history_read": budget_history_read,
    }
