from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    LedgerModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.schemas.accounts import AccountCreateRequest


async def _delete_test_ledger(ledger_id: uuid.UUID) -> None:
    async with session_scope() as session:
        await session.execute(
            delete(CreditCardStatementModel).where(
                CreditCardStatementModel.ledger_id == ledger_id
            )
        )
        await session.execute(
            delete(CreditCardProfileModel).where(
                CreditCardProfileModel.account_id.in_(
                    select(AccountModel.id).where(AccountModel.ledger_id == ledger_id)
                )
            )
        )
        await session.execute(
            delete(AccountModel).where(AccountModel.ledger_id == ledger_id)
        )
        await session.execute(delete(LedgerModel).where(LedgerModel.id == ledger_id))


@pytest.mark.asyncio
async def test_account_create_routes_seed_through_single_repository_call() -> None:
    from vestry.presentation.routers.accounts import create_account

    captured: dict[str, object] = {}

    class _Repo:
        async def create_account(self, **kwargs):
            captured.update(kwargs)
            return {
                "id": str(uuid.uuid4()),
                "name": kwargs["name"],
                "type": kwargs["account_type"],
                "currency_code": kwargs["currency_code"],
                "current_balance": -2000,
                "opening_balance_as_of": kwargs["opening_balance_as_of"],
                "account_role": kwargs["account_type"],
                "include_net_worth": kwargs["include_net_worth"],
                "notes": kwargs["notes"],
                "card_network": kwargs["card_network"],
                "card_last4": kwargs["card_last4"],
                "credit_card": None,
            }

    request = AccountCreateRequest(
        name="Atomic card",
        currency_code="HKD",
        account_type="credit_card",
        opening_balance=2000,
        credit_card={"statement_day": 16, "payment_due_day": 8},
        seed_statement={
            "statement_balance": 2000,
            "closing_date": "2026-05-16",
            "due_date": "2026-06-08",
            "minimum_due": 500,
        },
    )

    response = await create_account(request=request, repo=_Repo())

    assert response.success is True
    assert captured["seed_statement"] == {
        "statement_balance": 2000.0,
        "closing_date": date(2026, 5, 16),
        "due_date": date(2026, 6, 8),
        "minimum_due": 500.0,
    }


def test_ledger_business_date_is_hong_kong_calendar_date() -> None:
    from vestry.ledger.business_date import ledger_business_date

    assert ledger_business_date(datetime(2026, 7, 15, 16, 30, tzinfo=UTC)) == date(
        2026,
        7,
        16,
    )


def test_account_request_validates_dates_against_ledger_business_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    from vestry.presentation.schemas import accounts as account_schemas

    monkeypatch.setattr(
        account_schemas,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )

    accepted = AccountCreateRequest(
        name="Hong Kong today",
        currency_code="HKD",
        opening_balance=1,
        opening_balance_as_of=date(2026, 7, 16),
    )
    assert accepted.opening_balance_as_of == date(2026, 7, 16)

    with pytest.raises(ValidationError, match="cannot be in the future"):
        AccountCreateRequest(
            name="Hong Kong tomorrow",
            currency_code="HKD",
            opening_balance=1,
            opening_balance_as_of=date(2026, 7, 17),
        )


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL account integration.",
)
@pytest.mark.asyncio
async def test_credit_card_account_and_seed_statement_are_created_together() -> None:
    owner_user_id = f"account-creation-integration-{uuid.uuid4().hex[:12]}"
    ledger_id: uuid.UUID | None = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            account = await LedgerAccountRepository(
                ledger_id=str(ledger_id),
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).create_account(
                name="Atomic integration card",
                account_type="credit_card",
                currency_code="HKD",
                opening_balance=Decimal("2000.00"),
                business_date=date(2026, 7, 16),
                credit_card={"statement_day": 16, "payment_due_day": 8},
                seed_statement={
                    "statement_balance": Decimal("2000.00"),
                    "closing_date": date(2026, 5, 16),
                    "due_date": date(2026, 6, 8),
                    "minimum_due": Decimal("500.00"),
                },
            )

            statements = await CreditCardStatementRepository(
                ledger_id=str(ledger_id),
                owner_user_id=owner_user_id,
            ).list_statements(account["id"], as_of=date(2026, 7, 16))

            confirmed = next(row for row in statements if row["source"] == "confirmed")
            assert confirmed["statement_balance"] == 2000.0
            assert confirmed["minimum_payment_due"] == 500.0
            assert account["opening_balance_as_of"] == date(2026, 7, 16)
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)
            await close_ledger_engine()


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL account integration.",
)
@pytest.mark.asyncio
async def test_invalid_seed_statement_rolls_back_account_and_card_profile() -> None:
    owner_user_id = f"account-rollback-integration-{uuid.uuid4().hex[:12]}"
    ledger_id: uuid.UUID | None = None
    account_name = f"Rollback card {uuid.uuid4().hex[:8]}"

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            repo = LedgerAccountRepository(
                ledger_id=str(ledger_id),
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )

            with pytest.raises(ValueError, match="cannot exceed statement balance"):
                await repo.create_account(
                    name=account_name,
                    account_type="credit_card",
                    currency_code="HKD",
                    opening_balance=Decimal("1000.00"),
                    business_date=date(2026, 7, 16),
                    credit_card={"statement_day": 16, "payment_due_day": 8},
                    seed_statement={
                        "statement_balance": Decimal("1000.00"),
                        "closing_date": date(2026, 5, 16),
                        "due_date": date(2026, 6, 8),
                        "minimum_due": Decimal("1200.00"),
                    },
                )

            accounts = await repo.list_accounts(account_type="liability")
            assert all(account["name"] != account_name for account in accounts)
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)
            await close_ledger_engine()


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL account integration.",
)
@pytest.mark.asyncio
async def test_seed_statement_database_failure_rolls_back_account() -> None:
    owner_user_id = f"account-write-rollback-{uuid.uuid4().hex[:12]}"
    ledger_id: uuid.UUID | None = None
    account_name = f"Overflow rollback card {uuid.uuid4().hex[:8]}"

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            repo = LedgerAccountRepository(
                ledger_id=str(ledger_id),
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )

            with pytest.raises(DBAPIError):
                await repo.create_account(
                    name=account_name,
                    account_type="credit_card",
                    currency_code="HKD",
                    opening_balance=Decimal("1000.00"),
                    business_date=date(2026, 7, 16),
                    credit_card={"statement_day": 16, "payment_due_day": 8},
                    seed_statement={
                        "statement_balance": Decimal("1E20"),
                        "closing_date": date(2026, 5, 16),
                        "due_date": date(2026, 6, 8),
                        "minimum_due": Decimal("500.00"),
                    },
                )

            accounts = await repo.list_accounts(account_type="liability")
            assert all(account["name"] != account_name for account in accounts)
        finally:
            if ledger_id is not None:
                await _delete_test_ledger(ledger_id)
            await close_ledger_engine()
