from __future__ import annotations

from decimal import Decimal
from typing import Any, ClassVar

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
                    "account_role": "asset",
                    "include_net_worth": True,
                    "liquidity_class": "cash",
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
                "account_role": "asset",
                "include_net_worth": True,
                "liquidity_class": "cash",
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
                    "next_statement_paid_amount": None,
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
            "liquidity_class": "cash",
        }

        async def get_account_by_id(self, account_id):
            assert account_id == self.account["id"]
            return self.account

        async def update_account(self, **values):
            if values["liquidity_class"] is not _UNSET:
                self.account["liquidity_class"] = values["liquidity_class"]
            return self.account

    client = TestClient(_app(Repo()))
    for payload, expected in [
        ({"name": "Time deposit"}, "cash"),
        ({"liquidity_class": "restricted"}, "restricted"),
        ({"name": "Unlocked savings"}, "restricted"),
        ({"liquidity_class": "cash"}, "cash"),
    ]:
        response = client.put("/accounts/asset-1", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["account"]["liquidity_class"] == expected
        assert client.get("/accounts/asset-1").json()["liquidity_class"] == expected

    assert (
        client.put("/accounts/asset-1", json={"liquidity_class": "invalid"}).status_code
        == 422
    )
    assert client.get("/accounts/asset-1").json()["liquidity_class"] == "cash"
