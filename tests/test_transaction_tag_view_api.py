from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import transactions


def _transactions_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    return app


def _patch_list_amounts_base(monkeypatch) -> None:
    """List handler always converts amounts via analytics; stub to avoid DB."""

    async def _convert(_self, rows):
        return [t[0] for t in rows]

    monkeypatch.setattr(
        LedgerAnalyticsRepository,
        "convert_projection_amounts_to_base",
        _convert,
    )

    class _LedgerContext:
        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(transactions, "_get_ledger_repo", lambda: _LedgerContext())


def _sample_transaction(*, tag: str = "日常开支") -> Transaction:
    return Transaction(
        id="tx-1",
        amount=Decimal("57.00"),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=date(2026, 2, 13),
        description="早餐",
        journal_entry_id="journal-tx-1",
        entry_kind="expense",
        category="餐饮",
        source_account="汇丰One(3197)",
        tags=[tag],
    )


def test_transactions_list_passes_tag_filter_to_page_repo(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_page(
            self,
            page: int,
            limit: int = 50,
            tag: str | list[str] | None = None,
            category_id: str | list[str] | None = None,
            include_descendants: bool = True,
            tag_operator: str = "any",
            category_operator: str = "any",
        ):
            _ = category_id, include_descendants, category_operator
            self.calls.append(("page", page, limit, tag, tag_operator))
            return [_sample_transaction(tag=(tag or ["Daily Expenses"])[0])], 1

        async def get_by_date_range(self, *_args, **_kwargs):
            raise AssertionError("date-range path should not be used in this test")

        async def get_reporting_currency(self) -> str:
            return "HKD"

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    _patch_list_amounts_base(monkeypatch)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list?page=1&limit=10&tag=Daily%20Expenses",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("page", 1, 10, ["Daily Expenses"], "any")]
    body = response.json()
    assert body["transactions"][0]["tags"] == ["Daily Expenses"]


def test_transactions_list_paginates_date_and_tag_filters_in_repository(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_by_date_range(self, *_args, **_kwargs):
            raise AssertionError("must not load the whole period before pagination")

        async def get_page(
            self,
            page: int,
            limit: int,
            start_date: date,
            end_date: date,
            tag: str | list[str] | None = None,
            category_id: str | list[str] | None = None,
            include_descendants: bool = True,
            tag_operator: str = "any",
            category_operator: str = "any",
        ):
            self.calls.append(
                (
                    "page",
                    page,
                    limit,
                    start_date,
                    end_date,
                    tag,
                    category_id,
                    include_descendants,
                    tag_operator,
                    category_operator,
                )
            )
            return [_sample_transaction(tag=(tag or ["Fixed Expenses"])[0])], 73

        async def get_reporting_currency(self) -> str:
            return "HKD"

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    _patch_list_amounts_base(monkeypatch)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list?page=2&limit=20&start_date=2026-02-01&end_date=2026-02-28"
        "&tag=Fixed%20Expenses&tag=Daily%20Expenses"
        "&tag=all&category_id=cat-food&category_id=cat-travel"
        "&tag_operator=not&category_operator=not",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [
        (
            "page",
            2,
            20,
            date(2026, 2, 1),
            date(2026, 2, 28),
            ["Fixed Expenses", "Daily Expenses"],
            ["cat-food", "cat-travel"],
            True,
            "not",
            "not",
        )
    ]

    assert response.json()["total"] == 73
    assert len(response.json()["transactions"]) == 1


@pytest.mark.parametrize("account_id", [None, "00000000-0000-0000-0000-000000000001"])
def test_transactions_summary_endpoint_returns_tag_scoped_metrics(
    monkeypatch, account_id
):
    calls: list[tuple] = []

    async def _summary(
        _self,
        *,
        start_date=None,
        end_date=None,
        tag=None,
        category_id=None,
        include_descendants=True,
        tag_operator="any",
        category_operator="any",
        account_id=None,
    ):
        calls.append(
            (
                "summary",
                start_date,
                end_date,
                tag,
                category_id,
                include_descendants,
                tag_operator,
                category_operator,
                account_id,
            )
        )
        return {
            "income": 0.0,
            "expense": 388.5,
            "balance": -388.5,
            "entries": 3,
            "currency": "HKD",
            "flow_buckets": [],
        }

    monkeypatch.setattr(LedgerAnalyticsRepository, "get_transaction_summary", _summary)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/summary?start_date=2026-02-01&end_date=2026-02-28"
        "&tag=%E6%84%8F%E5%A4%96%E6%94%AF%E5%87%BA&tag=Fixed%20Expenses"
        + (f"&account_id={account_id}" if account_id else ""),
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [
        (
            "summary",
            date(2026, 2, 1),
            date(2026, 2, 28),
            ["意外支出", "Fixed Expenses"],
            None,
            True,
            "any",
            "any",
            account_id,
        )
    ]
    assert response.json() == {
        "income": 0.0,
        "expense": 388.5,
        "balance": -388.5,
        "entries": 3,
        "currency": "HKD",
        "flow_buckets": [],
    }


def test_transactions_summary_endpoint_forwards_category_id(monkeypatch):
    calls: list[tuple] = []

    async def _summary(
        _self,
        *,
        start_date=None,
        end_date=None,
        tag=None,
        category_id=None,
        include_descendants=True,
        tag_operator="any",
        category_operator="any",
    ):
        calls.append(
            (
                "summary",
                start_date,
                end_date,
                tag,
                category_id,
                include_descendants,
                tag_operator,
                category_operator,
            )
        )
        return {
            "income": 0.0,
            "expense": 120.0,
            "balance": -120.0,
            "entries": 2,
            "currency": "HKD",
            "flow_buckets": [],
        }

    monkeypatch.setattr(LedgerAnalyticsRepository, "get_transaction_summary", _summary)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/summary?start_date=2026-02-01&end_date=2026-02-28"
        "&category_id=cat-entertainment&category_id=cat-travel"
        "&category_operator=not",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [
        (
            "summary",
            date(2026, 2, 1),
            date(2026, 2, 28),
            None,
            ["cat-entertainment", "cat-travel"],
            True,
            "any",
            "not",
        )
    ]
    assert response.json()["expense"] == 120.0
    assert response.json()["entries"] == 2


def test_transactions_business_tags_endpoint_returns_counts(monkeypatch):
    class _Repo:
        async def list_business_tag_counts(self):
            return {
                "tags": [
                    {"tag": "Daily Expenses", "count": 2},
                    {"tag": "Fixed Expenses", "count": 1},
                ],
                "total_transactions_with_business_tag": 3,
            }

    monkeypatch.setattr(transactions, "_get_repo", lambda: _Repo())
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/business-tags",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "tags": [
            {"tag": "Daily Expenses", "count": 2},
            {"tag": "Fixed Expenses", "count": 1},
        ],
        "total_transactions_with_business_tag": 3,
    }


def test_transactions_category_breakdown_endpoint_returns_tag_scoped_items(monkeypatch):
    calls: list[tuple] = []

    async def _breakdown(_self, *, start_date=None, end_date=None, tag=None):
        calls.append(("breakdown", start_date, end_date, tag))
        return {
            "items": [
                {"category": "餐饮", "amount": 152.3, "entries": 3},
                {"category": "交通", "amount": 48.0, "entries": 1},
            ],
            "total": 2,
            "currency": "HKD",
        }

    monkeypatch.setattr(
        LedgerAnalyticsRepository,
        "get_transaction_category_breakdown",
        _breakdown,
    )
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/category-breakdown?tag=%E6%97%A5%E5%B8%B8%E5%BC%80%E6%94%AF",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [("breakdown", None, None, "日常开支")]
    assert response.json() == {
        "items": [
            {
                "category": "餐饮",
                "category_id": None,
                "category_name": None,
                "category_path": None,
                "category_icon_key": None,
                "amount": 152.3,
                "entries": 3,
            },
            {
                "category": "交通",
                "category_id": None,
                "category_name": None,
                "category_path": None,
                "category_icon_key": None,
                "amount": 48.0,
                "entries": 1,
            },
        ],
        "total": 2,
        "currency": "HKD",
    }
