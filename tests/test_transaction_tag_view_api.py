from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.presentation.routers import transactions


def _transactions_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
    return app


def _sample_transaction(*, tag: str = "日常开支") -> Transaction:
    return Transaction(
        id="tx-1",
        amount=Decimal("57.00"),
        currency="HKD",
        transaction_type=TransactionType.EXPENSE,
        date=date(2026, 2, 13),
        description="早餐",
        category="餐饮",
        source_account="汇丰One(3197)",
        tags=[tag],
    )


def test_transactions_list_passes_tag_filter_to_page_repo(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_page(self, page: int, limit: int = 50, tag: str | None = None):
            self.calls.append(("page", page, limit, tag))
            return [_sample_transaction(tag=tag or "日常开支")], 1

        async def get_by_date_range(self, start_date: date, end_date: date, tag: str | None = None):
            raise AssertionError("date-range path should not be used in this test")

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list?page=1&limit=10&tag=%E6%97%A5%E5%B8%B8%E5%BC%80%E6%94%AF",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("page", 1, 10, "日常开支")]
    body = response.json()
    assert body["transactions"][0]["tags"] == ["日常开支"]


def test_transactions_list_passes_tag_filter_to_date_range_repo(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_page(self, page: int, limit: int = 50, tag: str | None = None):
            raise AssertionError("page path should not be used in this test")

        async def get_by_date_range(
            self,
            start_date: date,
            end_date: date,
            tag: str | None = None,
        ):
            self.calls.append(("range", start_date, end_date, tag))
            return [_sample_transaction(tag=tag or "固定支出")]

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list?start_date=2026-02-01&end_date=2026-02-28&tag=%E5%9B%BA%E5%AE%9A%E6%94%AF%E5%87%BA",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("range", date(2026, 2, 1), date(2026, 2, 28), "固定支出")]


def test_transactions_summary_endpoint_returns_tag_scoped_metrics(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_summary(
            self,
            *,
            start_date: date | None = None,
            end_date: date | None = None,
            tag: str | None = None,
        ):
            self.calls.append(("summary", start_date, end_date, tag))
            return {
                "income": 0.0,
                "expense": 388.5,
                "balance": -388.5,
                "entries": 3,
            }

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/summary?start_date=2026-02-01&end_date=2026-02-28&tag=%E6%84%8F%E5%A4%96%E6%94%AF%E5%87%BA",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("summary", date(2026, 2, 1), date(2026, 2, 28), "意外支出")]
    assert response.json() == {
        "income": 0.0,
        "expense": 388.5,
        "balance": -388.5,
        "entries": 3,
    }


def test_transactions_category_breakdown_endpoint_returns_tag_scoped_items(monkeypatch):
    class _Repo:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        async def get_category_breakdown(
            self,
            *,
            start_date: date | None = None,
            end_date: date | None = None,
            tag: str | None = None,
        ):
            self.calls.append(("breakdown", start_date, end_date, tag))
            return [
                {"category": "餐饮", "amount": 152.3, "entries": 3},
                {"category": "交通", "amount": 48.0, "entries": 1},
            ]

    repo = _Repo()
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/category-breakdown?tag=%E6%97%A5%E5%B8%B8%E5%BC%80%E6%94%AF",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("breakdown", None, None, "日常开支")]
    assert response.json() == {
        "items": [
            {"category": "餐饮", "amount": 152.3, "entries": 3},
            {"category": "交通", "amount": 48.0, "entries": 1},
        ],
        "total": 2,
    }
