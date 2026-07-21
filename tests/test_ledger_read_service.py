from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from vestry.application.services.ledger_reads import LedgerReadService
from vestry.domain.entities.transaction import Transaction, TransactionType


def _tx(
    tx_id: str,
    *,
    tx_type: TransactionType = TransactionType.EXPENSE,
    amount: str = "10.00",
    currency: str = "HKD",
    tx_date: date = date(2026, 6, 8),
    account_id: str = "acc-card",
    description: str | None = None,
    category_id: str = "cat-food",
    category_name: str = "Food",
    category_path: str | None = None,
) -> Transaction:
    return Transaction(
        id=tx_id,
        amount=Decimal(amount),
        currency=currency,
        transaction_type=tx_type,
        date=tx_date,
        description=description or f"Transaction {tx_id}",
        source_account_id=account_id,
        source_account="Card",
        category_id=category_id,
        category_name=category_name,
        category_path=category_path,
        tags=["Daily Expenses"],
    )


class _TransactionRepo:
    def __init__(self, rows: list[Transaction]) -> None:
        self.rows = rows
        self.date_calls: list[dict[str, Any]] = []

    async def get_by_date_range(self, **kwargs):
        self.date_calls.append(kwargs)
        return self.rows

    async def get_all(self, **_kwargs):
        return self.rows


class _AccountRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list_accounts(self, account_type: str | None = None):
        return [
            row
            for row in self.rows
            if account_type is None or row["type"] == account_type
        ]

    def _coerce_uuid(self, _account_id: str):
        return None


class _SubscriptionRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list(self, active_only: bool = True):
        if active_only:
            return [row for row in self.rows if row.get("active", True)]
        return self.rows


class _InstallmentRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list(self, active_only: bool = False):
        if active_only:
            return [row for row in self.rows if row.get("status") == "active"]
        return self.rows


class _StatementRepo:
    def __init__(self, rows_by_account: dict[str, list[dict[str, Any]]]) -> None:
        self.rows_by_account = rows_by_account

    async def list_statements(self, account_id: str, *, as_of: date | None = None):
        del as_of
        return self.rows_by_account.get(account_id, [])


def _service(
    *,
    transactions: list[Transaction] | None = None,
    accounts: list[dict[str, Any]] | None = None,
    subscriptions: list[dict[str, Any]] | None = None,
    installments: list[dict[str, Any]] | None = None,
    statements_by_account: dict[str, list[dict[str, Any]]] | None = None,
) -> LedgerReadService:
    return LedgerReadService(
        transaction_repo=_TransactionRepo(transactions or []),
        account_repo=_AccountRepo(accounts or []),
        subscription_repo=_SubscriptionRepo(subscriptions or []),
        installment_repo=_InstallmentRepo(installments or []),
        statement_repo=_StatementRepo(statements_by_account or {}),
        today_provider=lambda: date(2026, 6, 10),
    )


@pytest.mark.asyncio
async def test_recent_spending_defaults_to_this_week_and_expenses_only() -> None:
    repo = _TransactionRepo([
        _tx("expense-1"),
        _tx("income-1", tx_type=TransactionType.INCOME, amount="100.00"),
    ])
    svc = LedgerReadService(
        transaction_repo=repo,
        account_repo=_AccountRepo([]),
        subscription_repo=_SubscriptionRepo([]),
        installment_repo=_InstallmentRepo([]),
        today_provider=lambda: date(2026, 6, 10),
    )

    out = await svc.recent_spending()

    assert repo.date_calls[0]["start_date"] == date(2026, 6, 8)
    assert repo.date_calls[0]["end_date"] == date(2026, 6, 10)
    assert out["total"] == 1
    assert out["items"][0]["id"] == "expense-1"
    assert out["currency_totals"] == [{"currency": "HKD", "amount": 10.0, "count": 1}]


@pytest.mark.asyncio
async def test_recent_spending_recent_mode_uses_latest_limit() -> None:
    rows = [_tx(f"expense-{i}") for i in range(5)]

    out = await _service(transactions=rows).recent_spending(limit=2, period="recent")

    assert [item["id"] for item in out["items"]] == ["expense-0", "expense-1"]
    assert out["period"]["mode"] == "recent"


@pytest.mark.asyncio
async def test_recent_spending_match_query_reuses_bookkeeping_matcher() -> None:
    rows = [
        _tx("mcd-1", amount="39.00", description="午餐麦当劳"),
        _tx("bbq", amount="99.00", description="烧肉Like晚餐"),
        _tx("mcd-2", amount="49.00", description="麦当劳"),
        _tx("pizza", amount="150.40", description="午餐意面披萨"),
    ]

    out = await _service(transactions=rows).recent_spending(
        start_date=date(2026, 5, 10),
        end_date=date(2026, 6, 10),
        limit=100,
        match_query="麦当劳",
    )

    assert {item["id"] for item in out["items"]} == {"mcd-1", "mcd-2"}
    assert out["total"] == 2
    assert out["currency_totals"] == [
        {"currency": "HKD", "amount": 88.0, "count": 2}
    ]
    assert out["match"] == {
        "query": "麦当劳",
        "strategy": "bookkeeping_defaults_text_similarity",
        "matched_count": 2,
        "matched_terms": ["当劳", "麦当", "麦当劳"],
        "candidate_source": "ledger_recent_spending_rows",
    }


@pytest.mark.asyncio
async def test_recent_spending_filters_by_category_names_for_food_samples() -> None:
    rows = [
        _tx("lunch", amount="96.00", description="Pret lunch", category_name="Dining"),
        _tx(
            "coffee",
            amount="36.00",
            description="Office coffee",
            category_name="Coffee",
        ),
        _tx(
            "grocery",
            amount="365.00",
            description="Meal prep groceries",
            category_name="Groceries",
        ),
        _tx(
            "transport",
            amount="33.00",
            description="MTR commute",
            category_id="cat-transport",
            category_name="Transport",
        ),
    ]

    out = await _service(transactions=rows).recent_spending(
        start_date=date(2026, 5, 10),
        end_date=date(2026, 6, 10),
        limit=100,
        category_names=["Dining", "Groceries", "Coffee"],
    )

    assert [item["id"] for item in out["items"]] == ["lunch", "coffee", "grocery"]
    assert out["total"] == 3
    assert out["currency_totals"] == [
        {"currency": "HKD", "amount": 497.0, "count": 3}
    ]


@pytest.mark.asyncio
async def test_accounts_summary_includes_credit_card_repayment_forecast() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "liability",
                "subtype": "credit_card",
                "currency_code": "HKD",
                "current_balance": -1200.0,
                "opening_balance_as_of": date(2026, 5, 4),
                "last_activity_date": date(2026, 6, 9),
                "account_role": "liability",
                "include_net_worth": True,
                "card_network": "visa",
                "credit_card": {
                    "payment_due_day": 25,
                    "next_statement_amount": 1200.0,
                    "next_statement_cycle_end": "2026-06-18",
                },
            }
        ]
    ).accounts_summary()

    summary = out["credit_card_repayment_summaries"][0]
    assert summary["due_date"] == "2026-06-25"
    assert summary["source"] == "profile_forecast"
    assert summary["amount_kind"] == "open_cycle_forecast"
    assert summary["recommendation_allowed"] is False
    account = out["accounts"][0]
    assert account["opening_balance_as_of"] == "2026-05-04"
    assert account["last_activity_date"] == "2026-06-09"


@pytest.mark.asyncio
async def test_subscriptions_summary_uses_conservative_duplicate_groups() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Netflix",
                "source_url": "https://www.netflix.com/account",
                "amount": 88.0,
                "currency": "HKD",
                "frequency": "monthly",
                "active": True,
            },
            {
                "id": "sub-2",
                "name": "Netflix Premium",
                "source_url": "https://netflix.com/billing",
                "amount": 89.0,
                "currency": "HKD",
                "frequency": "monthly",
                "active": True,
            },
            {
                "id": "sub-3",
                "name": "Netflix USD",
                "source_url": "https://netflix.com/us",
                "amount": 89.0,
                "currency": "USD",
                "frequency": "monthly",
                "active": True,
            },
        ]
    ).subscriptions_summary()

    assert len(out["duplicate_groups"]) == 1
    assert [row["id"] for row in out["duplicate_groups"][0]["subscriptions"]] == [
        "sub-1",
        "sub-2",
    ]


@pytest.mark.asyncio
async def test_card_statement_preview_uses_pure_forecast() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "liability",
                "subtype": "credit_card",
                "currency_code": "HKD",
                "current_balance": -1200.0,
                "account_role": "liability",
                "include_net_worth": True,
                "card_network": "visa",
                "credit_card": {
                    "payment_due_day": 25,
                    "next_statement_amount": 1200.0,
                    "next_statement_new_charges": 300.0,
                    "next_statement_cycle_start": "2026-05-18",
                    "next_statement_cycle_end": "2026-06-18",
                },
            }
        ]
    ).card_statement_preview()

    assert out["cards"][0]["forecast"]["statement_amount"] == 1200.0
    assert out["cards"][0]["pending_statement"] is None


@pytest.mark.asyncio
async def test_upcoming_payments_merges_installments_and_subscriptions() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "iCloud",
                "amount": 28.0,
                "currency": "HKD",
                "next_due_date": "2026-06-12",
                "account_id": "card-1",
                "active": True,
            }
        ],
        installments=[
            {
                "id": "ins-1",
                "name": "Phone IPP",
                "installment_amount": 500.0,
                "currency": "HKD",
                "next_due_date": "2026-06-09",
                "account_id": "card-1",
                "status": "active",
            }
        ],
    ).upcoming_payments(horizon_days=7, include_overdue=True)

    assert [item["source_type"] for item in out["obligations"]] == [
        "installment",
        "subscription",
    ]
    assert out["summary"] == [
        {"source_type": "installment", "currency": "HKD", "amount": 500.0, "count": 1},
        {"source_type": "subscription", "currency": "HKD", "amount": 28.0, "count": 1},
    ]


@pytest.mark.asyncio
async def test_upcoming_payments_excludes_suppressed_and_open_card_statements() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Pulse CNY",
                "type": "liability",
                "subtype": "credit_card",
                "currency_code": "CNY",
            }
        ],
        statements_by_account={
            "card-1": [
                {
                    "id": "forecast-930",
                    "due_date": "2026-07-18",
                    "settlement_remaining_due": 930.0,
                    "reminder_state": "not_eligible",
                    "recommendation_allowed": False,
                },
                {
                    "id": "closed-282",
                    "due_date": "2026-07-03",
                    "settlement_remaining_due": 282.0,
                    "reminder_state": "suppressed",
                    "recommendation_allowed": False,
                },
            ]
        },
    ).upcoming_payments(horizon_days=40, include_overdue=True)

    assert out["obligations"] == []
    assert out["summary"] == []


@pytest.mark.asyncio
async def test_upcoming_payments_keeps_naturally_closed_active_statement() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Pulse CNY",
                "type": "liability",
                "subtype": "credit_card",
                "currency_code": "CNY",
            }
        ],
        statements_by_account={
            "card-1": [
                {
                    "id": "closed-282",
                    "closing_date": "2026-05-18",
                    "due_date": "2026-06-08",
                    "statement_balance": 282.0,
                    "minimum_payment_due": 282.0,
                    "effective_paid_amount": 0.0,
                    "settlement_remaining_due": 282.0,
                    "source": "derived",
                    "is_confirmed": False,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "unpaid",
                    "payment_attribution_basis": "effective_fifo_allocated",
                    "reminder_state": "overdue",
                    "reminder_reason": "positive_remaining_after_due_date",
                    "recommendation_allowed": True,
                }
            ]
        },
    ).upcoming_payments(horizon_days=7, include_overdue=True)

    assert out["obligations"] == [
        {
            "source_type": "card_statement",
            "source_id": "closed-282",
            "name": "Pulse CNY statement",
            "amount": 282.0,
            "currency": "CNY",
            "due_date": "2026-06-08",
            "account_id": "card-1",
            "status": "overdue",
        }
    ]


@pytest.mark.asyncio
async def test_payment_occurrences_maps_subscription_posted_due_and_overdue() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Readwise",
                "amount": 6.5,
                "currency": "USD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-04-08",
                "created_at": "2026-04-01T00:00:00+00:00",
                "paid_occurrence_dates": ["2026-04-08", "2026-06-08"],
                "account_id": "card-1",
                "category_id": "cat-software",
                "tags": ["Fixed Expenses"],
                "active": True,
            }
        ],
    ).payment_occurrences(
        start_date=date(2026, 4, 1),
        end_date=date(2026, 7, 31),
    )

    items = out["items"]

    assert [(item["occurrence_date"], item["status"]) for item in items] == [
        ("2026-04-08", "posted"),
        ("2026-05-08", "overdue"),
        ("2026-06-08", "posted"),
        ("2026-07-08", "due"),
    ]
    assert all(item["source_type"] == "subscription" for item in items)
    assert items[0]["source_id"] == "sub-1"
    assert items[0]["transaction_id"] is None
    assert items[0]["payment_number"] is None


@pytest.mark.asyncio
async def test_payment_occurrences_uses_explicit_as_of_for_open_status() -> None:
    svc = _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "iCloud",
                "amount": 28,
                "currency": "HKD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-06-08",
                "created_at": "2026-06-01T00:00:00+00:00",
                "paid_occurrence_dates": [],
                "account_id": "card-1",
                "active": True,
            }
        ],
    )

    due = await svc.payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 1),
    )
    overdue = await svc.payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 10),
    )

    assert due["items"][0]["status"] == "due"
    assert overdue["items"][0]["status"] == "overdue"
    assert due["as_of"] == "2026-06-01"
    assert overdue["as_of"] == "2026-06-10"


@pytest.mark.asyncio
async def test_payment_occurrences_includes_recent_backdated_anchor() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "New Service",
                "amount": 28,
                "currency": "HKD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-07-03",
                "created_at": "2026-07-06T00:00:00+00:00",
                "paid_occurrence_dates": [],
                "account_id": "card-1",
                "active": True,
            }
        ],
    ).payment_occurrences(
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 31),
        as_of=date(2026, 7, 6),
    )

    assert [(item["occurrence_date"], item["status"]) for item in out["items"]] == [
        ("2026-07-03", "overdue")
    ]


@pytest.mark.asyncio
async def test_payment_occurrences_maps_paid_date_to_subscription_slot() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Readwise",
                "amount": 6.5,
                "currency": "USD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-06-08",
                "created_at": "2026-06-01T00:00:00+00:00",
                "paid_occurrence_dates": ["2026-06-07"],
                "account_id": "card-1",
                "active": True,
            }
        ],
    ).payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 10),
    )

    assert [(item["occurrence_date"], item["status"]) for item in out["items"]] == [
        ("2026-06-08", "posted")
    ]


@pytest.mark.asyncio
async def test_payment_occurrences_ignores_far_paid_subscription_date() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Readwise",
                "amount": 6.5,
                "currency": "USD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-06-08",
                "created_at": "2026-06-01T00:00:00+00:00",
                "paid_occurrence_dates": ["2026-06-20"],
                "account_id": "card-1",
                "active": True,
            }
        ],
    ).payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 21),
    )

    assert [(item["occurrence_date"], item["status"]) for item in out["items"]] == [
        ("2026-06-08", "overdue")
    ]


@pytest.mark.asyncio
async def test_payment_occurrences_maps_installment_paid_sequence() -> None:
    out = await _service(
        installments=[
            {
                "id": "ins-1",
                "name": "Phone IPP",
                "installment_amount": 500.0,
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 5,
                "installments_paid": 2,
                "start_date": "2026-04-01",
                "next_due_date": "2026-06-01",
                "account_id": "card-1",
                "category_id": "cat-device",
                "tags": ["Fixed Expenses"],
                "status": "active",
            }
        ],
    ).payment_occurrences(
        start_date=date(2026, 4, 1),
        end_date=date(2026, 9, 30),
    )

    items = out["items"]

    assert [
        (
            item["occurrence_date"],
            item["status"],
            item["payment_number"],
            item["installments_total"],
        )
        for item in items
    ] == [
        ("2026-04-01", "posted", 1, 5),
        ("2026-05-01", "posted", 2, 5),
        ("2026-06-01", "overdue", 3, 5),
        ("2026-07-01", "due", 4, 5),
        ("2026-08-01", "due", 5, 5),
    ]
    assert all(item["source_type"] == "installment" for item in items)
    assert items[2]["transaction_id"] is None
@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        (Decimal("123"), "JPY", 123.0),
        (Decimal("1.234"), "KWD", 1.234),
        (Decimal("1.2345"), "CLF", 1.2345),
    ],
)
def test_ledger_read_amounts_preserve_iso_minor_units(
    amount: Decimal,
    currency: str,
    expected: float,
) -> None:
    assert LedgerReadService._normalize_amount(amount, currency) == expected


def test_ledger_read_amounts_reject_excess_currency_precision() -> None:
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        LedgerReadService._normalize_amount(Decimal("1.1"), "JPY")
