from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.ledger_read_contract import (
    LedgerAccountsReadResponse,
    LedgerCardStatementHistoryReadResponse,
    LedgerCardStatementReadResponse,
    LedgerCreditCardPaymentOptionsReadResponse,
    LedgerMerchantSpendingSummaryResponse,
    LedgerSubscriptionsReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.transaction_query import (
    LedgerTransactionAccountIdentity,
    LedgerTransactionQueryPage,
    LedgerTransactionQueryParameters,
    select_transaction_query_page,
)
from vestry.presentation.schemas.ledger_reads import (
    LedgerUpcomingPaymentsReadResponse,
)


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
        journal_entry_id=f"journal-{tx_id}",
        entry_kind=tx_type.value,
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
        self.query_calls: list[Any] = []
        self.account_identities = ()

    async def get_by_date_range(self, **kwargs):
        self.date_calls.append(kwargs)
        return self.rows

    async def get_all(self, **_kwargs):
        return self.rows

    async def resolved_ledger_id(self) -> str:
        return "ledger-test"

    async def query_transactions(
        self, request: Any, *, selection=None
    ) -> LedgerTransactionQueryPage:
        self.query_calls.append(request)
        selection = select_transaction_query_page(self.rows, request)
        row_by_id = {row.id: row for row in self.rows}
        return LedgerTransactionQueryPage(
            ledger_id="ledger-test",
            account_identities=self.account_identities,
            rows=tuple(
                row_by_id[record_key] for record_key in selection.selected_record_keys
            ),
            reporting_currency="HKD",
            reporting_amounts=tuple(
                row_by_id[key].amount for key in selection.selected_record_keys
            ),
            record_keys=selection.record_keys,
            record_dates=selection.record_dates,
            source_revision=selection.source_revision,
            start_index=selection.start_index,
            next_record_id=selection.next_record_id,
        )

    async def iter_expenses_for_merchant_summary(
        self,
        *,
        start_date: date,
        end_date: date,
        account_ids: tuple[str, ...],
        category_ids: tuple[str, ...],
        currencies: tuple[str, ...],
    ):
        from vestry.ledger.repositories.transaction import MerchantExpenseRow

        for row in self.rows:
            if (
                row.transaction_type is TransactionType.EXPENSE
                and start_date <= row.date <= end_date
                and (
                    not account_ids
                    or str(row.source_account_id or "") in account_ids
                    or str(row.destination_account_id or "") in account_ids
                )
                and (not category_ids or str(row.category_id or "") in category_ids)
                and (not currencies or row.currency.upper() in currencies)
            ):
                yield MerchantExpenseRow(
                    id=row.id,
                    amount=row.amount,
                    currency=row.currency,
                    date=row.date,
                    description=row.description,
                )


class _AccountRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list_accounts(
        self,
        account_type: str | None = None,
        *,
        balance_as_of: date | None = None,
        selection=None,
    ):
        assert selection is None
        del balance_as_of
        return [
            row
            for row in self.rows
            if account_type is None
            or row["type"] == account_type
            or (account_type == "liability" and row["type"] == "credit_card")
        ]

    async def get_account_identities(self, account_ids):
        return [row for row in self.rows if row["id"] in account_ids]

    def _coerce_uuid(self, _account_id: str):
        return None

    async def resolved_ledger_id(self) -> str:
        return "ledger-test"


class _CategoryRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list_categories(self, *, include_archived=False, include_stats=True):
        del include_archived, include_stats
        return self.rows

    async def get_identities(self, ids):
        return {str(row["id"]): row for row in self.rows if str(row["id"]) in ids}


class _SubscriptionRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list(self, *, as_of: date, active_only: bool = True, selection=None):
        assert selection is None
        rows = []
        for row in self.rows:
            schedule = {
                "revision_id": "revision-" + row["id"],
                "effective_from": "2026-01-01",
                "effective_until": None,
                "subscription_date": "2026-01-01",
                "timezone": "Asia/Hong_Kong",
                **row.get("schedule", {}),
            }
            rows.append(
                {
                    "next_due_date": None,
                    "next_due_occurrence_key": None,
                    "outstanding_occurrence_keys": [],
                    "posted_occurrence_keys": [],
                    "occurrence_bindings": [],
                    "pause_intervals": [],
                    "as_of": as_of.isoformat(),
                    "version": 1,
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "account_id": "card-1",
                    "tags": [],
                    "auto_post": False,
                    **row,
                    "schedule": schedule,
                    "schedule_revisions": [schedule],
                }
            )
        if active_only:
            return [row for row in rows if row.get("active", True)]
        return rows

    async def list_payment_occurrences(
        self,
        *,
        start: date,
        end: date,
        as_of: date,
    ) -> list[dict[str, Any]]:
        rows = await self.list(as_of=as_of, active_only=False)
        occurrences: list[dict[str, Any]] = []
        for row in rows:
            explicit = row.get("occurrences")
            if isinstance(explicit, list):
                for item in explicit:
                    occurrence = dict(item)
                    due_date = date.fromisoformat(str(occurrence["due_date"]))
                    if occurrence.get("status") != "posted":
                        occurrence["status"] = "overdue" if due_date < as_of else "due"
                    if start <= due_date <= end:
                        occurrences.append(occurrence)
                continue
            raw_due_date = row.get("next_due_date")
            if not raw_due_date:
                continue
            due_date = date.fromisoformat(str(raw_due_date))
            if start <= due_date <= end:
                occurrences.append(
                    {
                        "subscription_id": row["id"],
                        "subscription_name": row["name"],
                        "occurrence_key": f"subscription:{row['id']}:test:{due_date}",
                        "schedule_revision_id": "test",
                        "due_date": due_date.isoformat(),
                        "status": "overdue" if due_date < as_of else "due",
                        "transaction_id": None,
                        "amount": row.get("amount"),
                        "currency": row.get("currency"),
                        "account_id": row.get("account_id"),
                        "category_id": row.get("category_id"),
                        "tags": row.get("tags", []),
                    }
                )
        return occurrences


class _InstallmentRepo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def list(self, active_only: bool = False, *, selection=None):
        assert selection is None
        if active_only:
            return [row for row in self.rows if row.get("status") == "active"]
        return self.rows


class _StatementRepo:
    def __init__(self, rows_by_account: dict[str, list[dict[str, Any]]]) -> None:
        self.rows_by_account = rows_by_account

    async def list_statements(self, account_id: str, *, as_of: date | None = None):
        del as_of
        return self.rows_by_account.get(account_id, [])

    async def list_statements_many(self, account_ids, *, as_of=None):
        del as_of
        return {
            account_id: self.rows_by_account.get(account_id, [])
            for account_id in account_ids
        }


def _service(
    *,
    transactions: list[Transaction] | None = None,
    accounts: list[dict[str, Any]] | None = None,
    categories: list[dict[str, Any]] | None = None,
    subscriptions: list[dict[str, Any]] | None = None,
    installments: list[dict[str, Any]] | None = None,
    statements_by_account: dict[str, list[dict[str, Any]]] | None = None,
) -> LedgerReadService:
    return LedgerReadService(
        transaction_repo=_TransactionRepo(transactions or []),
        account_repo=_AccountRepo(accounts or []),
        category_repo=_CategoryRepo(categories or []),
        subscription_repo=_SubscriptionRepo(subscriptions or []),
        installment_repo=_InstallmentRepo(installments or []),
        statement_repo=_StatementRepo(statements_by_account or {}),
        today_provider=lambda: date(2026, 6, 10),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )


@pytest.mark.asyncio
async def test_recent_spending_defaults_to_this_week_and_expenses_only() -> None:
    repo = _TransactionRepo(
        [
            _tx("expense-1"),
            _tx("income-1", tx_type=TransactionType.INCOME, amount="100.00"),
        ]
    )
    repo.account_identities = (
        LedgerTransactionAccountIdentity("acc-card", "HSBC Signature", "visa", "1234"),
    )
    svc = LedgerReadService(
        transaction_repo=repo,
        account_repo=_AccountRepo(
            [
                {
                    "id": "acc-card",
                    "name": "HSBC Signature",
                    "type": "credit_card",
                    "card_network": "visa",
                    "card_last4": "1234",
                }
            ]
        ),
        subscription_repo=_SubscriptionRepo([]),
        installment_repo=_InstallmentRepo([]),
        today_provider=lambda: date(2026, 6, 10),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    out = await svc.recent_spending()

    assert repo.query_calls[0].start_date == date(2026, 6, 8)
    assert repo.query_calls[0].end_date == date(2026, 6, 10)
    assert out["total"] == 1
    assert out["items"][0]["id"] == "expense-1"
    assert {
        key: out["items"][0][key]
        for key in ("account_id", "account_name", "card_network", "card_last4")
    } == {
        "account_id": "acc-card",
        "account_name": "HSBC Signature",
        "card_network": "visa",
        "card_last4": "1234",
    }
    assert out["currency_totals"] == [{"currency": "HKD", "amount": 10.0, "count": 1}]


@pytest.mark.asyncio
async def test_recent_spending_is_adapter_over_canonical_transaction_query() -> None:
    class _CanonicalService(LedgerReadService):
        def __init__(self) -> None:
            super().__init__(
                today_provider=lambda: date(2026, 6, 10),
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            self.query_calls: list[LedgerTransactionQueryParameters] = []

        async def query_transactions(self, parameters) -> dict[str, Any]:
            self.query_calls.append(parameters)
            return {
                "availability": "available",
                "summary_text": "Transaction detail query completed.",
                "items": [
                    {
                        "transaction_id": "expense-1",
                        "transaction_type": "expense",
                        "amount": "10.00",
                        "currency": "HKD",
                        "transaction_date": "2026-06-08",
                        "description": "Coffee",
                        "source_account_id": "acc-card",
                        "source_account": "Card",
                        "destination_account_id": None,
                        "destination_account": None,
                        "account_id": "acc-card",
                        "account_name": "Card",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "category_id": "cat-food",
                        "category": "Dining",
                        "tags": ["Daily Expenses"],
                    }
                ],
                "matched_count": 1,
                "returned_count": 1,
                "has_more": False,
                "next_cursor": None,
                "query_scope": {
                    "text_query": "Coffee",
                    "text_match": "fuzzy",
                    "start_date": "2026-06-08",
                    "end_date": "2026-06-10",
                    "timezone": "Asia/Hong_Kong",
                },
            }

    service = _CanonicalService()

    output = await service.recent_spending(match_query="Coffee")

    assert service.query_calls == [
        LedgerTransactionQueryParameters(
            as_of=date(2026, 6, 10),
            start_date=date(2026, 6, 8),
            end_date=date(2026, 6, 10),
            transaction_types=["expense"],
            text_query="Coffee",
            text_match="fuzzy",
            sort_by="relevance",
            sort_direction="desc",
            limit=20,
        )
    ]
    assert output["items"][0]["id"] == "expense-1"
    assert output["match"]["matched_count"] == 1
    assert output["currency_totals"] == [
        {"currency": "HKD", "amount": 10.0, "count": 1}
    ]


@pytest.mark.asyncio
async def test_recent_spending_recent_mode_uses_latest_limit() -> None:
    rows = [_tx(f"expense-{i}") for i in range(5)]

    out = await _service(transactions=rows).recent_spending(limit=2, period="recent")

    assert [item["id"] for item in out["items"]] == ["expense-4", "expense-3"]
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
    assert out["currency_totals"] == [{"currency": "HKD", "amount": 88.0, "count": 2}]
    assert out["match"] == {
        "query": "麦当劳",
        "strategy": "canonical_transaction_query_fuzzy",
        "matched_count": 2,
        "matched_terms": [],
        "candidate_source": "transaction",
    }


@pytest.mark.asyncio
async def test_merchant_spending_summary_aggregates_and_ranks_by_spend() -> None:
    out = await _service(
        transactions=[
            _tx(
                "starbucks-1",
                amount="25.00",
                tx_date=date(2026, 5, 10),
                description="STARBUCKS CENTRAL",
            ),
            _tx(
                "starbucks-2",
                amount="25.00",
                tx_date=date(2026, 6, 1),
                description="Starbucks Central",
            ),
            _tx(
                "netflix-1",
                amount="88.00",
                tx_date=date(2026, 5, 12),
                description="Netflix",
            ),
            _tx(
                "netflix-2",
                amount="88.00",
                tx_date=date(2026, 6, 8),
                description="NETFLIX",
            ),
            _tx(
                "old",
                amount="999.00",
                tx_date=date(2026, 1, 1),
                description="Old merchant",
            ),
        ]
    ).merchant_spending_summary(
        as_of=date(2026, 6, 10),
        start_date=date(2026, 4, 1),
        end_date=date(2026, 6, 10),
    )

    assert [item["merchant_key"] for item in out["merchants"]] == [
        "netflix",
        "starbucks central",
    ]
    assert [item["rank"] for item in out["merchants"]] == [1, 2]
    assert out["merchants"][0]["total_amount"] == "176.00"
    assert out["merchants"][1]["total_amount"] == "50.00"
    assert out["merchants"][0]["is_repeated"] is True
    assert out["merchants"][1]["is_repeated"] is True
    assert out["next_cursor"] is None
    assert out["query_scope"]["as_of"] == "2026-06-10"
    assert out["query_scope"]["start_date"] == "2026-04-01"


@pytest.mark.asyncio
async def test_merchant_summary_cursor_pages_one_complete_ranked_sequence() -> None:
    service = _service(
        transactions=[
            _tx("hkd-large", amount="100", description="Large HKD"),
            _tx("hkd-small-1", amount="10", description="Small HKD"),
            _tx("hkd-small-2", amount="10", description="Small HKD"),
            _tx("usd-large", amount="50", currency="USD", description="Large USD"),
            _tx("usd-small-1", amount="5", currency="USD", description="Small USD"),
            _tx("usd-small-2", amount="5", currency="USD", description="Small USD"),
        ]
    )
    first = await service.merchant_spending_summary(
        as_of=date(2026, 6, 10),
        start_date=date(2026, 4, 1),
        limit=2,
    )
    second = await service.merchant_spending_summary(
        as_of=date(2026, 6, 10),
        start_date=date(2026, 4, 1),
        cursor=first["next_cursor"],
        limit=2,
    )

    assert [
        (item["currency"], item["merchant_key"]) for item in first["merchants"]
    ] == [
        ("HKD", "large hkd"),
        ("HKD", "small hkd"),
    ]
    assert [
        (item["currency"], item["merchant_key"]) for item in second["merchants"]
    ] == [
        ("USD", "large usd"),
        ("USD", "small usd"),
    ]
    assert first["next_cursor"]
    assert first["has_more"] is True
    assert second["next_cursor"] is None
    assert second["has_more"] is False
    assert first["scope_fingerprint"] != second["scope_fingerprint"]
    assert (
        first["query_scope"]["query_fingerprint"]
        == second["query_scope"]["query_fingerprint"]
    )


@pytest.mark.asyncio
async def test_merchant_summary_does_not_merge_distinct_numeric_descriptors() -> None:
    out = await _service(
        transactions=[
            _tx("store-1", amount="10", description="7-Eleven 1234"),
            _tx("store-2", amount="20", description="7-Eleven 5678"),
        ]
    ).merchant_spending_summary(
        as_of=date(2026, 6, 10),
        start_date=date(2026, 4, 1),
    )

    assert [item["merchant_key"] for item in out["merchants"]] == [
        "7 eleven 5678",
        "7 eleven 1234",
    ]


@pytest.mark.asyncio
async def test_recent_spending_filters_by_category_names_for_food_samples() -> None:
    rows = [
        _tx(
            "lunch",
            amount="96.00",
            description="Pret lunch",
            category_id="cat-dining",
            category_name="Dining",
        ),
        _tx(
            "coffee",
            amount="36.00",
            description="Office coffee",
            category_id="cat-coffee",
            category_name="Coffee",
        ),
        _tx(
            "grocery",
            amount="365.00",
            description="Meal prep groceries",
            category_id="cat-groceries",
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

    out = await _service(
        transactions=rows,
        categories=[
            {"id": "cat-dining", "name": "Dining", "full_path": "Dining"},
            {"id": "cat-coffee", "name": "Coffee", "full_path": "Coffee"},
            {
                "id": "cat-groceries",
                "name": "Groceries",
                "full_path": "Groceries",
            },
            {"id": "cat-transport", "name": "Transport", "full_path": "Transport"},
        ],
    ).recent_spending(
        start_date=date(2026, 5, 10),
        end_date=date(2026, 6, 10),
        limit=100,
        category_names=["Dining", "Groceries", "Coffee"],
    )

    assert [item["id"] for item in out["items"]] == ["lunch", "grocery", "coffee"]
    assert out["total"] == 3
    assert out["currency_totals"] == [{"currency": "HKD", "amount": 497.0, "count": 3}]


@pytest.mark.asyncio
async def test_accounts_summary_keeps_statement_facts_in_the_statement_read() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
                "is_liquid": False,
                "posted_balance": Decimal("-1200.00"),
                "current_balance": Decimal("-1200.00"),
                "opening_balance_as_of": date(2026, 5, 4),
                "last_activity_date": date(2026, 6, 9),
                "include_net_worth": True,
                "card_network": "visa",
                "credit_card": {
                    "payment_due_day": 25,
                    "installment_outstanding_amount": Decimal("250.00"),
                    "next_statement_amount": 1200.0,
                    "next_statement_cycle_end": "2026-06-18",
                },
            }
        ]
    ).accounts_summary()
    LedgerAccountsReadResponse.model_validate(out)

    assert "credit_card_repayment_summaries" not in out
    assert "repayment_summary" not in out["accounts"][0]
    account = out["accounts"][0]
    assert account["current_balance"] == -1200.0
    assert account["installment_outstanding_amount"] == 250.0
    assert account["opening_balance_as_of"] == "2026-05-04"
    assert account["last_activity_date"] == "2026-06-09"


def test_accounts_read_allows_existing_account_to_fund_a_goal() -> None:
    from vestry.application.services.ledger_read_contract import LedgerAccountReadItem

    item = LedgerAccountReadItem.model_validate(
        {
            "id": "account-existing",
            "name": "Fixed deposit",
            "type": "asset",
            "currency_code": "HKD",
            "posted_balance": Decimal("10000.00"),
            "current_balance": Decimal("10000.00"),
            "include_net_worth": True,
            "is_system": False,
            "system_purpose": None,
            "managed_by_goal_id": "goal-1",
        }
    )

    assert item.managed_by_goal_id == "goal-1"
    assert item.system_purpose is None


@pytest.mark.asyncio
async def test_subscriptions_summary_uses_conservative_duplicate_groups() -> None:
    out = await _service(
        categories=[{"id": "cat", "name": "Media", "full_path": "Services / Media"}],
        subscriptions=[
            {
                "id": "sub-1",
                "category_id": "cat",
                "name": "Netflix",
                "source_url": "https://www.netflix.com/account",
                "amount": 88.0,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": True,
                "account_id": "card-1",
            },
            {
                "id": "sub-2",
                "name": "Netflix Premium",
                "source_url": "https://netflix.com/billing",
                "amount": 89.0,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": True,
                "account_id": "card-1",
            },
            {
                "id": "paused-plan",
                "name": "Paused plan",
                "amount": 17.0,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": False,
            },
            {
                "id": "sub-3",
                "name": "Netflix USD",
                "source_url": "https://netflix.com/us",
                "amount": 89.0,
                "currency": "USD",
                "schedule": {"frequency": "monthly"},
                "active": True,
                "account_id": "card-1",
            },
        ],
        accounts=[
            {
                "id": "card-1",
                "name": "Citi PremierMiles",
                "type": "credit_card",
                "card_network": "mastercard",
                "card_last4": "5678",
            }
        ],
    ).subscriptions_summary(as_of=date(2026, 6, 10), active_only=False)
    LedgerSubscriptionsReadResponse.model_validate(out)

    assert len(out["duplicate_groups"]) == 1
    assert [row["id"] for row in out["duplicate_groups"][0]["subscriptions"]] == [
        "sub-1",
        "sub-2",
    ]
    assert out["subscriptions"][0]["card_network"] == "mastercard"
    assert out["subscriptions"][0]["card_last4"] == "5678"
    assert out["state_counts"] == {"active": 3, "paused": 1}
    with pytest.raises(ValueError, match="state counts"):
        LedgerSubscriptionsReadResponse.model_validate(
            {**out, "state_counts": {"active": 4, "paused": 0}},
        )
    assert out["frequency_currency_totals"] == [
        {
            "active": False,
            "frequency": "monthly",
            "currency": "HKD",
            "amount": 17.0,
            "count": 1,
        },
        {
            "active": True,
            "frequency": "monthly",
            "currency": "HKD",
            "amount": 177.0,
            "count": 2,
        },
        {
            "active": True,
            "frequency": "monthly",
            "currency": "USD",
            "amount": 89.0,
            "count": 1,
        },
    ]


@pytest.mark.asyncio
async def test_card_statement_preview_uses_pure_forecast() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
                "is_liquid": False,
                "posted_balance": Decimal("-1200.00"),
                "current_balance": Decimal("-1200.00"),
                "include_net_worth": True,
                "card_network": "visa",
                "card_last4": "4242",
                "credit_card": {
                    "payment_due_day": 25,
                    "next_statement_amount": 1200.0,
                    "next_statement_new_charges": 300.0,
                    "next_statement_previous_balance": 1000.0,
                    "next_statement_payments_credits": 0.0,
                    "next_statement_balance": 1300.0,
                    "next_statement_paid_amount": 100.0,
                    "next_statement_cycle_start": "2026-05-18",
                    "next_statement_cycle_end": "2026-06-18",
                },
            }
        ]
    ).card_statement_preview()
    LedgerCardStatementReadResponse.model_validate(out)

    assert out["cards"][0]["forecast"]["statement_amount"] == 1200.0
    forecast = out["cards"][0]["forecast"]
    assert (
        forecast["previous_balance"]
        + forecast["new_charges"]
        - forecast["payments_credits"]
    ) == forecast["statement_balance"]
    assert forecast["statement_balance"] - forecast["paid_amount"] == 1200.0
    assert out["cards"][0]["pending_statement"] is None
    assert out["cards"][0]["card_network"] == "visa"
    assert out["cards"][0]["card_last4"] == "4242"


@pytest.mark.asyncio
async def test_upcoming_payments_merges_installments_and_subscriptions() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "iCloud",
                "amount": 28.0,
                "currency": "HKD",
                "schedule": {
                    "frequency": "monthly",
                    "revision_id": "rev-1",
                    "subscription_date": "2026-01-12",
                    "effective_from": "2026-06-01",
                    "timezone": "Asia/Hong_Kong",
                },
                "next_due_date": "2026-06-12",
                "pause_intervals": [],
                "occurrence_bindings": [],
                "account_id": "card-1",
                "category_id": "cat-cloud",
                "tags": ["Fixed Expenses"],
                "auto_post": True,
                "active": True,
            }
        ],
        installments=[
            {
                "id": "ins-1",
                "name": "Phone IPP",
                "installment_amount": 500.0,
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 12,
                "installments_paid": 4,
                "total_amount": 6000.0,
                "original_amount": 5940.0,
                "fee_per_period": 5.0,
                "start_date": "2026-02-09",
                "next_due_date": "2026-06-09",
                "account_id": "card-1",
                "status": "active",
                "category_id": "cat-cloud",
                "exclude_from_budget": True,
                "exclude_from_ei": True,
            }
        ],
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
                "card_network": "visa",
                "card_last4": "9876",
                "credit_card": {"statement_day": 18, "payment_due_day": 25},
            }
        ],
        categories=[
            {
                "id": "cat-cloud",
                "name": "Cloud services",
                "full_path": "Expense / Cloud services",
            }
        ],
    ).upcoming_payments(as_of=date(2026, 6, 10), horizon_days=40, include_overdue=True)

    assert [item["source_type"] for item in out["obligations"]] == [
        "installment",
        "subscription",
        "installment",
        "subscription",
    ]
    assert out["source_currency_totals"] == [
        {
            "source_type": "installment",
            "payment_effect": "debt_charge",
            "currency": "HKD",
            "amount": 1000.0,
            "count": 2,
        },
        {
            "source_type": "subscription",
            "payment_effect": "debt_charge",
            "currency": "HKD",
            "amount": 56.0,
            "count": 2,
        },
    ]
    assert out["query_scope"] == {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-06-10",
        "horizon_start": "2026-06-10",
        "horizon_date": "2026-07-20",
        "timezone": "Asia/Hong_Kong",
        "include_overdue": True,
        "source_types": ["card_statement", "installment", "subscription"],
        "scope_fingerprint": out["scope_fingerprint"],
    }
    installment, subscription, second_installment, second_subscription = out[
        "obligations"
    ]
    assert installment["occurrence_key"] == "installment:ins-1:5:2026-06-09"
    assert installment["status"] == "overdue"
    assert installment["account_name"] == "Visa"
    assert installment["account_type"] == "credit_card"
    assert installment["card_network"] == "visa"
    assert installment["card_last4"] == "9876"
    assert installment["detail_snapshot"]["remaining_payments"] == 8
    assert installment["detail_snapshot"]["exclude_from_budget"] is True
    assert installment["detail_snapshot"]["exclude_from_ei"] is True
    assert installment["detail_snapshot"]["category_id"] == "cat-cloud"
    assert installment["detail_snapshot"]["source_transaction_id"] is None
    assert "projected_payment_due_date" not in installment
    assert subscription["occurrence_key"] == ("subscription:sub-1:rev-1:2026-06-12")
    assert subscription["status"] == "upcoming"
    assert subscription["projected_statement_date"] == "2026-06-18"
    assert subscription["projected_payment_due_date"] == "2026-06-25"
    assert second_installment["projected_payment_due_date"] == "2026-07-25"
    assert "day_of_month" not in subscription["detail_snapshot"]["schedule"]
    assert subscription["detail_snapshot"]["tags"] == ["Fixed Expenses"]
    assert subscription["detail_snapshot"]["category_name"] == "Cloud services"
    assert subscription["detail_snapshot"]["category_path"] == (
        "Expense / Cloud services"
    )
    assert second_installment["occurrence_key"] == ("installment:ins-1:6:2026-07-09")
    assert second_subscription["occurrence_key"] == (
        "subscription:sub-1:rev-1:2026-07-12"
    )
    assert all(
        item["scope_fingerprint"] == out["scope_fingerprint"]
        for item in out["obligations"]
    )
    response = LedgerUpcomingPaymentsReadResponse.model_validate(out)
    assert response.obligations[0].detail_snapshot.payment_number == 5
    assert response.availability.state == "available"


@pytest.mark.asyncio
async def test_upcoming_installment_uses_contract_remainder_for_final_period() -> None:
    out = await _service(
        installments=[
            {
                "id": "ins-rounding",
                "name": "JPY plan",
                "installment_amount": 334,
                "currency": "JPY",
                "frequency": "monthly",
                "installments_total": 3,
                "installments_paid": 0,
                "total_amount": 1001,
                "original_amount": 1000,
                "fee_per_period": 0,
                "start_date": "2026-06-10",
                "next_due_date": "2026-06-10",
                "account_id": "card-jpy",
                "status": "active",
            }
        ],
        accounts=[
            {
                "id": "card-jpy",
                "name": "JPY card",
                "type": "credit_card",
                "currency_code": "JPY",
                "credit_card": {"statement_day": 18, "payment_due_day": 25},
            }
        ],
    ).upcoming_payments(as_of=date(2026, 6, 10), horizon_days=80, include_overdue=True)

    assert [item["amount"] for item in out["obligations"]] == [334.0, 334.0, 333.0]
    assert out["source_currency_totals"] == [
        {
            "source_type": "installment",
            "payment_effect": "debt_charge",
            "currency": "JPY",
            "amount": 1001.0,
            "count": 3,
        }
    ]


@pytest.mark.asyncio
async def test_upcoming_subscription_uses_payable_schedule_not_calendar_history() -> (
    None
):
    out = await _service(
        subscriptions=[
            {
                "id": "sub-revised",
                "name": "Monthly service",
                "amount": 108.0,
                "currency": "HKD",
                "schedule": {
                    "revision_id": "current",
                    "subscription_date": "2026-02-23",
                    "effective_from": "2026-09-09",
                    "timezone": "Asia/Hong_Kong",
                    "frequency": "monthly",
                },
                "pause_intervals": [],
                "occurrence_bindings": [
                    {
                        "occurrence_key": (
                            "subscription:sub-revised:previous:2026-09-23"
                        ),
                        "transaction_id": "already-posted",
                    },
                ],
                "account_id": "card-1",
                "active": True,
            }
        ],
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
            }
        ],
    ).upcoming_payments(
        as_of=date(2026, 11, 1),
        horizon_days=30,
        include_overdue=True,
        source_types=["subscription"],
    )
    assert [(item["due_date"], item["status"]) for item in out["obligations"]] == [
        ("2026-10-23", "overdue"),
        ("2026-11-23", "upcoming"),
    ]
    assert out["source_currency_totals"] == [
        {
            "source_type": "subscription",
            "payment_effect": "debt_charge",
            "currency": "HKD",
            "amount": 216.0,
            "count": 2,
        }
    ]


@pytest.mark.asyncio
async def test_upcoming_payments_rejects_incomplete_source_snapshots() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-missing-amount",
                "name": "Broken subscription",
                "currency": "HKD",
                "next_due_date": "2026-06-12",
                "active": True,
            }
        ],
        installments=[
            {
                "id": "ins-missing-tenor",
                "name": "Broken installment",
                "installment_amount": 500.0,
                "currency": "HKD",
                "next_due_date": "2026-06-12",
                "status": "active",
            }
        ],
    ).upcoming_payments(as_of=date(2026, 6, 10))

    assert out["obligations"] == []
    assert out["source_currency_totals"] == []
    assert out["availability"]["state"] == "unavailable"
    assert {issue["source_id"] for issue in out["availability"]["issues"]} == {
        "sub-missing-amount",
        "ins-missing-tenor",
    }
    assert all(
        issue["code"] == "invalid_source_snapshot"
        for issue in out["availability"]["issues"]
    )


@pytest.mark.asyncio
async def test_upcoming_payments_applies_source_filter_to_scope_and_projection() -> (
    None
):
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Visa",
                "type": "credit_card",
                "currency_code": "HKD",
            }
        ],
        subscriptions=[
            {
                "id": "sub-1",
                "name": "iCloud",
                "amount": 28.0,
                "currency": "HKD",
                "schedule": {
                    "frequency": "monthly",
                    "revision_id": "rev-1",
                    "subscription_date": "2026-01-12",
                    "effective_from": "2026-06-01",
                    "timezone": "Asia/Hong_Kong",
                },
                "next_due_date": "2026-06-12",
                "pause_intervals": [],
                "occurrence_bindings": [],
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
                "installments_total": 12,
                "installments_paid": 4,
                "next_due_date": "2026-06-12",
                "account_id": "card-1",
                "status": "active",
            }
        ],
    ).upcoming_payments(as_of=date(2026, 6, 10), source_types=["subscription"])

    assert [item["source_type"] for item in out["obligations"]] == ["subscription"]
    assert out["source_types"] == ["subscription"]
    assert out["query_scope"]["source_types"] == ["subscription"]
    assert out["availability"]["state"] == "available"


@pytest.mark.asyncio
async def test_upcoming_payments_excludes_suppressed_and_open_card_statements() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Pulse CNY",
                "type": "credit_card",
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
    ).upcoming_payments(as_of=date(2026, 6, 10), horizon_days=40, include_overdue=True)

    assert out["obligations"] == []
    assert out["source_currency_totals"] == []


@pytest.mark.asyncio
async def test_upcoming_payments_keeps_naturally_closed_active_statement() -> None:
    out = await _service(
        accounts=[
            {
                "id": "card-1",
                "name": "Pulse CNY",
                "type": "credit_card",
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
                    "paid_amount": 0.0,
                    "remaining_due": 282.0,
                    "source": "derived",
                    "is_confirmed": False,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "unpaid",
                    "payment_attribution_basis": "posting_date",
                    "reminder_state": "overdue",
                    "reminder_reason": "positive_remaining_after_due_date",
                    "recommendation_allowed": True,
                },
                {
                    "id": "closed-100",
                    "closing_date": "2026-05-25",
                    "due_date": "2026-06-15",
                    "statement_balance": 382.0,
                    "minimum_payment_due": 20.0,
                    "paid_amount": 0.0,
                    "remaining_due": 382.0,
                    "source": "derived",
                    "is_confirmed": True,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "unpaid",
                    "payment_attribution_basis": "posting_date",
                    "reminder_state": "upcoming",
                    "reminder_reason": "positive_remaining_before_due_date",
                    "recommendation_allowed": True,
                },
            ]
        },
    ).upcoming_payments(as_of=date(2026, 6, 10), horizon_days=7, include_overdue=True)

    obligation = out["obligations"][0]
    assert obligation["source_type"] == "card_statement"
    assert obligation["source_id"] == "closed-282"
    assert obligation["occurrence_key"] == ("card_statement:closed-282:2026-06-08")
    assert obligation["name"] == "Pulse CNY statement"
    assert obligation["amount"] == 282.0
    assert obligation["account_name"] == "Pulse CNY"
    assert obligation["status"] == "overdue"
    assert obligation["detail_snapshot"] == {
        "source_status": "overdue",
        "statement_id": "closed-282",
        "settlement_remaining_due": 282.0,
        "remaining_due": 282.0,
        "statement_balance": 282.0,
        "minimum_payment_due": 282.0,
        "paid_amount": 0.0,
        "closing_date": "2026-05-18",
        "is_confirmed": False,
        "cycle_state": "naturally_closed",
        "obligation_state": "unpaid",
        "reminder_reason": "positive_remaining_after_due_date",
        "amount_kind": "settlement_remaining_due",
    }
    second = out["obligations"][1]
    assert second["occurrence_key"] == ("card_statement:closed-100:2026-06-15")
    assert second["status"] == "upcoming"
    assert second["amount"] == 100.0
    response = LedgerUpcomingPaymentsReadResponse.model_validate(out)
    assert response.obligations[1].detail_snapshot.amount_kind == (
        "incremental_statement_remaining_due"
    )


@pytest.mark.asyncio
async def test_payment_occurrences_maps_subscription_posted_due_and_overdue() -> None:
    out = await _service(
        subscriptions=[
            {
                "id": "sub-1",
                "name": "Readwise",
                "amount": 6.5,
                "currency": "USD",
                "schedule": {
                    "frequency": "monthly",
                    "effective_from": "2026-04-08",
                    "timezone": "Asia/Hong_Kong",
                },
                "account_id": "card-1",
                "category_id": "cat-software",
                "tags": ["Fixed Expenses"],
                "active": True,
                "occurrences": [
                    {
                        "subscription_id": "sub-1",
                        "subscription_name": "Readwise",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-04-08",
                        "schedule_revision_id": "rev-1",
                        "due_date": "2026-04-08",
                        "status": "posted",
                        "transaction_id": None,
                        "amount": 6.5,
                        "currency": "USD",
                        "account_id": "card-1",
                        "category_id": "cat-software",
                        "tags": ["Fixed Expenses"],
                    },
                    {
                        "subscription_id": "sub-1",
                        "subscription_name": "Readwise",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-05-08",
                        "schedule_revision_id": "rev-1",
                        "due_date": "2026-05-08",
                        "status": "overdue",
                        "transaction_id": None,
                        "amount": 6.5,
                        "currency": "USD",
                        "account_id": "card-1",
                        "category_id": "cat-software",
                        "tags": ["Fixed Expenses"],
                    },
                    {
                        "subscription_id": "sub-1",
                        "subscription_name": "Readwise",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-06-08",
                        "schedule_revision_id": "rev-1",
                        "due_date": "2026-06-08",
                        "status": "posted",
                        "transaction_id": None,
                        "amount": 6.5,
                        "currency": "USD",
                        "account_id": "card-1",
                        "category_id": "cat-software",
                        "tags": ["Fixed Expenses"],
                    },
                    {
                        "subscription_id": "sub-1",
                        "subscription_name": "Readwise",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-07-08",
                        "schedule_revision_id": "rev-1",
                        "due_date": "2026-07-08",
                        "status": "upcoming",
                        "transaction_id": None,
                        "amount": 6.5,
                        "currency": "USD",
                        "account_id": "card-1",
                        "category_id": "cat-software",
                        "tags": ["Fixed Expenses"],
                    },
                ],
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
                "account_id": "card-1",
                "active": True,
                "occurrences": [
                    {
                        "subscription_id": "sub-1",
                        "subscription_name": "iCloud",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-06-08",
                        "schedule_revision_id": "rev-1",
                        "due_date": "2026-06-08",
                        "status": "upcoming",
                        "transaction_id": None,
                        "amount": 28,
                        "currency": "HKD",
                        "account_id": "card-1",
                        "category_id": None,
                        "tags": [],
                    }
                ],
            }
        ],
    )

    due = await svc.payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 8),
    )
    overdue = await svc.payment_occurrences(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        as_of=date(2026, 6, 10),
    )

    assert due["items"][0]["status"] == "due"
    assert overdue["items"][0]["status"] == "overdue"
    assert due["as_of"] == "2026-06-08"
    assert overdue["as_of"] == "2026-06-10"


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
                "installments_total": 6,
                "installments_paid": 2,
                "start_date": "2026-04-01",
                "next_due_date": "2026-06-01",
                "account_id": "card-1",
                "category_id": "cat-device",
                "tags": ["Fixed Expenses"],
                "status": "active",
                "schedule": [
                    {
                        "sequence": number,
                        "due_date": f"2026-{number + 3:02d}-01",
                        "total": "500.00",
                        "currency": "HKD",
                        "account_id": "card-1",
                        "category_id": "cat-device",
                        "tags": ["Fixed Expenses"],
                    }
                    for number in range(1, 7)
                ],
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
        ("2026-04-01", "posted", 1, 6),
        ("2026-05-01", "posted", 2, 6),
        ("2026-06-01", "overdue", 3, 6),
        ("2026-07-01", "due", 4, 6),
        ("2026-08-01", "due", 5, 6),
        ("2026-09-01", "due", 6, 6),
    ]
    assert all(item["source_type"] == "installment" for item in items)
    assert items[2]["transaction_id"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "cancelled", "needs_repair"])
async def test_payment_occurrences_use_projected_schedule(status) -> None:
    # Repository schedules retain period-specific dates, amounts and accounts
    # after amendment. Consumers must not reconstruct them from current terms.
    entries = [
        {
            "sequence": 1,
            "due_date": "2026-06-03",
            "total": "40.00",
            "currency": "HKD",
            "account_id": "original-card",
            "category_id": "original-category",
            "tags": ["original"],
        },
        {
            "sequence": 2,
            "due_date": "2026-07-19",
            "total": "60.00",
            "currency": "HKD",
            "account_id": "new-card",
            "category_id": None,
            "tags": [],
        },
    ]
    out = await _service(
        installments=[
            {
                "id": "amended",
                "name": "Amended installment",
                "status": status,
                "installments_total": 2,
                "installments_paid": 1,
                "start_date": "2026-06-01",
                "frequency": "monthly",
                "currency": "HKD",
                "total_amount": "100.00",
                "installment_amount": "50.00",
                "account_id": "new-card",
                "schedule": [] if status == "needs_repair" else entries,
            }
        ]
    ).payment_occurrences(start_date=date(2026, 6, 1), end_date=date(2026, 7, 31))
    items = out["items"]
    expected = entries if status == "active" else entries[:1]
    if status == "needs_repair":
        expected = []
    assert [
        (
            item["occurrence_date"],
            item["amount"],
            item["account_id"],
            item["category_id"],
            item["tags"],
        )
        for item in items
    ] == [
        (
            entry["due_date"],
            Decimal(entry["total"]),
            entry["account_id"],
            entry["category_id"],
            entry["tags"],
        )
        for entry in expected
    ]


@pytest.mark.parametrize(
    ("amount", "currency", "expected"),
    [
        (Decimal("123"), "JPY", Decimal("123")),
        (Decimal("1.234"), "KWD", Decimal("1.234")),
        (Decimal("1.2345"), "CLF", Decimal("1.2345")),
    ],
)
def test_ledger_read_amounts_preserve_iso_minor_units(
    amount: Decimal,
    currency: str,
    expected: Decimal,
) -> None:
    assert LedgerReadService._normalize_amount(amount, currency) == expected


def test_ledger_read_amounts_reject_excess_currency_precision() -> None:
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        LedgerReadService._normalize_amount(Decimal("1.1"), "JPY")


@pytest.mark.parametrize(
    "model",
    [
        LedgerAccountsReadResponse,
        LedgerMerchantSpendingSummaryResponse,
        LedgerSubscriptionsReadResponse,
        LedgerCardStatementHistoryReadResponse,
        LedgerCreditCardPaymentOptionsReadResponse,
        LedgerUpcomingPaymentsReadResponse,
    ],
)
def test_domain_result_schemas_exclude_transport_envelopes(model) -> None:
    schema = model.model_json_schema()
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert {"tool_name", "evidence"}.isdisjoint(schema["properties"])
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        model.model_validate({"unexpected": True})


def test_ledger_accounts_contract_rejects_count_drift() -> None:
    with pytest.raises(ValueError, match="count does not match"):
        LedgerAccountsReadResponse.model_validate(
            {
                "query_scope": scope_payload_with_fingerprint(
                    {
                        "ledger_id": "ledger-test",
                        "entity_scope": "ledger:ledger-test",
                        "as_of": "2026-06-10",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
                "accounts": [],
                "count": 1,
            },
        )


def test_credit_card_payment_options_contract_accepts_its_own_json_dump() -> None:
    """The runtime re-validates the handler's mode="json" dump; the contract
    must recognize its own serialized Decimal form, open cycles included."""

    from decimal import Decimal

    from vestry.attribution.scope import scope_fingerprint as compute_scope_fingerprint

    scope_payload = {
        "ledger_id": "ledger-test",
        "entity_scope": "account:card-1",
        "account_id": "card-1",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "source_types": ["credit_card_statement", "asset_account"],
    }
    scope = {
        **scope_payload,
        "scope_fingerprint": compute_scope_fingerprint(scope_payload),
    }
    payload = {
        "availability": {"state": "available", "reason": None, "issues": []},
        "query_scope": scope,
        "scope_fingerprint": scope["scope_fingerprint"],
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "cards": [
            {
                "account_id": "card-1",
                "account_name": "Visa Gold",
                "card_network": "visa",
                "card_last4": "4242",
                "currency": "HKD",
                "default_funding_account_id": "cash-1",
                "payable_statements": [
                    {
                        "statement_id": "open-1",
                        "closing_date": "2026-06-30",
                        "due_date": "2026-07-10",
                        "statement_balance": Decimal("3200.50"),
                        "remaining_due": Decimal("3200.50"),
                        "minimum_payment_due": Decimal("0.00"),
                        "paid_amount": Decimal("0.00"),
                        "cash_paid_amount": Decimal("0.00"),
                        "cycle_state": "open",
                        "obligation_state": "forecast",
                        "payment_attribution_basis": "posting_date",
                        "reminder_state": "not_eligible",
                        "reminder_reason": "open_cycle_forecast",
                        "recommendation_allowed": False,
                        "payment_eligible": True,
                        "is_confirmed": False,
                        "payment_snapshot_fingerprint": "a" * 64,
                    }
                ],
            }
        ],
        "card_count": 1,
        "funding_accounts": [
            {
                "account_id": "cash-1",
                "account_name": "HSBC current",
                "currency": "HKD",
                "current_balance": Decimal("5000.00"),
            }
        ],
        "funding_account_count": 1,
    }

    first = LedgerCreditCardPaymentOptionsReadResponse.model_validate(
        payload
    ).model_dump(mode="json")
    second = LedgerCreditCardPaymentOptionsReadResponse.model_validate(
        first
    ).model_dump(mode="json")

    assert second == first
    statement = second["cards"][0]["payable_statements"][0]
    assert statement["cycle_state"] == "open"
    assert statement["obligation_state"] == "forecast"


@pytest.mark.asyncio
@pytest.mark.parametrize("include_known", [False, True])
async def test_repair_needed_plan_is_reported_as_an_unknown_obligation(include_known):
    from tests.support.installments import plan

    broken = plan("needs_repair")
    broken["repair_reason"] = "Missing fee schedule"
    rows = [broken, plan("completed"), plan("cancelled")]
    if include_known:
        known = plan("active")
        known.update(total_amount=300.0, installment_amount=100.0, installments_total=3)
        rows.append(known)
    out = await _service(
        installments=rows,
        accounts=[{"id": "card", "name": "Card", "type": "credit_card"}],
    ).upcoming_payments(
        as_of=date(2029, 1, 1),
        horizon_days=0,
        source_types=["installment"],
    )
    response = LedgerUpcomingPaymentsReadResponse.model_validate(out)
    assert response.count == int(include_known)
    assert response.availability.state == (
        "partial" if include_known else "unavailable"
    )
    assert [(i.source_id, i.code) for i in response.availability.issues] == [
        ("needs_repair", "installment_needs_repair"),
    ]
    assert "Missing fee schedule" in response.availability.issues[0].reason


@pytest.mark.asyncio
async def test_cash_and_debt_charge_totals_remain_separate_through_evidence():
    from vestry.application.services.ledger_evidence import (
        extract_upcoming_payments_read_evidence,
    )

    subscriptions = [
        {
            "id": account,
            "name": account,
            "amount": amount,
            "currency": "HKD",
            "account_id": account,
            "active": True,
            "schedule": {
                "frequency": "monthly",
                "revision_id": "rev",
                "subscription_date": "2026-06-10",
                "effective_from": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
            },
            "pause_intervals": [],
            "occurrence_bindings": [],
        }
        for account, amount in [
            ("bank", 100),
            ("card", 200),
            ("loan", 300),
            ("missing", 400),
        ]
    ]
    out = await _service(
        subscriptions=subscriptions,
        accounts=[
            {"id": name, "name": name, "type": kind}
            for name, kind in [
                ("bank", "asset"),
                ("card", "credit_card"),
                ("loan", "liability"),
            ]
        ],
    ).upcoming_payments(
        as_of=date(2026, 6, 10), horizon_days=0, source_types=["subscription"]
    )
    response = LedgerUpcomingPaymentsReadResponse.model_validate(out)
    assert {r.payment_effect: r.amount for r in response.source_currency_totals} == {
        "cash_payment": 100,
        "debt_charge": 500,
    }
    assert response.availability.state == "partial"
    assert response.availability.issues[0].source_id == "missing"
    evidence = extract_upcoming_payments_read_evidence(out)
    totals = [
        e
        for e in evidence
        if e.locator.startswith("source_currency_totals")
        and e.locator.endswith(".amount")
    ]
    assert len(totals) == 2
    debt = next(e for e in totals if e.metadata["payment_effect"] == "debt_charge")
    assert len(debt.derivation.inputs) == 2


@pytest.mark.asyncio
async def test_upcoming_statement_state_uses_query_date_not_service_clock() -> None:
    service = _service(
        accounts=[
            {
                "id": "card",
                "name": "Card",
                "type": "credit_card",
                "currency_code": "HKD",
                "credit_card": {"statement_day": 18, "payment_due_day": 25},
            }
        ]
    )
    dates = []

    class Statements:
        async def list_statements(self, _account_id, *, as_of):
            dates.append(as_of)
            return []

    service._statement_repo = Statements()
    await service.upcoming_payments(
        as_of=date(2026, 5, 1), horizon_days=20, source_types=["card_statement"]
    )
    assert dates == [date(2026, 5, 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("has_known_statement", [True, False])
async def test_payment_options_preserve_known_cards_with_missing_calendar(
    has_known_statement,
):
    cards = [
        {
            "id": "known",
            "name": "Known",
            "type": "credit_card",
            "currency_code": "HKD",
            "credit_card": {"statement_day": 18, "payment_due_day": 25},
        },
        {
            "id": "missing",
            "name": "Missing calendar",
            "type": "credit_card",
            "currency_code": "HKD",
            "credit_card": {},
        },
    ]
    known = {
        "id": "statement",
        "manually_closed": False,
        "closing_date": "2026-05-18",
        "due_date": "2026-06-25",
        "statement_balance": "100",
        "remaining_due": "100",
        "cash_paid_amount": "0",
        "minimum_payment_due": "10",
        "paid_amount": "0",
        "is_confirmed": True,
        "cycle_state": "naturally_closed",
        "obligation_state": "unpaid",
    }
    service = _service(
        accounts=cards,
        statements_by_account={"known": [known] if has_known_statement else []},
    )
    result = await service.credit_card_payment_options()
    assert result["availability"]["state"] == (
        "partial" if has_known_statement else "unavailable"
    )
    assert result["availability"]["issues"][0]["source_id"] == "missing"
    assert len(result["cards"][0]["payable_statements"]) == int(has_known_statement)
    if has_known_statement:
        assert result["cards"][0]["payable_statements"][0]["remaining_due"] == 100.0


@pytest.mark.asyncio
async def test_assistant_statement_scope_omits_user_handled_and_excluded_forecasts():
    """Statement reads and payment options share this source boundary."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    rows = [
        {
            "id": "handled",
            "closing_date": "2026-09-18",
            "manually_closed": True,
            "cycle_state": "naturally_closed",
            "remaining_due": Decimal("507.85"),
            "planned_payment_amount": Decimal("507.85"),
        },
        {
            "id": "excluded-forecast",
            "closing_date": "2026-11-18",
            "manually_closed": False,
            "cycle_state": "open",
            "remaining_due": Decimal("507.85"),
            "planned_payment_amount": Decimal("0"),
        },
        {
            "id": "active",
            "closing_date": "2026-10-08",
            "manually_closed": False,
            "cycle_state": "naturally_closed",
            "remaining_due": Decimal("120.88"),
            "planned_payment_amount": Decimal("120.88"),
        },
        {
            "id": "new-forecast",
            "closing_date": "2026-10-18",
            "manually_closed": False,
            "cycle_state": "open",
            "remaining_due": Decimal("12"),
            "planned_payment_amount": Decimal("12"),
        },
    ]
    service = object.__new__(LedgerReadService)
    service._statement_repo = SimpleNamespace(
        list_statements=AsyncMock(return_value=rows)
    )
    visible = await service._assistant_card_statements("card", as_of=date(2026, 10, 10))
    assert [row["id"] for row in visible] == ["active", "new-forecast"]
    assert rows[0]["remaining_due"] == Decimal("507.85")
    rows[0]["manually_closed"] = False
    visible = await service._assistant_card_statements("card", as_of=date(2026, 10, 10))
    assert visible[0]["id"] == "handled"


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [None, 2000])
async def test_merchant_relation_returns_every_requested_group(limit):
    result = await _service(
        transactions=[
            _tx(f"t{i}", amount="10", description=f"Merchant {i}") for i in range(2000)
        ]
    ).merchant_spending_summary(
        as_of=date(2026, 6, 10),
        start_date=date(2026, 6, 1),
        limit=limit,
    )
    parsed = LedgerMerchantSpendingSummaryResponse.model_validate(result)
    assert parsed.returned_merchant_count == parsed.merchant_count == 2000
    assert not parsed.has_more and parsed.next_cursor is None
    assert parsed.query_scope.limit == limit
    assert parsed.query_scope.relation == "merchant"
    assert sum(Decimal(row.total_amount) for row in parsed.merchants) == Decimal(
        "20000"
    )


@pytest.mark.asyncio
async def test_subscription_classification_uses_leaf_identity_not_product_name():
    service = _service(
        subscriptions=[
            {
                "id": "s1",
                "name": "RIZE",
                "amount": 10,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": True,
                "category_id": "software",
            },
            {
                "id": "s2",
                "name": "RIZE",
                "amount": 20,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": True,
                "category_id": "fitness",
            },
            {
                "id": "s3",
                "name": "Unknown",
                "amount": 1,
                "currency": "HKD",
                "schedule": {"frequency": "monthly"},
                "active": True,
            },
        ],
        categories=[
            {"id": "software", "name": "Tools", "full_path": "Work / Tools"},
            {"id": "fitness", "name": "Tools", "full_path": "Fitness / Tools"},
        ],
    )
    result = await service.subscriptions_summary(as_of=date(2026, 10, 15))
    assert [r["category_path"] for r in result["subscriptions"]] == [
        "Work / Tools",
        "Fitness / Tools",
        None,
    ]
    assert [r["category_name"] for r in result["subscriptions"]] == [
        "Tools",
        "Tools",
        None,
    ]
    LedgerSubscriptionsReadResponse.model_validate(result)
