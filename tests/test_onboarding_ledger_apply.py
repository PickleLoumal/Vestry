from __future__ import annotations

from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import ClassVar

import pytest

from vestry.onboarding.ledger_apply import (
    LedgerOnboardingCompletionApplier,
    LedgerOnboardingStageApplier,
)
from vestry.onboarding.models import OnboardingStep

PROFILE_PAYLOAD = {
    "preferences": {
        "language": "zh-HK",
        "tone": "balanced",
        "explanation_depth": "brief",
        "risk_posture": "balanced",
    },
    "goals": [
        {
            "idempotency_key": "onboarding-goal:goal-1",
            "definition": {
                "title": "Emergency fund",
                "purpose": "Maintain liquid coverage.",
                "importance": "standard",
                "effective_from": "2026-08-07",
                "factors": [
                    {
                        "metric_key": "liquidity_coverage_months",
                        "scope": {"type": "ledger"},
                        "window": {"kind": "trailing_months", "months": 3},
                        "presentation_role": "primary",
                        "health_effect": "required",
                        "direction": "at_least",
                        "healthy_boundary": "6",
                        "critical_boundary": "4",
                    }
                ],
            },
        }
    ],
}


class _GoalRepository:
    def __init__(self, *, fail_create: bool = False) -> None:
        self.fail_on_create = 1 if fail_create else None
        self.create_calls = 0
        self.rows: list[dict] = []
        self.transitions: list[tuple[str, str, str | None]] = []
        self.receipts: dict[str, dict] = {}

    async def list(self, *, lifecycle_states=None):
        _ = lifecycle_states
        return list(self.rows)

    async def create(self, payload):
        self.create_calls += 1
        key = payload["idempotency_key"]
        if key in self.receipts:
            replay = deepcopy(self.receipts[key])
            replay["_command_receipt"]["replayed"] = True
            return replay
        if self.create_calls == self.fail_on_create:
            raise RuntimeError("goal store failed")
        row = {
            "id": f"goal-entity-{self.create_calls}",
            "lifecycle_state": "draft",
            "definition": {
                "id": f"goal-definition-{self.create_calls}",
                **payload["definition"],
            },
            "funding": None,
        }
        self.rows.append(row)
        result = {
            **deepcopy(row),
            "_command_receipt": {"replayed": False},
        }
        self.receipts[key] = deepcopy(result)
        return result

    async def transition_lifecycle(
        self,
        goal_id,
        *,
        to_state,
        reason=None,
        idempotency_key,
        expected_state,
    ):
        if idempotency_key in self.receipts:
            replay = deepcopy(self.receipts[idempotency_key])
            replay["_command_receipt"]["replayed"] = True
            return replay
        self.transitions.append((goal_id, to_state, reason))
        for row in self.rows:
            if row["id"] == goal_id:
                assert expected_state == {
                    "definition_revision_id": row["definition"]["id"],
                    "lifecycle_state": row["lifecycle_state"],
                    "funding_binding_revision": None,
                }
                row["lifecycle_state"] = to_state
                result = {
                    **deepcopy(row),
                    "_command_receipt": {"replayed": False},
                }
                self.receipts[idempotency_key] = deepcopy(result)
                return result
        return None


async def test_profile_confirmation_works_without_curated_memory() -> None:
    goals = _GoalRepository()
    applier = LedgerOnboardingStageApplier(
        curated_memory=None,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=PROFILE_PAYLOAD,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert created == ["goal-entity-1"]
    assert goals.rows[0]["lifecycle_state"] == "active"
    assert goals.transitions == [
        ("goal-entity-1", "active", "Onboarding Goal confirmed")
    ]


async def test_profile_goal_failure_compensates_new_curated_memory() -> None:
    goals = _GoalRepository(fail_create=True)

    class _Curated:
        deleted: ClassVar[list[dict]] = []

        async def list_for_user(self, **_kwargs):
            return []

        async def write(self, **_kwargs):
            return SimpleNamespace(
                id="00000000-0000-0000-0000-000000000001",
                source_session_id=_kwargs["source_session_id"],
            )

        async def delete(self, **kwargs):
            self.deleted.append(kwargs)
            return True

    curated = _Curated()
    applier = LedgerOnboardingStageApplier(
        curated_memory=curated,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    with pytest.raises(RuntimeError, match="goal store failed"):
        await applier.apply(
            owner_user_id="owner-1",
            step=OnboardingStep.PROFILE_GOALS,
            draft=PROFILE_PAYLOAD,
            idempotency_key="onboarding:owner-1:profile_goals:1",
        )

    assert curated.deleted == []


async def test_profile_confirmation_degrades_when_curated_projection_is_down() -> None:
    goals = _GoalRepository()

    class _Curated:
        async def list_for_user(self, **_kwargs):
            raise RuntimeError("curated store is down")

    applier = LedgerOnboardingStageApplier(
        curated_memory=_Curated(),
        goal_repository_factory=lambda **_kwargs: goals,
    )

    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=PROFILE_PAYLOAD,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert created == ["goal-entity-1"]


async def test_profile_retry_resumes_exact_goal_commands_without_recreation() -> None:
    goals = _GoalRepository()
    goals.fail_on_create = 2
    payload = {
        **PROFILE_PAYLOAD,
        "goals": [
            PROFILE_PAYLOAD["goals"][0],
            {
                **PROFILE_PAYLOAD["goals"][0],
                "idempotency_key": "onboarding-goal:goal-2",
                "definition": {
                    **PROFILE_PAYLOAD["goals"][0]["definition"],
                    "title": "Home deposit",
                },
            },
        ],
    }
    applier = LedgerOnboardingStageApplier(
        curated_memory=None,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    with pytest.raises(RuntimeError, match="goal store failed"):
        await applier.apply(
            owner_user_id="owner-1",
            step=OnboardingStep.PROFILE_GOALS,
            draft=payload,
            idempotency_key="onboarding:owner-1:profile_goals:1",
        )

    assert goals.rows[0]["lifecycle_state"] == "active"
    goals.fail_on_create = None
    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=payload,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert goals.rows[0]["lifecycle_state"] == "active"
    assert len(goals.rows) == 2
    assert created == ["goal-entity-1", "goal-entity-4"]


def test_existing_account_must_match_every_confirmed_field() -> None:
    existing = {
        "name": "Daily account",
        "type": "asset",
        "currency_code": "HKD",
        "current_balance": 1000.0,
        "include_net_worth": True,
        "notes": "Salary account",
        "card_network": "generic",
        "card_last4": None,
        "credit_card": None,
    }
    expected = {
        "name": "Daily account",
        "account_type": "asset",
        "currency_code": "HKD",
        "opening_balance": 1000.0,
        "include_net_worth": True,
        "notes": "Different notes",
        "card_network": "generic",
        "card_last4": None,
        "credit_card": None,
    }

    with pytest.raises(ValueError, match="conflicts on notes"):
        LedgerOnboardingStageApplier._assert_account_matches(existing, expected)


async def test_completion_rejects_conflicting_existing_cash_account() -> None:
    class _LedgerRepository:
        async def ensure_primary_ledger(self):
            return "ledger-1"

        async def update_ledger(self, _ledger_id, **_kwargs):
            return {"id": "ledger-1"}

    class _AccountRepository:
        create_calls = 0

        async def get_all_accounts(self):
            return [
                {
                    "id": "existing-1",
                    "name": "Daily account",
                    "type": "liability",
                    "currency_code": "HKD",
                    "current_balance": -1000.0,
                    "include_net_worth": True,
                    "notes": None,
                    "card_network": "visa",
                    "card_last4": "1234",
                    "credit_card": {},
                }
            ]

        async def create_account(self, **_kwargs):
            self.create_calls += 1
            raise AssertionError("a same-name account must not be replaced")

    accounts = _AccountRepository()
    applier = LedgerOnboardingCompletionApplier(
        ledger_repository_factory=lambda **_kwargs: _LedgerRepository(),
        account_repository_factory=lambda **_kwargs: accounts,
    )

    with pytest.raises(ValueError, match="conflicts on type"):
        await applier._apply_accounts(
            owner_user_id="owner-1",
            baseline={"reporting_currency": "HKD"},
            draft={
                "cash_accounts": [
                    {
                        "draft_id": "cash-1",
                        "name": "Daily account",
                        "currency_code": "HKD",
                        "balance": 1000,
                        "balance_as_of": "2026-07-15",
                    }
                ],
                "credit_cards": [],
                "installments": [],
            },
        )

    assert accounts.create_calls == 0


async def test_completion_creates_cash_account_without_balance_date() -> None:
    class _LedgerRepository:
        async def ensure_primary_ledger(self):
            return "ledger-1"

        async def update_ledger(self, _ledger_id, **_kwargs):
            return {"id": "ledger-1"}

    class _AccountRepository:
        create_kwargs: dict | None = None

        async def get_all_accounts(self):
            return []

        async def create_account(self, **kwargs):
            self.create_kwargs = kwargs
            return {"id": "cash-account-1", **kwargs}

    accounts = _AccountRepository()
    applier = LedgerOnboardingCompletionApplier(
        ledger_repository_factory=lambda **_kwargs: _LedgerRepository(),
        account_repository_factory=lambda **_kwargs: accounts,
    )

    result = await applier._apply_accounts(
        owner_user_id="owner-1",
        baseline={"reporting_currency": "HKD"},
        draft={
            "cash_accounts": [
                {
                    "draft_id": "cash-1",
                    "name": "Daily account",
                    "currency_code": "HKD",
                    "balance": 1000,
                }
            ],
            "credit_cards": [],
            "installments": [],
        },
    )

    assert result == {"cash-1": "cash-account-1"}
    assert accounts.create_kwargs is not None
    assert accounts.create_kwargs["opening_balance_as_of"] is None


def test_completion_account_match_allows_balance_changed_by_installments() -> None:
    existing = {
        "name": "Travel card",
        "type": "liability",
        "currency_code": "HKD",
        "current_balance": -20000.0,
        "include_net_worth": True,
        "notes": None,
        "card_network": "visa",
        "card_last4": "1234",
        "credit_card": {
            "credit_limit": 50000.0,
            "statement_day": 15,
            "payment_due_day": 28,
            "repayment_behavior": "full",
            "apr": None,
            "planned_monthly_payment": None,
            "default_funding_account_id": None,
        },
    }
    expected = {
        "name": "Travel card",
        "account_type": "liability",
        "currency_code": "HKD",
        "opening_balance": -19000.0,
        "include_net_worth": True,
        "notes": None,
        "card_network": "visa",
        "card_last4": "1234",
        "credit_card": existing["credit_card"],
    }

    LedgerOnboardingStageApplier._assert_account_matches(
        existing,
        expected,
        compare_balance=False,
    )


async def test_completion_preserves_installment_contract_and_schedule_anchor() -> None:
    class _InstallmentRepository:
        create_kwargs: dict | None = None

        async def create(self, **kwargs):
            self.create_kwargs = kwargs
            return {"id": "installment-1", **kwargs}

    installments = _InstallmentRepository()
    applier = LedgerOnboardingCompletionApplier(
        installment_repository_factory=lambda **_kwargs: installments,
    )

    created = await applier._apply_installments(
        owner_user_id="owner-1",
        draft={
            "credit_cards": [
                {"draft_id": "card-1", "currency_code": "KWD"},
            ],
            "installments": [
                {
                    "draft_id": "installment-draft-1",
                    "credit_card_draft_id": "card-1",
                    "name": "Laptop",
                    "amount_basis": "principal_total",
                    "amount": 300,
                    "fee_basis": "total",
                    "fee_amount": 9.9,
                    "installments_total": 3,
                    "installments_paid": 1,
                    "start_date": "2026-01-31",
                    "next_due_date": "2026-02-28",
                }
            ],
        },
        account_by_draft={"card-1": "account-1"},
        idempotency_key="onboarding:owner-1:complete:1",
    )

    assert created == ["installment-1"]
    assert installments.create_kwargs is not None
    assert installments.create_kwargs["contract"].total_amount == Decimal("309.900")
    assert installments.create_kwargs["contract"].original_amount == Decimal("300.000")
    assert installments.create_kwargs["contract"].fee_total == Decimal("9.900")
    assert installments.create_kwargs["currency"] == "KWD"
    assert installments.create_kwargs["start_date"] == date(2026, 1, 31)
    assert installments.create_kwargs["next_due_date"] == date(2026, 2, 28)
