from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.repositories.goal import LedgerGoalRepository


@pytest.mark.asyncio
async def test_frozen_amount_uses_attribution_when_balance_is_excluded() -> None:
    goal = SimpleNamespace(id=uuid4())
    binding = SimpleNamespace(funding_mode="existing", include_account_balance=False)

    class Session:
        async def scalar(self, _query):
            return Decimal("0.00")

    current, attributed = await LedgerGoalRepository._goal_funding_amounts(
        session=Session(),
        goal=goal,
        binding=binding,
        funding_account_balance=Decimal("250000.00"),
    )

    assert current == Decimal("0.00")
    assert attributed == Decimal("0.00")


@pytest.mark.asyncio
async def test_frozen_funding_amount_uses_account_balance_when_included() -> None:
    goal = SimpleNamespace(id=uuid4())
    binding = SimpleNamespace(funding_mode="existing", include_account_balance=True)

    class Session:
        async def scalar(self, _query):
            return Decimal("1250.00")

    current, attributed = await LedgerGoalRepository._goal_funding_amounts(
        session=Session(),
        goal=goal,
        binding=binding,
        funding_account_balance=Decimal("250000.00"),
    )

    assert current == Decimal("250000.00")
    assert attributed == Decimal("1250.00")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("direction", "expected_source_balance"),
    (("contribution", "1000.00"), ("release", "0.00")),
)
async def test_transfer_quote_ignores_unattributed_account_balance(
    monkeypatch,
    direction: str,
    expected_source_balance: str,
) -> None:
    funding_account_id = uuid4()
    source_account_id = uuid4()
    goal = SimpleNamespace(
        id=uuid4(),
        current_definition_revision_id=uuid4(),
        lifecycle_state="active",
    )
    binding = SimpleNamespace(
        funding_mode="existing",
        include_account_balance=False,
        revision_number=1,
    )
    funding_account = SimpleNamespace(id=funding_account_id, currency="HKD")
    source_account = SimpleNamespace(id=source_account_id, currency="HKD")

    class Session:
        async def scalar(self, _query):
            return Decimal("0.00")

    async def balances(**_kwargs):
        return {
            funding_account_id: Decimal("250000.00"),
            source_account_id: Decimal("1000.00"),
        }

    async def rate(*_args, **_kwargs):
        return Decimal("1")

    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.compute_account_balances",
        balances,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.ledger_business_date",
        lambda: date(2026, 8, 25),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.goal.LedgerFxService.get_rate",
        rate,
    )

    await LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._assert_frozen_transfer_state(
        session=Session(),
        ledger_id=uuid4(),
        goal=goal,
        binding=binding,
        funding_account=funding_account,
        counterparty=source_account,
        direction=direction,
        payload={
            "_expected_goal_funding": {
                "expected_definition_revision_id": str(
                    goal.current_definition_revision_id
                ),
                "expected_lifecycle_state": "active",
                "expected_funding_account_id": str(funding_account_id),
                "expected_binding_revision": 1,
                "expected_funding_amount": "0.00",
                "expected_source_available_balance": expected_source_balance,
                "expected_source_currency": "HKD",
                "expected_destination_currency": "HKD",
                "expected_quote_date": "2026-08-25",
                "expected_system_fx_rate": "1",
            }
        },
    )


def test_goal_transfer_fee_is_one_complete_money_value() -> None:
    repo = LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    assert repo._validate_fx_fee_pair({}) == (Decimal("0"), None)
    assert repo._validate_fx_fee_pair(
        {"fx_fee_amount": "1.25", "fx_fee_currency": "hkd"}
    ) == (Decimal("1.25"), "HKD")
    with pytest.raises(ValueError, match="provided together"):
        repo._validate_fx_fee_pair({"fx_fee_amount": "1.25"})


def test_goal_transfer_fee_must_use_debited_currency() -> None:
    repo = LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    payload = {"fx_fee_amount": "1.25", "fx_fee_currency": "USD"}

    with pytest.raises(ValueError, match="Goal account currency"):
        repo._normalize_transfer_fee(
            payload,
            debit_currency="HKD",
            currency_error="FX fee must use the Goal account currency",
        )


def test_goal_transfer_fee_is_quantized_in_debited_currency() -> None:
    repo = LedgerGoalRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    payload = {"fx_fee_amount": "1.25", "fx_fee_currency": "HKD"}

    result = repo._normalize_transfer_fee(
        payload,
        debit_currency="HKD",
        currency_error="wrong currency",
    )

    assert result == Decimal("1.25")
    assert payload == {"fx_fee_amount": Decimal("1.25"), "fx_fee_currency": "HKD"}
