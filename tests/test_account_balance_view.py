from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.services.account_balance_view import compute_account_balance_views
from vestry.ledger.services.installment_exposure import InstallmentExposure


@pytest.mark.asyncio
async def test_balance_view_owns_installment_fx_and_effective_balance(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    card = SimpleNamespace(
        id=uuid4(),
        ledger_id=ledger_id,
        type="credit_card",
        currency="HKD",
    )
    asset = SimpleNamespace(
        id=uuid4(),
        ledger_id=ledger_id,
        type="asset",
        currency="HKD",
    )
    monkeypatch.setattr(
        "vestry.ledger.services.account_balance_view.compute_account_balances",
        AsyncMock(
            return_value={
                card.id: Decimal("-100.00"),
                asset.id: Decimal("50.00"),
            }
        ),
    )
    monkeypatch.setattr(
        "vestry.ledger.services.account_balance_view.load_active_installment_exposures",
        AsyncMock(
            return_value=[
                InstallmentExposure(
                    installment_id=uuid4(),
                    account_id=card.id,
                    currency="USD",
                    contractual_remaining_amount=Decimal("10.00"),
                    name="First",
                ),
                InstallmentExposure(
                    installment_id=uuid4(),
                    account_id=card.id,
                    currency="USD",
                    contractual_remaining_amount=Decimal("5.00"),
                    name="Second",
                ),
            ]
        ),
    )
    monkeypatch.setattr(
        "vestry.ledger.services.account_balance_view.ledger_business_date",
        lambda: date(2026, 8, 21),
    )
    fx = SimpleNamespace(get_rate=AsyncMock(return_value=Decimal("7.80")))

    views = await compute_account_balance_views(
        session=object(),
        accounts=[card, asset],
        fx_rate_resolver=fx,
        as_of=date(2026, 8, 21),
    )

    assert views[card.id].ledger_balance == Decimal("-100.00")
    assert views[card.id].installment_outstanding_amount == Decimal("117.00")
    assert views[card.id].current_balance == Decimal("-217.00")
    assert views[asset.id].installment_outstanding_amount == Decimal("0.00")
    assert views[asset.id].current_balance == Decimal("50.00")
    fx.get_rate.assert_awaited_once_with(
        "USD",
        "HKD",
        as_of=date(2026, 8, 21),
        session=ANY,
        ledger_id=ledger_id,
    )
