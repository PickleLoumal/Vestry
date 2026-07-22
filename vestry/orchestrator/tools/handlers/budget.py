"""Budget read handlers.

Budget reads are deliberately separate from approval-gated budget mutations.
The repository owns ledger resolution and calculations; this adapter owns the
chat-tool contract, evidence attachment, and compact model summary.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.application.services.budget_plan import BudgetPlanService
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.orchestrator.tools.evidence import _attach_evidence


def build_budget_handlers() -> dict[str, Any]:
    async def budget_get_plan(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        del session_id, actor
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
        result_model = await BudgetPlanService(LedgerBudgetRepository()).get_plan(
            month=month,
            as_of_date=as_of,
        )
        result = result_model.model_dump(mode="json")
        available = result.get("availability") == "available"
        result["summary_text"] = (
            "An effective ledger budget plan is available for the requested month."
            if available
            else "No effective ledger budget plan is available for the requested month."
        )
        return _attach_evidence("budget_get_plan", result)

    return {"budget_get_plan": budget_get_plan}
