"""Caller-authored Financial Mission commands.

Snapshot identity is intentionally absent. Ledger snapshot attachment is owned
by the server-side capture and invalidation paths, never by Chat or HTTP input.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.mission.contracts import (
    FinancialMissionAcceptanceClause,
    FinancialMissionOutcomeEvaluationPlan,
    UpdateFinancialMissionDefinition,
)


class FinancialMissionDefinitionChanges(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )

    objective: str | None = Field(default=None, min_length=1, max_length=4_000)
    acceptance_clauses: tuple[FinancialMissionAcceptanceClause, ...] | None = Field(
        default=None,
        min_length=1,
    )
    outcome_evaluation_plan: FinancialMissionOutcomeEvaluationPlan | None = None
    token_budget: int | None = Field(default=None, gt=0)
    clear_token_budget: bool = False
    deadline_at: datetime | None = None
    clear_deadline: bool = False

    @model_validator(mode="after")
    def validate_patch(self) -> FinancialMissionDefinitionChanges:
        if self.token_budget is not None and self.clear_token_budget:
            raise ValueError("token_budget and clear_token_budget are exclusive")
        if self.deadline_at is not None and self.clear_deadline:
            raise ValueError("deadline_at and clear_deadline are exclusive")
        if not any(
            (
                self.objective is not None,
                self.acceptance_clauses is not None,
                self.outcome_evaluation_plan is not None,
                self.token_budget is not None,
                self.clear_token_budget,
                self.deadline_at is not None,
                self.clear_deadline,
            )
        ):
            raise ValueError(
                "a Mission definition command must change at least one field"
            )
        if (self.acceptance_clauses is None) != (self.outcome_evaluation_plan is None):
            raise ValueError(
                "acceptance clauses and outcome evaluation plan must change together"
            )
        if self.acceptance_clauses is not None:
            validate_public_acceptance_contract(
                self.acceptance_clauses,
                self.outcome_evaluation_plan,
            )
        return self

    def to_domain(self) -> UpdateFinancialMissionDefinition:
        return UpdateFinancialMissionDefinition(**self.model_dump(mode="python"))


def validate_public_acceptance_contract(
    clauses: tuple[FinancialMissionAcceptanceClause, ...],
    plan: FinancialMissionOutcomeEvaluationPlan | None,
) -> None:
    """Require a complete, explicitly evaluable public acceptance contract."""

    if not clauses:
        raise ValueError("a Financial Mission requires at least one acceptance clause")
    clause_ids = [item.clause_id for item in clauses]
    if len(clause_ids) != len(set(clause_ids)):
        raise ValueError("acceptance clause ids must be unique")
    if plan is None or set(plan.clause_ids) != set(clause_ids):
        raise ValueError(
            "outcome evaluation plan must reference every acceptance clause"
        )


__all__ = [
    "FinancialMissionDefinitionChanges",
    "validate_public_acceptance_contract",
]
