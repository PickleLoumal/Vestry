from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.account_visibility import (
    account_lifetime_visible_as_of,
    user_or_goal_funding_account_visible_as_of,
)
from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.services.account_balance_view import AccountBalanceView
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountResponse,
    AccountUpdateRequest,
)


def test_account_contract_has_no_subtype_field() -> None:
    assert "subtype" not in AccountCreateRequest.model_fields
    assert "subtype" not in AccountUpdateRequest.model_fields
    assert "subtype" not in AccountResponse.model_fields
    assert "account_type" in AccountUpdateRequest.model_fields
    assert "account_role" not in AccountUpdateRequest.model_fields


def test_account_response_exposes_goal_system_ownership() -> None:
    response = AccountResponse.model_validate(
        {
            "id": str(uuid.uuid4()),
            "name": "Emergency fund savings",
            "type": "asset",
            "currency_code": "HKD",
            "current_balance": 5000.0,
            "include_net_worth": True,
            "is_system": True,
            "system_purpose": "goal_funding",
            "managed_by_goal_id": "goal-1",
            "card_network": "generic",
        }
    )

    assert response.is_system is True
    assert response.system_purpose == "goal_funding"
    assert response.managed_by_goal_id == "goal-1"


def test_account_payload_marks_virtual_goal_account_as_system_managed() -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Emergency fund savings",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        card_network="generic",
        is_system=True,
        system_purpose="goal_funding",
    )

    payload = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._to_account_dict(
        account,
        AccountBalanceView(
            ledger_balance=Decimal("5000.00"),
            installment_outstanding_amount=Decimal("0"),
            current_balance=Decimal("5000.00"),
        ),
    )

    assert "subtype" not in payload
    assert payload["is_system"] is True
    assert payload["system_purpose"] == "goal_funding"
    assert payload["managed_by_goal_id"] is None


def test_visible_account_query_includes_only_active_goal_system_accounts() -> None:
    predicate = LedgerAccountRepository._account_visibility_predicate(
        include_goal_virtual=True
    )
    query = select(AccountModel).where(predicate)
    sql = str(
        query.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "accounts.is_system IS false" in sql
    assert "accounts.is_system IS true" in sql
    assert "accounts.system_purpose = 'goal_funding'" in sql
    assert "goal_funding_bindings.active_binding IS true" in sql
    assert "goal_funding_bindings.funding_account_id = accounts.id" in sql
    assert "goal_funding_bindings.ledger_id = accounts.ledger_id" in sql


def test_real_only_account_query_excludes_every_system_account() -> None:
    predicate = LedgerAccountRepository._account_visibility_predicate(
        include_goal_virtual=False
    )
    query = select(AccountModel).where(predicate)
    sql = str(
        query.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "accounts.is_system IS false" in sql
    assert "goal_funding_bindings" not in sql
    assert "system_purpose" not in sql.split("WHERE", maxsplit=1)[1]


def test_historical_visibility_includes_goal_account_before_its_archive_date() -> None:
    query = select(AccountModel).where(
        user_or_goal_funding_account_visible_as_of(date(2026, 8, 1))
    )
    sql = str(
        query.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "goal_funding_bindings.active_binding IS true" in sql
    assert "accounts.archived_at IS NOT NULL" in sql
    assert (
        "date(timezone('Asia/Hong_Kong', accounts.archived_at)) > '2026-08-01'" in sql
    )


def test_account_lifetime_uses_ledger_business_date() -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Goal savings",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        card_network="generic",
        is_system=True,
        system_purpose="goal_funding",
        created_at=datetime(2026, 8, 1, 16, 30, tzinfo=UTC),
    )

    assert account_lifetime_visible_as_of(account, as_of=date(2026, 8, 1)) is False

    account.created_at = datetime(2026, 7, 1, tzinfo=UTC)
    account.archived_at = datetime(2026, 8, 1, 16, 30, tzinfo=UTC)

    assert account_lifetime_visible_as_of(account, as_of=date(2026, 8, 1)) is True


@pytest.mark.parametrize("account_type", ["asset", "liability", "credit_card"])
def test_imported_user_account_is_visible_from_its_opening_business_date(
    account_type: str,
) -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Imported account",
        type=account_type,
        currency="HKD",
        opening_balance=Decimal("100"),
        opening_balance_as_of=date(2025, 11, 1),
        created_at=datetime(2026, 10, 6, tzinfo=UTC),
        is_system=False,
    )

    assert not account_lifetime_visible_as_of(account, as_of=date(2025, 10, 31))
    assert account_lifetime_visible_as_of(account, as_of=date(2025, 11, 1))
    assert account_lifetime_visible_as_of(account, as_of=date(2026, 7, 21))

    account.archived_at = datetime(2026, 8, 1, 16, 30, tzinfo=UTC)
    assert account_lifetime_visible_as_of(account, as_of=date(2026, 8, 1))
    assert not account_lifetime_visible_as_of(account, as_of=date(2026, 8, 2))
    assert not account_lifetime_visible_as_of(account, as_of=None)


@pytest.mark.parametrize("is_system", [False, True])
def test_opening_anchor_does_not_move_existing_account_creation_forward(
    is_system: bool,
) -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Existing account",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("100"),
        opening_balance_as_of=date(2026, 8, 1),
        created_at=datetime(2026, 7, 1, tzinfo=UTC),
        is_system=is_system,
        system_purpose="goal_funding" if is_system else None,
    )

    assert account_lifetime_visible_as_of(account, as_of=date(2026, 7, 1))


def test_backdated_anchor_cannot_create_goal_account_before_managed_lifecycle() -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Goal account",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("100"),
        opening_balance_as_of=date(2026, 7, 1),
        created_at=datetime(2026, 8, 1, 16, 30, tzinfo=UTC),
        is_system=True,
        system_purpose="goal_funding",
    )

    assert not account_lifetime_visible_as_of(account, as_of=date(2026, 8, 1))
    assert account_lifetime_visible_as_of(account, as_of=date(2026, 8, 2))


@pytest.mark.asyncio
async def test_generic_account_pickers_request_real_accounts_only(monkeypatch) -> None:
    repo = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    calls: list[tuple[str | None, bool]] = []

    async def fake_list_accounts(
        account_type: str | None = None,
        *,
        include_goal_virtual: bool = True,
    ) -> list[dict]:
        calls.append((account_type, include_goal_virtual))
        return [{"id": "real-account"}]

    monkeypatch.setattr(repo, "list_accounts", fake_list_accounts)

    picker_result = await repo.get_accounts_for_type("transfer")
    all_result = await repo.get_all_accounts()

    assert picker_result == {
        "source_accounts": [{"id": "real-account"}],
        "destination_accounts": [{"id": "real-account"}],
    }
    assert all_result == [{"id": "real-account"}]
    assert calls == [(None, False), (None, False)]
