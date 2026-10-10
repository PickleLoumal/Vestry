from __future__ import annotations

from datetime import date
from unittest.mock import sentinel
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies import ledger as ledger_dependencies
from vestry.presentation.routers import accounts, budgets, categories, subscriptions


def _current_user(actor_id: UUID):
    async def _inner() -> CurrentUser:
        return CurrentUser(
            id=actor_id,
            username="alice",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    return _inner


def _app(actor_id: UUID) -> FastAPI:
    app = FastAPI()
    app.include_router(accounts.router, prefix="/accounts")
    app.include_router(budgets.router, prefix="/budgets")
    app.include_router(categories.router, prefix="/categories")
    app.include_router(subscriptions.router, prefix="/subscriptions")
    app.dependency_overrides[get_current_user] = _current_user(actor_id)
    app.dependency_overrides[ledger_dependencies.get_market_data_engine] = (
        lambda: sentinel.market_data_provider
    )
    return app


def test_accounts_route_constructs_actor_scoped_repo(monkeypatch) -> None:
    actor_id = uuid4()
    captured: dict[str, str | None] = {}

    class _Repo:
        def __init__(
            self, *, market_data_provider, owner_user_id: str | None = None
        ) -> None:
            assert market_data_provider is sentinel.market_data_provider
            captured["owner_user_id"] = owner_user_id

        async def list_accounts(
            self, account_type: str, *, archived: bool, include_balance_changes: bool
        ):
            assert account_type == "asset"
            assert archived is False
            assert include_balance_changes is True
            return []

    monkeypatch.setattr(ledger_dependencies, "LedgerAccountRepository", _Repo)

    response = TestClient(_app(actor_id)).get("/accounts/?account_type=asset")

    assert response.status_code == 200
    assert captured["owner_user_id"] == str(actor_id)


def test_budgets_route_constructs_actor_scoped_repo(monkeypatch) -> None:
    actor_id = uuid4()
    captured: dict[str, str | None] = {}

    class _Repo:
        def __init__(
            self, *, market_data_provider, owner_user_id: str | None = None
        ) -> None:
            assert market_data_provider is sentinel.market_data_provider
            captured["owner_user_id"] = owner_user_id

        async def list(self, *, period_type=None, scope_family=None):
            assert period_type is None
            assert scope_family is None
            return []

    monkeypatch.setattr(ledger_dependencies, "LedgerBudgetRepository", _Repo)

    response = TestClient(_app(actor_id)).get("/budgets")

    assert response.status_code == 200
    assert captured["owner_user_id"] == str(actor_id)


def test_categories_route_constructs_actor_scoped_repo(monkeypatch) -> None:
    actor_id = uuid4()
    captured: dict[str, str | None] = {}

    class _Repo:
        def __init__(self, *, owner_user_id: str | None = None) -> None:
            captured["owner_user_id"] = owner_user_id

        async def list_categories(self):
            return []

    monkeypatch.setattr(ledger_dependencies, "LedgerCategoryRepository", _Repo)

    response = TestClient(_app(actor_id)).get("/categories")

    assert response.status_code == 200
    assert captured["owner_user_id"] == str(actor_id)


@pytest.mark.parametrize("failure", ["database", "response_validation"])
def test_categories_list_does_not_expose_internal_failure(monkeypatch, failure) -> None:
    private_value = "private-category-diagnostic-7c82"

    class _Repo:
        def __init__(self, *, owner_user_id: str | None = None) -> None:
            pass

        async def list_categories(self):
            if failure == "database":
                raise OperationalError(
                    "SELECT * FROM categories WHERE ledger_id = :ledger_id",
                    {"ledger_id": private_value},
                    RuntimeError("database unavailable"),
                )
            return [{"name": private_value}]

    monkeypatch.setattr(ledger_dependencies, "LedgerCategoryRepository", _Repo)

    response = TestClient(_app(uuid4())).get("/categories")

    assert response.status_code == 502
    assert private_value not in response.text
    assert response.json() == {"detail": "Failed to fetch categories"}


def test_subscriptions_route_constructs_actor_scoped_repo(monkeypatch) -> None:
    actor_id = uuid4()
    captured: dict[str, str | None] = {}

    class _Repo:
        def __init__(
            self, *, market_data_provider, owner_user_id: str | None = None
        ) -> None:
            assert market_data_provider is sentinel.market_data_provider
            captured["owner_user_id"] = owner_user_id

        async def list(self, *, as_of: date, active_only: bool):
            assert as_of == date(2026, 10, 9)
            assert active_only is True
            return []

    monkeypatch.setattr(ledger_dependencies, "LedgerSubscriptionRepository", _Repo)

    response = TestClient(_app(actor_id)).get("/subscriptions?as_of=2026-10-09")

    assert response.status_code == 200
    assert captured["owner_user_id"] == str(actor_id)
