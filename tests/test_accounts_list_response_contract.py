from __future__ import annotations

from decimal import Decimal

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
                    "is_system": False,
                    "managed_by_goal_id": None,
                    "notes": None,
                    "card_network": "generic",
                    "card_last4": None,
                    "credit_card": {
                        "credit_limit": Decimal("50000.00"),
                        "minimum_payment_fixed_amount": Decimal("500.00"),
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
                    "autopay_mode": None,
                    "minimum_payment_rule": None,
                    "minimum_payment_fixed_amount": 500.0,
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
