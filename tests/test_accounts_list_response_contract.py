from __future__ import annotations

from decimal import Decimal
from typing import Any, ClassVar

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.ledger import get_account_repository
from vestry.presentation.routers import accounts


def _app(repo: object) -> FastAPI:
    app = FastAPI()
    app.include_router(accounts.router, prefix="/accounts")
    app.dependency_overrides[get_account_repository] = lambda: repo

    async def current_user() -> CurrentUser:
        return CurrentUser(
            id="actor-accounts-list",
            username="tester",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    app.dependency_overrides[get_current_user] = current_user
    return app


def test_accounts_list_projects_decimal_balances_through_typed_response() -> None:
    class Repo:
        async def list_accounts(
            self,
            account_type: str,
            *,
            archived: bool = False,
            include_balance_changes: bool = False,
        ):
            assert account_type == "asset"
            assert archived is False
            assert include_balance_changes is True
            return [
                {
                    "id": "asset-1",
                    "name": "Cash",
                    "type": "asset",
                    "currency_code": "HKD",
                    "current_balance": Decimal("1250.25"),
                    "current_balance_reporting": Decimal("1250.25"),
                    "reporting_currency": "HKD",
                    "include_net_worth": True,
                    "is_liquid": True,
                    "debt_class": None,
                    "is_system": False,
                    "managed_by_goal_id": None,
                    "notes": None,
                    "card_network": "generic",
                    "card_last4": None,
                    "credit_card": {
                        "credit_limit": Decimal("50000.00"),
                        "planned_monthly_payment": Decimal("1000.00"),
                    },
                    "last_activity_date": None,
                    "purchase_count_90d": 8,
                }
            ]

    app = _app(Repo())
    response = TestClient(app).get("/accounts/?account_type=asset")

    assert response.status_code == 200
    assert response.json() == {
        "data": [
            {
                "id": "asset-1",
                "name": "Cash",
                "type": "asset",
                "currency_code": "HKD",
                "current_balance": 1250.25,
                "current_balance_reporting": 1250.25,
                "reporting_currency": "HKD",
                "opening_balance_as_of": None,
                "archived_at": None,
                "include_net_worth": True,
                "is_liquid": True,
                "debt_class": None,
                "is_system": False,
                "system_purpose": None,
                "managed_by_goal_id": None,
                "notes": None,
                "card_network": "generic",
                "card_last4": None,
                "credit_card": {
                    "issuer": None,
                    "credit_limit": 50000.0,
                    "statement_day": None,
                    "payment_due_day": None,
                    "default_funding_account_id": None,
                    "repayment_behavior": None,
                    "apr": None,
                    "closing_date": None,
                    "due_date": None,
                    "cycle_start_date": None,
                    "current_statement_date": None,
                    "current_payment_due_date": None,
                    "next_statement_due_date": None,
                    "planned_monthly_payment": 1000.0,
                    "installment_outstanding_amount": None,
                    "total_exposure_amount": None,
                    "available_credit": None,
                    "utilization_pct": None,
                    "next_statement_amount": None,
                    "next_statement_new_charges": None,
                    "next_statement_cycle_start": None,
                    "next_statement_previous_balance": None,
                    "next_statement_payments_credits": None,
                    "next_statement_balance": None,
                    "next_statement_settled_amount": None,
                    "next_statement_excluded_carry_amount": None,
                    "next_statement_balance_correction_amount": None,
                    "next_statement_cycle_end": None,
                },
                "last_activity_date": None,
                "balance_changes": None,
                "purchase_count_90d": 8,
            }
        ],
        "count": 1,
    }


def test_accounts_list_openapi_exposes_account_list_response() -> None:
    schema = _app(object()).openapi()
    response_schema = schema["paths"]["/accounts/"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]

    assert response_schema == {"$ref": "#/components/schemas/AccountListResponse"}


def test_account_liquidity_update_distinguishes_omission_false_and_rejects_null() -> (
    None
):
    from vestry.ledger.repositories.account import _UNSET

    class Repo:
        account: ClassVar[dict[str, Any]] = {
            "id": "asset-1",
            "name": "Cash",
            "type": "asset",
            "currency_code": "HKD",
            "current_balance": 100,
            "current_balance_reporting": 100,
            "reporting_currency": "HKD",
            "is_liquid": True,
        }

        async def get_account_by_id(self, account_id, *, archived=None):
            assert archived is None
            assert account_id == self.account["id"]
            return self.account

        async def update_account(self, **values):
            if values["is_liquid"] is not _UNSET:
                self.account["is_liquid"] = values["is_liquid"]
            return self.account

    client = TestClient(_app(Repo()))
    for payload, expected in [
        ({"name": "Time deposit"}, True),
        ({"is_liquid": False}, False),
        ({"name": "Unlocked savings"}, False),
        ({"is_liquid": True}, True),
    ]:
        response = client.put("/accounts/asset-1", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["account"]["is_liquid"] == expected
        assert client.get("/accounts/asset-1").json()["is_liquid"] == expected

    assert (
        client.put("/accounts/asset-1", json={"is_liquid": "invalid"}).status_code
        == 422
    )
    assert client.get("/accounts/asset-1").json()["is_liquid"] is True


@pytest.mark.parametrize("archived", [False, True])
def test_accounts_list_preserves_original_family_read_order(archived) -> None:
    calls = []

    class Repo:
        async def list_accounts(self, account_type=None, **options):
            calls.append((account_type, options))
            return [
                {
                    "id": identity,
                    "name": identity,
                    "type": kind,
                    "is_liquid": kind == "asset",
                    "currency_code": "HKD",
                    "current_balance": Decimal("1250.25"),
                    "current_balance_reporting": Decimal("1250.25"),
                    "reporting_currency": "HKD",
                }
                for identity, kind in [
                    ("card-first", "credit_card"),
                    ("asset-first", "asset"),
                    ("liability-second", "liability"),
                    ("asset-second", "asset"),
                    ("card-third", "credit_card"),
                ]
                if (kind == "asset") == (account_type == "asset")
            ]

    response = TestClient(_app(Repo())).get(
        f"/accounts/?archived={str(archived).lower()}"
    )
    assert response.status_code == 200, response.text
    assert calls == [
        (kind, {"archived": archived, "include_balance_changes": True})
        for kind in ["asset", "liability"]
    ]
    body = response.json()
    assert body["count"] == 5
    assert [row["id"] for row in body["data"]] == [
        "asset-first",
        "asset-second",
        "card-first",
        "liability-second",
        "card-third",
    ]
    assert all(row["current_balance"] == 1250.25 for row in body["data"])


def test_archive_state_is_a_typed_metadata_read_not_account_detail():
    from unittest.mock import AsyncMock

    repo = type("Repo", (), {})()
    repo.list_archived_account_ids = AsyncMock(
        return_value=["archived-a", "archived-b"]
    )
    response = TestClient(_app(repo)).get("/accounts/archive-state")
    assert response.status_code == 200
    assert response.json() == {"archived_account_ids": ["archived-a", "archived-b"]}
    repo.list_archived_account_ids.assert_awaited_once_with()


def test_account_identities_keep_goal_and_system_metadata_without_balance_reads():
    from unittest.mock import AsyncMock

    rows = [
        {
            "id": "goal-funding",
            "name": "Travel",
            "type": "asset",
            "currency_code": "HKD",
            "card_network": "visa",
            "card_last4": "1234",
            "is_system": True,
            "system_purpose": "goal_funding",
            "managed_by_goal_id": "goal",
        }
    ]
    repo = type("Repo", (), {})()
    repo.get_account_identities = AsyncMock(return_value=rows)
    app = _app(repo)
    response = TestClient(app).get("/accounts/identities")
    assert response.status_code == 200, response.text
    assert response.json() == {"data": rows, "count": 1}
    repo.get_account_identities.assert_awaited_once_with(include_goal_virtual=True)
    assert app.openapi()["paths"]["/accounts/identities"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AccountIdentitiesResponse"
    }


async def test_archive_identity_query_keeps_owner_and_visibility_with_one_read(
    monkeypatch,
):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from vestry.ledger.repositories import account as module

    identity = uuid4()
    owner = str(uuid4())
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(scalars=lambda: iter([identity]))
        )
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr(module, "session_scope", scope)
    repo = module.LedgerAccountRepository(
        owner_user_id=owner, market_data_provider=object()
    )
    assert await repo.list_archived_account_ids() == [str(identity)]
    session.execute.assert_awaited_once()
    statement = session.execute.call_args.args[0]
    compiled = statement.compile()
    assert owner in compiled.params.values()
    assert "owner_user_id" in str(compiled)
    assert "archived_at IS NOT NULL" in str(compiled)
    assert "current_balance" not in str(compiled)
