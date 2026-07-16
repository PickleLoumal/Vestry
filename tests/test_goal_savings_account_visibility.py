from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountResponse,
    AccountSubtype,
    AccountUpdateRequest,
)


def test_goal_savings_is_a_supported_account_subtype() -> None:
    assert TypeAdapter(AccountSubtype).validate_python("goal_savings") == "goal_savings"


@pytest.mark.parametrize(
    "factory",
    [
        lambda: AccountCreateRequest(name="Spoofed Goal", subtype="goal_savings"),
        lambda: AccountUpdateRequest(subtype="goal_savings"),
    ],
)
def test_goal_savings_subtype_is_not_user_writable(factory) -> None:
    with pytest.raises(ValidationError):
        factory()


def test_account_response_exposes_goal_system_ownership() -> None:
    response = AccountResponse.model_validate(
        {
            "id": str(uuid.uuid4()),
            "name": "Emergency fund savings",
            "type": "asset",
            "subtype": "goal_savings",
            "currency_code": "HKD",
            "current_balance": 5000.0,
            "include_net_worth": True,
            "is_system": True,
            "system_purpose": "goal_savings",
            "card_network": "generic",
        }
    )

    assert response.subtype == "goal_savings"
    assert response.is_system is True
    assert response.system_purpose == "goal_savings"


def test_account_payload_marks_virtual_goal_account_as_system_managed() -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Emergency fund savings",
        type="asset",
        subtype="goal_savings",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        card_network="generic",
        is_system=True,
        system_purpose="goal_savings",
    )

    payload = LedgerAccountRepository()._to_account_dict(account, 5000.0)

    assert payload["is_system"] is True
    assert payload["system_purpose"] == "goal_savings"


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
    assert "accounts.system_purpose = 'goal_savings'" in sql
    assert "goal_savings_profiles.active_binding IS true" in sql
    assert "goal_savings_profiles.funding_account_id = accounts.id" in sql
    assert "goal_savings_profiles.ledger_id = accounts.ledger_id" in sql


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
    assert "goal_savings_profiles" not in sql
    assert "system_purpose" not in sql.split("WHERE", maxsplit=1)[1]


@pytest.mark.asyncio
async def test_generic_account_pickers_request_real_accounts_only(monkeypatch) -> None:
    repo = LedgerAccountRepository()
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
