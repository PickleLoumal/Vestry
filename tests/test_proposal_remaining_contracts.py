import os
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_goal_proposal_contract import _goal_row
from tests.test_ledger_proposal_approval_regressions import (
    _installment,
    _propose,
)
from tests.test_ledger_proposal_approval_regressions import (
    proposal_runtime as _proposal_runtime,
)
from vestry.application.services.ledger_commands import handlers as command_handlers
from vestry.application.services.ledger_commands import support
from vestry.application.services.ledger_commands.handlers import build_command_handlers

proposal_runtime = _proposal_runtime


@pytest.mark.parametrize("action", ["transition", "revise", "bind", "rebind", "unbind"])
async def test_frozen_goal_validation_does_not_repeat_live_preview(monkeypatch, action):
    unavailable = AsyncMock(side_effect=AssertionError("approval reread live preview"))
    monkeypatch.setattr(support.LedgerGoalRepository, "get_by_id", unavailable)
    monkeypatch.setattr(
        support.GoalFundingActionService, "preview_binding", unavailable
    )
    payload = {
        "goal_id": "goal-1",
        "idempotency_key": "proposal:goal:contract",
        "expected_state": {
            "definition_revision_id": "revision-1",
            "lifecycle_state": "draft",
            "funding_binding_revision": 3 if action in {"rebind", "unbind"} else None,
        },
    }
    if action == "transition":
        key = "transition_goal_lifecycle"
        payload.update(to_state="active", reason=None)
    elif action == "revise":
        key = "revise_goal_definition"
        definition = _goal_row()["definition"]
        payload["definition"] = {
            k: v
            for k, v in definition.items()
            if k not in {"id", "revision_number", "recorded_at", "metadata"}
        }
    else:
        key = f"{action}_goal_funding"
        payload["action"] = action
        if action != "unbind":
            payload.update(funding_mode="existing", existing_account_id="account-1")
        if action == "rebind":
            payload.update(
                funds_disposition="transfer",
                expected_funding_source_revision="source-1",
            )
    original = deepcopy(payload)
    normalized = await build_command_handlers(
        market_data_provider=PROVIDER
    ).payload_normalizers[key](payload)
    assert normalized["expected_state"] == original["expected_state"]
    assert normalized["idempotency_key"] == original["idempotency_key"]
    unavailable.assert_not_awaited()


@pytest.mark.parametrize("allocations", ["allocations", "tag_allocations"])
def test_budget_exactly_allocated_decimal_total_is_valid(allocations):
    key = "category_id" if allocations == "allocations" else "tag"
    normalized = support._normalize_budget_plan_snapshot(
        {
            "month": "2026-11",
            "total_amount": "0.30",
            "currency": "HKD",
            allocations: [
                {key: "first", "amount": "0.10"},
                {key: "second", "amount": "0.20"},
            ],
        }
    )
    assert normalized["total_amount"] == 0.30


@pytest.mark.parametrize("amount,currency", [("0.001", "HKD"), ("1.5", "JPY")])
def test_budget_proposal_cannot_round_away_invalid_money(amount, currency):
    with pytest.raises(ValueError):
        support._normalize_budget_plan_snapshot(
            {
                "month": "2026-11",
                "total_amount": amount,
                "currency": currency,
            }
        )


@pytest.mark.parametrize(
    "first_payment,total,next_due",
    [(None, 12, "2026-09-21"), ("2026-09-21", 12, "2026-10-21")],
)
async def test_installment_card_uses_post_creation_due_date(
    proposal_runtime, first_payment, total, next_due
):
    service, handlers, state = proposal_runtime
    group = await _propose(
        handlers,
        "installment.create",
        _installment(
            first_payment_date=first_payment,
            installments_total=total,
        ),
    )
    revision = group["items"][0]["current_revision"]
    assert revision["details"]["next_due_date"] == next_due
    assert revision["payload"]["next_due_date"] == "2026-09-21"
    await service.approve_all(group["group_id"], actor="owner")
    assert len(state.plans) == 1


async def test_subscription_approval_reads_only_cosmetic_metadata(monkeypatch):
    repository = SimpleNamespace(
        get_by_id=AsyncMock(side_effect=AssertionError("expanded full subscription")),
        metadata_for=AsyncMock(
            return_value={"subscription-1": {"name": "Old", "source_url": None}}
        ),
        update=AsyncMock(return_value={"id": "subscription-1"}),
    )
    monkeypatch.setattr(
        command_handlers, "LedgerSubscriptionRepository", lambda **_: repository
    )
    reference_check = AsyncMock(side_effect=AssertionError("repeated reference check"))
    monkeypatch.setattr(support, "_assert_account_exists", reference_check)
    monkeypatch.setattr(
        command_handlers,
        "resolve_subscription_icon",
        AsyncMock(
            return_value=SimpleNamespace(
                icon_source="none", icon_key=None, icon_url=None
            )
        ),
    )
    payload = {
        "subscription_id": "subscription-1",
        "expected_version": 7,
        "as_of": "2026-11-06",
        "patch": {"name": "New", "account_id": "account-1"},
    }
    await build_command_handlers(market_data_provider=PROVIDER).executors[
        "update_subscription"
    ](payload)
    repository.metadata_for.assert_awaited_once_with(["subscription-1"])
    repository.get_by_id.assert_not_awaited()
    reference_check.assert_not_awaited()
    assert repository.update.await_args.kwargs["expected_version"] == 7
    assert repository.update.await_args.kwargs["patch"]["account_id"] == "account-1"


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
@pytest.mark.parametrize("drift", [False, True])
async def test_goal_approval_uses_locked_state_without_live_prechecks(
    monkeypatch, drift
):
    from tests.support.vql_commands import command_harness
    from vestry.application.services.ledger_commands import service as commands
    from vestry.domain.goals import GoalCommandStateConflictError
    from vestry.ledger.db import close_ledger_engine
    from vestry.ledger.repositories.goal import LedgerGoalRepository
    from vestry.ledger.repositories.ledger import LedgerRepository
    from vestry.ledger.tenancy import ledger_owner_scope

    owner = "goal-locked-approval-" + uuid4().hex
    monkeypatch.setattr(commands.settings, "proposal_store_backend", "postgres")
    with ledger_owner_scope(owner):
        try:
            await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
            repo = LedgerGoalRepository(market_data_provider=PROVIDER)
            goal = await repo.create(
                {
                    "idempotency_key": "create-" + owner,
                    "definition": {
                        "title": "Frozen lifecycle",
                        "effective_from": "2026-11-06",
                        "factors": [],
                        "funding_plan": {"currency": "HKD", "target_amount": "1000"},
                    },
                }
            )
            service = commands.build_proposal_service(market_data_provider=PROVIDER)
            _, handlers = command_harness(service, market_data_provider=PROVIDER)
            result = await handlers["goal.transition"](
                {"goal_id": goal["id"], "to_state": "paused"},
                session_id=owner,
                actor=owner,
            )
            group = result["proposal_group"]
            if drift:
                await repo.transition_lifecycle(
                    goal["id"], to_state="paused", idempotency_key="outside-" + owner
                )
            read_projection = AsyncMock(
                side_effect=AssertionError("approval reread goal")
            )
            monkeypatch.setattr(LedgerGoalRepository, "get_by_id", read_projection)
            if drift:
                with pytest.raises(GoalCommandStateConflictError):
                    await service.approve_all(group["group_id"], actor=owner)
            else:
                approved = await service.approve_all(group["group_id"], actor=owner)
                assert approved.status == "approved"
                replay = await service.approve_all(group["group_id"], actor=owner)
                assert (
                    replay.items[0].execution_result
                    == approved.items[0].execution_result
                )
                assert (
                    replay.items[0].execution_result["goal"]["lifecycle_state"]
                    == "paused"
                )
            read_projection.assert_not_awaited()
        finally:
            await close_ledger_engine()
