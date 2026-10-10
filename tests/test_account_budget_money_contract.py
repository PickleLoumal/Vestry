from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import BudgetModel, CategoryModel, LedgerModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.presentation.routers.accounts import update_account
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
)
from vestry.presentation.schemas.budgets import BudgetPlanSaveRequest


def test_account_opening_balance_uses_decimal_and_iso_precision() -> None:
    assert LedgerAccountRepository._validated_opening_balance(
        account_type="liability",
        opening_balance=Decimal("1.234"),
        currency="KWD",
    ) == Decimal("-1.234")

    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        LedgerAccountRepository._validated_opening_balance(
            account_type="asset",
            opening_balance=Decimal("1.1"),
            currency="JPY",
        )

    with pytest.raises(ValidationError, match="JPY supports 0 minor units"):
        AccountCreateRequest.model_validate(
            {
                "name": "JPY card",
                "account_type": "credit_card",
                "currency_code": "JPY",
                "credit_card": {
                    "credit_limit": 1000.1,
                },
            }
        )

    with pytest.raises(ValidationError, match="KWD supports 3 minor units"):
        AccountCreateRequest.model_validate(
            {
                "name": "KWD card",
                "account_type": "credit_card",
                "currency_code": "KWD",
                "seed_statement": {
                    "statement_balance": 10.1234,
                    "minimum_due": 1.001,
                    "closing_date": "2026-07-01",
                    "due_date": "2026-07-20",
                },
            }
        )

    with pytest.raises(ValueError, match="exact decimal"):
        LedgerAccountRepository._validated_opening_balance(
            account_type="asset",
            opening_balance=1.0,  # type: ignore[arg-type]
            currency="JPY",
        )


@pytest.mark.asyncio
async def test_account_update_passes_currency_and_balance_as_decimal() -> None:
    captured: dict[str, object] = {}
    account_id = str(uuid.uuid4())

    class _Repo:
        async def get_account_by_id(self, requested_id: str):
            assert requested_id == account_id
            return {"id": account_id}

        async def update_account(self, **kwargs):
            captured.update(kwargs)
            return {
                "id": account_id,
                "name": "JPY wallet",
                "type": "asset",
                "currency_code": kwargs["currency_code"],
                "current_balance": 123,
                "include_net_worth": True,
                "card_network": "generic",
            }

    request = AccountUpdateRequest.model_validate(
        {"currency_code": "jpy", "opening_balance": 123}
    )
    response = await update_account(
        request=request,
        repo=_Repo(),
        account_id=account_id,
    )

    assert captured["currency_code"] == "JPY"
    assert captured["opening_balance"] == Decimal("123")
    assert isinstance(captured["opening_balance"], Decimal)
    assert response.account is not None
    response_payload = response.model_dump(mode="json")
    assert isinstance(response_payload["account"]["current_balance"], float)

    with pytest.raises(ValidationError, match="JPY supports 0 minor units"):
        AccountUpdateRequest.model_validate(
            {"currency_code": "JPY", "opening_balance": 123.1}
        )


@pytest.mark.asyncio
async def test_budget_plan_persists_exact_kwd_total_and_allocations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger_id = uuid.uuid4()
    category_id = uuid.uuid4()
    category = CategoryModel(
        id=category_id,
        ledger_id=ledger_id,
        name="Food",
        type="expense",
        is_budgetable=True,
    )

    class _Session:
        def __init__(self) -> None:
            self.added: list[BudgetModel] = []

        async def get(
            self, model, _key, *, with_for_update=False, populate_existing=False
        ):
            assert with_for_update and populate_existing
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id,
                    name="Primary",
                    reporting_currency="KWD",
                )
            return None

        async def execute(self, _statement):
            return None

        def add(self, row: BudgetModel) -> None:
            self.added.append(row)

        async def flush(self) -> None:
            return None

    session = _Session()

    @asynccontextmanager
    async def _session_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_budgetable_root_categories",
        AsyncMock(return_value=[category]),
    )
    monkeypatch.setattr(
        repo,
        "_resolve_plan_rows",
        AsyncMock(return_value=([], "template", "2026-08")),
    )
    monkeypatch.setattr(
        repo,
        "_build_plan_payload",
        AsyncMock(return_value={"month": "2026-08"}),
    )

    request = BudgetPlanSaveRequest.model_validate(
        {
            "scope": "from_month",
            "month": "2026-08",
            "total_amount": 10.123,
            "currency": "kwd",
            "allocations": [{"category_id": str(category_id), "amount": 4.001}],
            "tag_allocations": [{"tag": "Daily Expenses", "amount": 3.002}],
        }
    )
    await repo.save_plan(
        scope=request.scope,
        month=request.month,
        total_amount=request.total_amount,
        currency=request.currency,
        allocations=[row.model_dump() for row in request.allocations],
        tag_allocations=[row.model_dump() for row in request.tag_allocations],
    )

    assert [(row.scope_type, row.amount) for row in session.added] == [
        ("total", Decimal("10.123")),
        ("category", Decimal("4.001")),
        ("tag", Decimal("3.002")),
    ]


def test_budget_plan_rejects_jpy_fraction_and_float_repository_writes() -> None:
    with pytest.raises(ValidationError, match="JPY supports 0 minor units"):
        BudgetPlanSaveRequest.model_validate(
            {
                "scope": "this_month",
                "month": "2026-08",
                "total_amount": 100.1,
                "currency": "JPY",
            }
        )

    with pytest.raises(ValueError, match="exact decimal"):
        LedgerBudgetRepository._validated_write_amount(
            100.0,  # type: ignore[arg-type]
            currency="JPY",
            field="total_amount",
        )
