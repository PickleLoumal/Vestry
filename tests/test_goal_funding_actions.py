from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.goal_funding_actions import (
    GoalFundingActionService,
)
from vestry.domain.goals import GoalCommandStateConflictError


def _goal(
    *,
    currency: str = "HKD",
    funding_mode: str = "virtual",
    current_amount: str = "500.00",
    sources: list[dict[str, object]] | None = None,
) -> dict[str, Any]:
    return {
        "id": "goal-1",
        "lifecycle_state": "active",
        "definition": {
            "id": "definition-1",
            "title": "Emergency resilience",
            "funding_plan": {"currency": currency, "target_amount": "1000.00"},
        },
        "funding": {
            "binding_revision": 3,
            "funding_mode": funding_mode,
            "funding_account": {
                "id": "funding-account",
                "name": "Emergency resilience funds",
                "currency_code": currency,
                "current_balance": current_amount,
            },
            "current_amount": current_amount,
            "attributed_amount": current_amount,
            "source_revision": "funding-revision-1",
            "source_breakdown": list(sources or []),
        },
    }


def _account(
    account_id: str,
    *,
    currency: str,
    balance: str = "1000.00",
) -> dict[str, object]:
    return {
        "id": account_id,
        "name": account_id,
        "type": "asset",
        "is_system": False,
        "currency_code": currency,
        "current_balance": balance,
    }


class _Goals:
    def __init__(self, goal: dict[str, Any]) -> None:
        self.goal = goal
        self.owner: str | None = None
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.failure: Exception | None = None

    async def get_by_id(self, goal_id: str) -> dict[str, Any] | None:
        return self.goal if goal_id == self.goal["id"] else None

    async def active_funding_binding_owner(self, _account_id: str) -> str | None:
        return self.owner

    async def contribute(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._execute("contribute", goal_id, payload)

    async def release(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._execute("release", goal_id, payload)

    async def archive_funded_goal(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._execute("archive", goal_id, payload)

    async def _execute(
        self,
        action: str,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if self.failure is not None:
            raise self.failure
        self.calls.append((action, goal_id, payload))
        return {"goal": self.goal, "action": action}


class _Accounts:
    def __init__(self, *accounts: dict[str, object]) -> None:
        self.accounts = {str(account["id"]): account for account in accounts}

    async def get_account_by_id(self, account_id: str) -> dict[str, object] | None:
        return self.accounts.get(account_id)


class _Fx:
    def __init__(self, rate: str = "1") -> None:
        self.rate = Decimal(rate)
        self.calls: list[tuple[str, str, date]] = []

    async def get_rate(
        self,
        source: str,
        destination: str,
        *,
        as_of: date,
        **_kwargs: object,
    ) -> Decimal:
        self.calls.append((source, destination, as_of))
        return self.rate


@pytest.mark.asyncio
async def test_binding_actionability_has_one_typed_expected_state_owner() -> None:
    goals = _Goals(_goal(current_amount="0"))
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("account-1", currency="HKD")),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    preview = await service.preview_binding(
        goal_id="goal-1",
        action="rebind",
        funding_mode="existing",
        existing_account_id="account-1",
        funds_disposition="transfer",
    )

    assert preview.can_execute is True
    assert preview.selected_account_currency == "HKD"
    assert preview.expected_state.model_dump(mode="json") == {
        "definition_revision_id": "definition-1",
        "lifecycle_state": "active",
        "funding_binding_revision": 3,
    }


@pytest.mark.asyncio
async def test_binding_actionability_blocks_owned_account_and_nonzero_unbind() -> None:
    goals = _Goals(_goal())
    goals.owner = "goal-2"
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("account-1", currency="HKD")),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    rebind = await service.preview_binding(
        goal_id="goal-1",
        action="rebind",
        funding_mode="existing",
        existing_account_id="account-1",
        funds_disposition="return",
    )
    unbind = await service.preview_binding(goal_id="goal-1", action="unbind")

    assert rebind.can_execute is False
    assert any("another Goal" in blocker for blocker in rebind.blockers)
    assert unbind.can_execute is False
    assert any("before unbinding" in blocker for blocker in unbind.blockers)


@pytest.mark.asyncio
async def test_same_currency_transfer_freezes_decimal_identity_and_executes_once() -> (
    None
):
    goals = _Goals(_goal())
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("source", currency="HKD")),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    quote = await service.quote_transfer(
        goal_id="goal-1",
        direction="contribution",
        counterparty_account_id="source",
        amount=Decimal("100.00"),
        fx_fee_amount=Decimal("1.00"),
        fx_fee_currency="HKD",
        as_of=date(2026, 8, 7),
    )
    result = await service.execute_transfer(
        quote.write_payload,
        idempotency_key="goal-contribution-0001",
    )

    assert quote.preview.system_fx_rate == Decimal("1")
    assert quote.preview.settlement_source == "identity"
    assert result["action"] == "contribute"
    payload = goals.calls[0][2]
    assert payload["amount"] == Decimal("100.00")
    assert payload["_expected_goal_funding"]["expected_binding_revision"] == 3
    assert payload["_expected_goal_funding"]["expected_quote_date"] == date(2026, 8, 7)


@pytest.mark.asyncio
async def test_release_is_limited_to_goal_attributed_amount() -> None:
    goal = _goal(funding_mode="existing", current_amount="1000.00")
    goal["funding"]["attributed_amount"] = "125.00"
    service = GoalFundingActionService(
        goal_repository=_Goals(goal),
        account_repository=_Accounts(_account("destination", currency="HKD")),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    with pytest.raises(ValueError, match="Goal account balance"):
        await service.quote_transfer(
            goal_id="goal-1",
            direction="release",
            counterparty_account_id="destination",
            amount=Decimal("126.00"),
        )


@pytest.mark.asyncio
async def test_cross_currency_quote_distinguishes_system_and_user_settlement() -> None:
    goals = _Goals(_goal(currency="USD"))
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("source", currency="HKD")),
        fx_service=_Fx("0.1282"),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    system = await service.quote_transfer(
        goal_id="goal-1",
        direction="contribution",
        counterparty_account_id="source",
        amount=Decimal("100.00"),
        as_of=date(2026, 8, 7),
    )
    supplied = await service.quote_transfer(
        goal_id="goal-1",
        direction="contribution",
        counterparty_account_id="source",
        amount=Decimal("100.00"),
        settled_amount=Decimal("12.50"),
        executed_fx_rate=Decimal("0.125"),
        as_of=date(2026, 8, 7),
    )

    assert system.preview.estimated_settled_amount == Decimal("12.82")
    assert system.preview.requires_settlement_confirmation is True
    assert system.preview.settlement_source == "system_quote"
    assert supplied.preview.settled_amount == Decimal("12.50")
    assert supplied.preview.requires_settlement_confirmation is False
    assert supplied.preview.settlement_source == "user_settlement_override"
    assert supplied.write_payload.expected_system_fx_rate == Decimal("0.1282")


@pytest.mark.asyncio
async def test_transfer_rejects_fee_when_total_debit_exceeds_balance() -> None:
    service = GoalFundingActionService(
        goal_repository=_Goals(_goal()),
        account_repository=_Accounts(
            _account("source", currency="HKD", balance="100.00")
        ),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    with pytest.raises(ValueError, match="exceeds the source account balance"):
        await service.quote_transfer(
            goal_id="goal-1",
            direction="contribution",
            counterparty_account_id="source",
            amount=Decimal("100.00"),
            fx_fee_amount=Decimal("0.01"),
            fx_fee_currency="HKD",
        )


@pytest.mark.asyncio
async def test_virtual_archive_freezes_provenance_replacement_and_fx_override() -> None:
    goals = _Goals(
        _goal(
            currency="USD",
            current_amount="50.00",
            sources=[
                {
                    "source_id": "source-row-1",
                    "account_id": "source-account",
                    "account_name": "Operating cash",
                    "outstanding_amount": "50.00",
                }
            ],
        )
    )
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("destination", currency="HKD")),
        fx_service=_Fx("7.8"),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    actionability = await service.preview_archive(
        goal_id="goal-1",
        replacement_account_ids={"source-row-1": "destination"},
        fx_overrides={
            "source-row-1": {
                "settled_amount": Decimal("385.00"),
                "executed_fx_rate": Decimal("7.7"),
            }
        },
        as_of=date(2026, 8, 7),
    )

    assert actionability.preview.can_archive is True
    assert actionability.preview.return_legs[0].settlement_source == (
        "user_settlement_override"
    )
    assert (
        actionability.preview.return_legs[0].requires_settlement_confirmation is False
    )
    command = actionability.write_payload
    assert command is not None
    assert command.expected_source_outstanding_amounts == {
        "source-row-1": Decimal("50.00")
    }
    assert command.expected_replacement_currencies == {"source-row-1": "HKD"}
    assert command.expected_system_fx_rates == {"source-row-1": Decimal("7.8")}

    await service.execute_archive(command, idempotency_key="goal-archive-0001")
    frozen = goals.calls[0][2]["_expected_goal_funding"]
    assert frozen["expected_source_outstanding_amounts"] == {
        "source-row-1": Decimal("50.00")
    }


@pytest.mark.asyncio
async def test_existing_binding_archive_has_no_return_leg_or_fx_channel() -> None:
    service = GoalFundingActionService(
        goal_repository=_Goals(_goal(funding_mode="existing")),
        account_repository=_Accounts(),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    actionability = await service.preview_archive(
        goal_id="goal-1",
        replacement_account_ids={},
        as_of=date(2026, 8, 7),
    )

    assert actionability.preview.can_archive is True
    assert actionability.preview.return_legs == []
    assert actionability.write_payload is not None
    assert actionability.write_payload.expected_system_fx_rates == {}


@pytest.mark.asyncio
async def test_execute_propagates_atomic_stale_state_conflict_without_requoting() -> (
    None
):
    goals = _Goals(_goal())
    service = GoalFundingActionService(
        goal_repository=goals,
        account_repository=_Accounts(_account("source", currency="HKD")),
        fx_service=_Fx(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    quote = await service.quote_transfer(
        goal_id="goal-1",
        direction="contribution",
        counterparty_account_id="source",
        amount=Decimal("10.00"),
        as_of=date(2026, 8, 7),
    )
    goals.failure = GoalCommandStateConflictError("funding balance changed")

    with pytest.raises(GoalCommandStateConflictError, match="balance changed"):
        await service.execute_transfer(
            quote.write_payload,
            idempotency_key="goal-contribution-0002",
        )
