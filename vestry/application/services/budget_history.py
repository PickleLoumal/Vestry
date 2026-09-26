"""Canonical complete-month budget-category history read."""

from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any, Literal, Protocol

from pydantic import Field, model_validator

from vestry.application.services.financial_tool_contract import (
    FinancialToolResultEnvelope,
    FiniteNumber,
    StrictFinancialModel,
)
from vestry.domain.financial_metrics import assert_finite_numbers
from vestry.domain.health import DataHealthReport


class BudgetCategoryHistoryCategory(StrictFinancialModel):
    category_id: str | None = None
    category: str
    monthly_amounts: dict[str, FiniteNumber]


class BudgetCategoryHistorySnapshot(StrictFinancialModel):
    as_of: str
    start_date: str
    end_date: str
    months: list[str]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    categories: list[BudgetCategoryHistoryCategory]
    source_transaction_count: int = Field(ge=0)


class BudgetCategoryHistoryResult(FinancialToolResultEnvelope):
    budget_history: BudgetCategoryHistorySnapshot

    @model_validator(mode="after")
    def validate_history_currency(self) -> BudgetCategoryHistoryResult:
        if self.budget_history.currency != self.reporting_currency:
            raise ValueError("budget history currency mismatch")
        return self


class BudgetCategoryHistoryMaterializedResult(BudgetCategoryHistoryResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["budget_history_read"]


class BudgetCategoryHistoryRepository(Protocol):
    async def get_budget_category_history(
        self,
        *,
        months: int,
        as_of: date,
    ) -> dict[str, Any]: ...


class BudgetCategoryHistoryService:
    """Read the ledger-owned raw history without deriving scenario statistics."""

    def __init__(self, repository: BudgetCategoryHistoryRepository) -> None:
        self._repository = repository

    async def read(
        self,
        *,
        months: int = 12,
        as_of: date,
    ) -> dict[str, Any]:
        history = await self._repository.get_budget_category_history(
            months=months,
            as_of=as_of,
        )
        reporting_currency = str(history.get("currency") or "").strip().upper()
        if len(reporting_currency) != 3 or not reporting_currency.isalpha():
            raise RuntimeError("budget history currency must be a three-letter code")
        source_transaction_count = int(history.get("source_transaction_count") or 0)
        health = (
            DataHealthReport.healthy(sources=["ledger_sql"])
            if source_transaction_count > 0
            else DataHealthReport.empty()
        )
        return {
            "budget_history": history,
            "health": dataclasses.asdict(health),
            "reporting_currency": reporting_currency,
            "summary_text": "Budget history retrieved from canonical ledger activity.",
        }


def budget_history_output_schema() -> dict[str, Any]:
    return BudgetCategoryHistoryResult.model_json_schema()


def budget_history_materialized_output_schema() -> dict[str, Any]:
    return BudgetCategoryHistoryMaterializedResult.model_json_schema()


def validate_budget_history_result(payload: Any) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    validated = BudgetCategoryHistoryResult.model_validate(payload)
    if validated.query_scope.tool_name != "budget_history_read":
        raise ValueError("budget history result tool identity mismatch")
    return validated.model_dump(mode="json", exclude_unset=True)


def validate_budget_history_materialized_result(payload: Any) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    validated = BudgetCategoryHistoryMaterializedResult.model_validate(payload)
    if (
        validated.query_scope.tool_name != "budget_history_read"
        or validated.tool_name != "budget_history_read"
    ):
        raise ValueError("budget history materialized result tool identity mismatch")
    return validated.model_dump(mode="json", exclude_unset=True)


__all__ = [
    "BudgetCategoryHistoryMaterializedResult",
    "BudgetCategoryHistoryResult",
    "BudgetCategoryHistoryService",
    "budget_history_materialized_output_schema",
    "budget_history_output_schema",
    "validate_budget_history_materialized_result",
    "validate_budget_history_result",
]
