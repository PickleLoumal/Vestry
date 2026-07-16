"""Active goal summaries for chat prompt guardrails."""

from __future__ import annotations

from typing import Any

from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.prompts.fragments import ActiveGoalSummary
from vestry.orchestrator.runtime_context import get_runtime_user_id

_OPERATOR_SYMBOL = {
    "gte": ">=",
    "lte": "<=",
    "eq": "=",
}


class GoalPromptService:
    """Build compact active-goal summaries for the Strategist prompt."""

    def __init__(self, repository: Any | None = None) -> None:
        # An explicitly injected repository (tests) is reused as-is. When the
        # service is built as a process singleton, the repository must NOT be
        # frozen at construction time: ``LedgerRepositoryBase`` resolves the
        # ledger owner from the ambient tenancy ContextVar, which is unset
        # during app/DI startup. Reusing that frozen instance would resolve
        # every user's goals to the first-created ledger (cross-user leak).
        self._repository_override = repository
        self._default_repository = repository or LedgerGoalRepository()

    def _resolve_repository(self) -> Any:
        if self._repository_override is not None:
            return self._repository_override
        owner_user_id = get_runtime_user_id() or get_ledger_owner_user_id()
        if owner_user_id:
            return LedgerGoalRepository(owner_user_id=owner_user_id)
        return self._default_repository

    async def active_goal_summaries(self) -> tuple[ActiveGoalSummary, ...]:
        rows = await self._resolve_repository().list(active_only=True)
        return tuple(self._summary_from_row(row) for row in rows)

    @classmethod
    def _summary_from_row(cls, row: dict[str, Any]) -> ActiveGoalSummary:
        savings = row.get("savings") if row.get("kind") == "savings" else None
        guardrails = tuple(
            cls._metric_target_text(item)
            for item in row.get("guardrails") or []
            if isinstance(item, dict) and item.get("enabled", True) is True
        )
        return ActiveGoalSummary(
            title=str(row.get("title") or "Untitled goal"),
            priority=str(row.get("priority") or "standard"),
            scope=cls._scope_text(row),
            primary_metric=(
                cls._savings_target_text(savings)
                if isinstance(savings, dict)
                else cls._metric_target_text(row.get("primary_metric") or {})
            ),
            current_status=cls._current_status(row),
            guardrails=guardrails,
        )

    @staticmethod
    def _scope_text(row: dict[str, Any]) -> str:
        savings = row.get("savings")
        if isinstance(savings, dict):
            account = savings.get("funding_account")
            if isinstance(account, dict) and account.get("id"):
                return f"account:{account['id']}"
        scope_type = str(row.get("scope_type") or "ledger")
        scope_ref_id = row.get("scope_ref_id")
        scope_value = row.get("scope_value")
        if scope_ref_id:
            return f"{scope_type}:{scope_ref_id}"
        if scope_value:
            return f"{scope_type}:{scope_value}"
        return scope_type

    @staticmethod
    def _metric_target_text(metric: dict[str, Any]) -> str:
        metric_id = str(metric.get("metric_id") or "unknown_metric")
        operator = _OPERATOR_SYMBOL.get(str(metric.get("operator") or "gte"), ">=")
        target_value = metric.get("target_value")
        unit = str(metric.get("unit") or "").strip()
        text = f"{metric_id} {operator} {target_value}"
        if unit:
            text += f" {unit}"
        return text

    @staticmethod
    def _current_status(row: dict[str, Any]) -> str:
        savings = row.get("savings")
        if isinstance(savings, dict):
            if savings.get("funded") is True:
                return "funded"
            return "in_progress"
        latest = row.get("latest_snapshot")
        if isinstance(latest, dict):
            status = str(latest.get("status") or "").strip()
            if status:
                return status
        return "not_evaluated"

    @staticmethod
    def _savings_target_text(savings: dict[str, Any]) -> str:
        target = savings.get("target_amount")
        currency = str(
            (savings.get("funding_account") or {}).get("currency_code") or ""
        )
        if target is None:
            return f"savings_balance ({currency or 'account currency'})"
        return f"savings_balance >= {target} {currency}".strip()
