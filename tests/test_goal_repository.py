from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.domain.goals import GoalCommandStateConflictError
from vestry.ledger.models import (
    AccountModel,
    GoalDefinitionRevisionModel,
    GoalFactorRuleModel,
    GoalFundingBindingModel,
    GoalFundingRuleModel,
    GoalLifecycleEventModel,
    GoalModel,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository


def _rows():
    ledger_id = uuid4()
    goal_id = uuid4()
    revision_id = uuid4()
    now = datetime(2026, 8, 7, tzinfo=UTC)
    goal = GoalModel(
        id=goal_id,
        ledger_id=ledger_id,
        lifecycle_state="active",
        current_definition_revision_id=revision_id,
        created_at=now,
        updated_at=now,
    )
    revision = GoalDefinitionRevisionModel(
        id=revision_id,
        goal_id=goal_id,
        ledger_id=ledger_id,
        revision_number=2,
        title="Emergency resilience",
        purpose="Maintain liquid coverage.",
        priority="medium",
        effective_from=date(2026, 8, 1),
        metadata_json={},
        recorded_at=now,
    )
    factor = GoalFactorRuleModel(
        id=uuid4(),
        definition_revision_id=revision_id,
        ledger_id=ledger_id,
        metric_key="liquidity_coverage_months",
        identity_key="liquidity_coverage_months:ledger:trailing_months:3",
        enabled=True,
        label="Liquidity coverage",
        unit="months",
        scope_json={"type": "ledger"},
        window_json={"kind": "trailing_months", "months": 3},
        presentation_role="primary",
        health_effect="required",
        direction="at_least",
        healthy_boundary=Decimal("6"),
        critical_boundary=Decimal("4"),
        position=0,
    )
    return ledger_id, goal, revision, factor


def test_goal_projection_exposes_revisioned_definition_without_legacy_status() -> None:
    _, goal, revision, factor = _rows()

    result = LedgerGoalRepository._to_dict(goal, revision, [factor])

    assert result["lifecycle_state"] == "active"
    assert result["allowed_lifecycle_targets"] == ["paused", "archived"]
    assert result["definition"]["revision_number"] == 2
    assert (
        result["definition"]["factors"][0]["metric_key"] == "liquidity_coverage_months"
    )
    assert result["assessment"] is None
    assert "status" not in result
    assert "primary_metric" not in result
    assert "guardrails" not in result


def test_goal_projection_excludes_funded_archive_from_ordinary_targets() -> None:
    _, goal, revision, factor = _rows()

    funded = LedgerGoalRepository._to_dict(
        goal,
        revision,
        [factor],
        funding={"binding_revision": 1},
    )

    assert funded["allowed_lifecycle_targets"] == ["paused"]


@pytest.mark.asyncio
async def test_funding_scope_serializes_business_date_before_fingerprinting(
    monkeypatch,
) -> None:
    ledger_id, goal, revision, _ = _rows()
    account = AccountModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Emergency fund",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("0"),
    )
    binding = GoalFundingBindingModel(
        goal_id=goal.id,
        ledger_id=ledger_id,
        funding_account_id=account.id,
        funding_mode="existing",
        currency="HKD",
        revision_number=1,
        active_binding=True,
    )
    funding_rule = GoalFundingRuleModel(
        definition_revision_id=revision.id,
        ledger_id=ledger_id,
        currency="HKD",
        target_amount=Decimal("10000"),
    )

    class QueryResult:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class Session:
        def __init__(self):
            self._results = iter(
                (
                    QueryResult([binding]),
                    QueryResult([account]),
                    QueryResult([]),
                    QueryResult([funding_rule]),
                )
            )

        async def execute(self, _query):
            return next(self._results)

    async def balances(**_kwargs):
        return {account.id: Decimal("2500")}

    business_date = date(2026, 8, 10)
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.compute_account_balances",
        balances,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.ledger_business_date",
        lambda: business_date,
    )

    result = await LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._funding_by_goal_id(Session(), ledger_id, [goal])

    funding = result[str(goal.id)]
    assert funding["as_of"] == business_date
    assert funding["scope_payload"]["as_of"] == business_date.isoformat()
    assert funding["scope_fingerprint"]


@pytest.mark.asyncio
async def test_lifecycle_transition_appends_an_event(monkeypatch) -> None:
    ledger_id, goal, _, _ = _rows()
    added: list[object] = []

    class Session:
        async def get(self, model, row_id, **_kwargs):
            if model is GoalModel:
                assert row_id == goal.id
                return goal
            if model is GoalFundingBindingModel:
                return None
            raise AssertionError(model)

        def add(self, row):
            added.append(row)

        async def flush(self):
            return None

    @asynccontextmanager
    async def fake_scope():
        yield Session()

    repo = LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.goal.session_scope", fake_scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_active_funding_binding",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        repo,
        "_begin_command",
        AsyncMock(return_value=(object(), None)),
    )
    monkeypatch.setattr(
        repo,
        "_complete_command",
        AsyncMock(side_effect=lambda **kwargs: kwargs["result"]),
    )
    monkeypatch.setattr(
        repo, "_project_goal", AsyncMock(return_value={"id": str(goal.id)})
    )

    result = await repo.transition_lifecycle(
        str(goal.id),
        to_state="paused",
        reason="Reviewing assumptions",
        idempotency_key="goal-transition-0001",
        expected_state={
            "definition_revision_id": str(goal.current_definition_revision_id),
            "lifecycle_state": "active",
            "funding_binding_revision": None,
        },
    )

    event = next(row for row in added if isinstance(row, GoalLifecycleEventModel))
    assert result == {"id": str(goal.id)}
    assert goal.lifecycle_state == "paused"
    assert (event.from_state, event.to_state) == ("active", "paused")
    assert event.reason == "Reviewing assumptions"


@pytest.mark.asyncio
async def test_funded_goal_must_use_atomic_archive_workflow(monkeypatch) -> None:
    ledger_id, goal, _, _ = _rows()

    class Session:
        async def get(self, model, _row_id, **_kwargs):
            if model is GoalModel:
                return goal
            if model is GoalFundingBindingModel:
                return object()
            raise AssertionError(model)

    @asynccontextmanager
    async def fake_scope():
        yield Session()

    repo = LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.goal.session_scope", fake_scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    binding = GoalFundingBindingModel(
        goal_id=goal.id,
        ledger_id=ledger_id,
        funding_account_id=uuid4(),
        funding_mode="existing",
        currency="HKD",
        revision_number=1,
        active_binding=True,
    )
    monkeypatch.setattr(
        repo,
        "_active_funding_binding",
        AsyncMock(return_value=binding),
    )
    monkeypatch.setattr(
        repo,
        "_begin_command",
        AsyncMock(return_value=(object(), None)),
    )

    with pytest.raises(ValueError, match="Invalid Goal lifecycle transition"):
        await repo.transition_lifecycle(
            str(goal.id),
            to_state="archived",
            idempotency_key="goal-transition-0002",
            expected_state={
                "definition_revision_id": str(goal.current_definition_revision_id),
                "lifecycle_state": "active",
                "funding_binding_revision": 1,
            },
        )


def test_expected_operational_state_fails_closed_on_revision_drift() -> None:
    _, goal, _, _ = _rows()

    with pytest.raises(GoalCommandStateConflictError, match="Goal changed"):
        LedgerGoalRepository._assert_expected_operational_state(
            goal=goal,
            binding=None,
            expected_state={
                "definition_revision_id": str(uuid4()),
                "lifecycle_state": "active",
                "funding_binding_revision": None,
            },
        )


def test_repository_has_revision_and_transition_commands_but_no_patch_api() -> None:
    assert hasattr(LedgerGoalRepository, "create_definition_revision")
    assert hasattr(LedgerGoalRepository, "transition_lifecycle")
    assert not hasattr(LedgerGoalRepository, "update")


@pytest.mark.asyncio
async def test_goal_transfer_replays_system_generated_fx_without_regenerating(
    monkeypatch,
) -> None:
    ledger_id, goal, _, _ = _rows()
    source_account_id = str(uuid4())
    destination_account_id = str(uuid4())

    class TransactionModule:
        def __init__(
            self,
            *,
            ledger_id: str,
            market_data_provider: object,
            owner_user_id: str | None = None,
        ) -> None:
            assert market_data_provider is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            assert ledger_id == str(goal.ledger_id)
            assert owner_user_id is None

        async def get_by_idempotency_key(self, *_args, **_kwargs):
            return {
                "transaction": {
                    "source_type": "goal",
                    "source_id": str(goal.id),
                    "account_id": source_account_id,
                    "counter_account_id": destination_account_id,
                    "amount": "100.00",
                    "settled_amount": "780.00",
                    "executed_fx_rate": "7.80",
                    "fx_fee_amount": None,
                    "fx_fee_currency": None,
                }
            }

    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.LedgerTransactionModule",
        TransactionModule,
    )

    result = await LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._replay_goal_transfer_if_exists(
        session=object(),
        ledger_id=ledger_id,
        idempotency_key="goal-system-fx-replay-0001",
        goal=goal,
        source_account_id=source_account_id,
        destination_account_id=destination_account_id,
        amount=Decimal("100.00"),
        payload={"amount": Decimal("100.00")},
    )

    assert result is not None
    assert result["idempotent_replay"] is True
    assert result["transaction"]["settled_amount"] == "780.00"
