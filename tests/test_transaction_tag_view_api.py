from __future__ import annotations

from datetime import date
from decimal import Decimal
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.presentation.routers import transactions


def _transactions_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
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
    _patch_list_amounts_base(monkeypatch)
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
    _patch_list_amounts_base(monkeypatch)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list?start_date=2026-02-01&end_date=2026-02-28&tag=%E5%9B%BA%E5%AE%9A%E6%94%AF%E5%87%BA",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert repo.calls == [("range", date(2026, 2, 1), date(2026, 2, 28), "固定支出")]


def test_transactions_summary_endpoint_returns_tag_scoped_metrics(monkeypatch):
    calls: list[tuple] = []

    async def _summary(
        _self,
        *,
        start_date=None,
        end_date=None,
        tag=None,
        category_id=None,
        include_descendants=True,
    ):
        calls.append(
            ("summary", start_date, end_date, tag, category_id, include_descendants)
        )
        return {
            "income": 0.0,
            "expense": 388.5,
            "balance": -388.5,
            "entries": 3,
        }

    monkeypatch.setattr(LedgerAnalyticsRepository, "get_transaction_summary", _summary)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/summary?start_date=2026-02-01&end_date=2026-02-28&tag=%E6%84%8F%E5%A4%96%E6%94%AF%E5%87%BA",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [
        ("summary", date(2026, 2, 1), date(2026, 2, 28), "意外支出", None, True)
    ]
    assert response.json() == {
        "income": 0.0,
        "expense": 388.5,
        "balance": -388.5,
        "entries": 3,
        "currency": "HKD",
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
    ):
        calls.append(
            ("summary", start_date, end_date, tag, category_id, include_descendants)
        )
        return {
            "income": 0.0,
            "expense": 120.0,
            "balance": -120.0,
            "entries": 2,
            "currency": "HKD",
        }

    monkeypatch.setattr(LedgerAnalyticsRepository, "get_transaction_summary", _summary)
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/summary?start_date=2026-02-01&end_date=2026-02-28"
        "&category_id=cat-entertainment",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert calls == [
        (
            "summary",
            date(2026, 2, 1),
            date(2026, 2, 28),
            None,
            "cat-entertainment",
            True,
        )
    ]
    assert response.json()["expense"] == 120.0
    assert response.json()["entries"] == 2


def test_transactions_business_tags_endpoint_returns_counts(monkeypatch):
    class _Repo:
        async def list_business_tag_counts(self):
            return {
                "tags": [{"tag": "日常", "count": 2}, {"tag": "固定", "count": 1}],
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
        "tags": [{"tag": "日常", "count": 2}, {"tag": "固定", "count": 1}],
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
                "amount": 152.3,
                "entries": 3,
            },
            {
                "category": "交通",
                "category_id": None,
                "category_name": None,
                "category_path": None,
                "amount": 48.0,
                "entries": 1,
            },
        ],
        "total": 2,
        "currency": "HKD",
    }
