"""Read-only ledger snapshots for chat tools and API endpoints."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, Literal
from urllib.parse import urlparse

from vestry.application.services.credit_card_payment import (
    credit_card_payment_snapshot_fingerprint,
    is_credit_card_statement_payment_eligible,
    read_credit_card_assistant_state,
)
from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
    scheduled_due_date,
    scheduled_installment_amount,
)
from vestry.application.services.ledger_read_contract import LedgerStatementHistoryItem
from vestry.application.services.ledger_transaction_query_contract import (
    LedgerTransactionQueryArgumentError,
    decode_ledger_transaction_cursor,
    encode_ledger_transaction_cursor,
    make_ledger_transaction_query_scope,
    validate_ledger_transaction_query_result,
)
from vestry.application.services.merchant_spending_query_contract import (
    decode_merchant_spending_cursor,
    encode_merchant_spending_cursor,
)
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.business_date import (
    DEFAULT_LEDGER_TIMEZONE,
    get_actor_timezone,
    ledger_business_date,
)
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.merchant_normalization import (
    is_generic_merchant_key,
    normalize_merchant_key,
)
from vestry.ledger.payment_obligations import (
    ObligationProjectionIssue,
    ObligationQueryScope,
    ObligationSourceType,
    PaymentObligation,
    availability_payload,
    project_card_statement_obligation,
    project_installment_obligations,
    project_subscription_obligations,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import (
    LedgerTransactionRepository,
    MerchantExpenseRow,
)
from vestry.ledger.services.credit_card_statements import (
    CardCycle,
    compute_due_date,
    current_open_cycle,
    statement_cycles,
)
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)
from vestry.ledger.transaction_query import (
    TRANSACTION_FRONTIER_ALGORITHM,
    LedgerTransactionQueryRequest,
)
from vestry.market.tools import MarketDataProvider

SpendingPeriod = Literal["this_week", "recent"]


@dataclass(slots=True)
class _MerchantAccumulator:
    total: Decimal = Decimal("0")
    count: int = 0
    minimum: Decimal | None = None
    maximum: Decimal | None = None
    first_date: date | None = None
    last_date: date | None = None
    label: str | None = None

    def add(self, row: MerchantExpenseRow) -> None:
        amount = abs(row.amount)
        self.total += amount
        self.count += 1
        self.minimum = amount if self.minimum is None else min(self.minimum, amount)
        self.maximum = amount if self.maximum is None else max(self.maximum, amount)
        self.first_date = (
            row.date if self.first_date is None else min(self.first_date, row.date)
        )
        self.last_date = (
            row.date if self.last_date is None else max(self.last_date, row.date)
        )
        candidate = row.description.strip()
        if candidate and (
            self.label is None
            or (len(candidate), candidate.casefold())
            < (len(self.label), self.label.casefold())
        ):
            self.label = candidate

    def merchant_label(self, fallback: str) -> str:
        return self.label or fallback


class LedgerReadService:
    """Deterministic read facade for finance questions in chat and REST."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        transaction_repo: LedgerTransactionRepository | None = None,
        account_repo: LedgerAccountRepository | None = None,
        category_repo: LedgerCategoryRepository | None = None,
        subscription_repo: LedgerSubscriptionRepository | None = None,
        installment_repo: LedgerInstallmentRepository | None = None,
        statement_repo: CreditCardStatementRepository | None = None,
        today_provider: Callable[[], date] | None = None,
    ) -> None:
        self._transaction_repo = transaction_repo or LedgerTransactionRepository(
            market_data_provider=market_data_provider
        )
        self._account_repo = account_repo or LedgerAccountRepository(
            market_data_provider=market_data_provider
        )
        self._category_repo = category_repo or LedgerCategoryRepository()
        self._subscription_repo = subscription_repo or LedgerSubscriptionRepository(
            market_data_provider=market_data_provider
        )
        self._installment_repo = installment_repo or LedgerInstallmentRepository(
            market_data_provider=market_data_provider
        )
        self._statement_repo = statement_repo or CreditCardStatementRepository()
        self._today_provider = today_provider or ledger_business_date

    def _today(self) -> date:
        return self._today_provider()

    @staticmethod
    def _required_currency(value: Any, *, source: str) -> str:
        currency = str(value or "").strip().upper()
        if not currency:
            raise RuntimeError(f"{source} currency is missing")
        return currency

    async def recent_spending(
        self,
        *,
        limit: int = 20,
        start_date: date | None = None,
        end_date: date | None = None,
        account_id: str | None = None,
        category_id: str | None = None,
        category_names: list[str] | None = None,
        match_query: str | None = None,
        period: SpendingPeriod = "this_week",
    ) -> dict[str, Any]:
        safe_limit = max(1, min(int(limit), 100))
        today = self._today()
        mode: SpendingPeriod = "recent" if period == "recent" else "this_week"
        effective_start = start_date
        effective_end = end_date
        if effective_start is None and effective_end is None and mode == "this_week":
            effective_start = today - timedelta(days=today.weekday())
            effective_end = today
        category_ids = await self._recent_spending_category_ids(
            category_id=category_id,
            category_names=category_names,
        )
        normalized_match_query = str(match_query or "").strip() or None
        query_result = await self.query_transactions(
            as_of=today,
            start_date=effective_start,
            end_date=effective_end or today,
            transaction_types=["expense"],
            text_query=normalized_match_query,
            text_match="fuzzy" if normalized_match_query else "contains",
            account_ids_any=[account_id] if account_id else None,
            category_ids_any=category_ids,
            sort_by="relevance" if normalized_match_query else "transaction_date",
            sort_direction="desc",
            limit=safe_limit,
        )
        spending = [
            {
                "id": item["transaction_id"],
                "amount": float(Decimal(str(item["amount"]))),
                **{
                    key: item.get(key)
                    for key in (
                        "currency",
                        "transaction_date",
                        "description",
                        "source_account_id",
                        "source_account",
                        "destination_account_id",
                        "destination_account",
                        "account_id",
                        "account_name",
                        "card_network",
                        "card_last4",
                        "category_id",
                        "category",
                        "tags",
                    )
                },
            }
            for item in query_result.get("items") or []
            if isinstance(item, dict)
        ]

        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[str, int] = defaultdict(int)
        for item in spending:
            currency = str(item.get("currency") or "").upper()
            totals[currency] += Decimal(str(item.get("amount") or 0))
            counts[currency] += 1
        query_scope = query_result.get("query_scope")
        scope = query_scope if isinstance(query_scope, dict) else {}
        match_meta = (
            {
                "query": normalized_match_query,
                "strategy": "canonical_transaction_query_fuzzy",
                "matched_count": int(query_result.get("matched_count") or 0),
                "matched_terms": [],
                "candidate_source": "ledger_transactions_query",
            }
            if normalized_match_query
            else None
        )
        return {
            "items": spending,
            "total": len(spending),
            "limit": safe_limit,
            "match": match_meta,
            "currency_totals": [
                {
                    "currency": currency,
                    "amount": float(amount),
                    "count": counts[currency],
                }
                for currency, amount in sorted(totals.items())
            ],
            "period": {
                "mode": mode,
                "start_date": scope.get("start_date"),
                "end_date": scope.get("end_date"),
                "timezone": (
                    scope.get("timezone")
                    or get_actor_timezone()
                    or DEFAULT_LEDGER_TIMEZONE
                ),
            },
        }

    async def _recent_spending_category_ids(
        self,
        *,
        category_id: str | None,
        category_names: list[str] | None,
    ) -> list[str] | None:
        names = [
            str(name).strip().casefold()
            for name in category_names or []
            if str(name).strip()
        ]
        if not names:
            return [category_id] if category_id else None
        matched_ids: list[str] = []
        for category in await self._category_repo.list_categories():
            category_key = str(category.get("id") or "").strip()
            haystacks = [
                str(value).strip().casefold()
                for value in (category.get("name"), category.get("full_path"))
                if str(value or "").strip()
            ]
            if category_key and any(
                needle == haystack
                or needle in haystack
                or any(part.strip() == needle for part in haystack.split("/"))
                for needle in names
                for haystack in haystacks
            ):
                matched_ids.append(category_key)
        if category_id:
            return [category_id] if category_id in matched_ids else ["__no_match__"]
        return matched_ids or ["__no_match__"]

    async def merchant_spending_summary(
        self,
        *,
        as_of: date,
        start_date: date,
        end_date: date | None = None,
        account_ids: list[str] | None = None,
        category_ids: list[str] | None = None,
        currencies: list[str] | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Aggregate the complete expense frontier by canonical merchant."""

        effective_end = end_date or as_of
        if start_date > effective_end:
            raise ValueError("merchant summary date window is inverted")
        if effective_end > as_of:
            raise ValueError("merchant summary end_date exceeds as_of")
        normalized_accounts = tuple(self._normalized_values(account_ids))
        normalized_categories = tuple(self._normalized_values(category_ids))
        normalized_currencies = tuple(
            value.upper() for value in self._normalized_values(currencies)
        )
        if any(
            len(currency) != 3 or not currency.isascii() or not currency.isalpha()
            for currency in normalized_currencies
        ):
            raise ValueError("currencies must contain three-letter ISO codes")
        ledger_id = await self._transaction_repo.resolved_ledger_id()
        grouped: dict[tuple[str, str], _MerchantAccumulator] = {}
        matched_transaction_count = 0
        excluded_unidentified_count = 0
        currency_totals: dict[str, tuple[Decimal, int]] = {}
        source_hasher = hashlib.sha256()
        source_hasher.update(b"[")
        async for row in self._transaction_repo.iter_expenses_for_merchant_summary(
            start_date=start_date,
            end_date=effective_end,
            account_ids=normalized_accounts,
            category_ids=normalized_categories,
            currencies=normalized_currencies,
        ):
            if matched_transaction_count:
                source_hasher.update(b",")
            source_hasher.update(
                json.dumps(
                    {
                        "id": row.id,
                        "date": row.date.isoformat(),
                        "amount": format(row.amount, "f"),
                        "currency": row.currency.upper(),
                        "description": row.description,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            matched_transaction_count += 1
            currency = row.currency.upper()
            currency_amount, currency_count = currency_totals.get(
                currency, (Decimal("0"), 0)
            )
            currency_totals[currency] = (
                currency_amount + abs(row.amount),
                currency_count + 1,
            )
            merchant_key = normalize_merchant_key(row.description)
            if not merchant_key or is_generic_merchant_key(merchant_key):
                excluded_unidentified_count += 1
                continue
            grouped.setdefault((currency, merchant_key), _MerchantAccumulator()).add(
                row
            )
        source_hasher.update(b"]")

        ranked_merchants: list[dict[str, Any]] = []
        for currency in sorted({key[0] for key in grouped}):
            currency_groups: list[tuple[str, _MerchantAccumulator]] = []
            for (group_currency, merchant_key), aggregate in grouped.items():
                if group_currency != currency:
                    continue
                currency_groups.append((merchant_key, aggregate))
            currency_groups.sort(key=lambda item: (-item[1].total, item[0]))
            for rank, (merchant_key, aggregate) in enumerate(
                currency_groups,
                start=1,
            ):
                if (
                    aggregate.minimum is None
                    or aggregate.maximum is None
                    or aggregate.first_date is None
                    or aggregate.last_date is None
                ):
                    raise RuntimeError("merchant accumulator is incomplete")
                ranked_merchants.append(
                    {
                        "rank": rank,
                        "merchant_key": merchant_key,
                        "merchant": aggregate.merchant_label(merchant_key),
                        "currency": currency,
                        "total_amount": format(aggregate.total, "f"),
                        "transaction_count": aggregate.count,
                        "average_amount": format(
                            aggregate.total / aggregate.count, "f"
                        ),
                        "minimum_amount": format(aggregate.minimum, "f"),
                        "maximum_amount": format(aggregate.maximum, "f"),
                        "first_transaction_date": aggregate.first_date.isoformat(),
                        "last_transaction_date": aggregate.last_date.isoformat(),
                        "is_repeated": aggregate.count >= 2,
                    }
                )
        ranked_merchants.sort(
            key=lambda item: (
                str(item["currency"]),
                int(item["rank"]),
                str(item["merchant_key"]),
            )
        )

        query_identity = {
            "ledger_id": ledger_id,
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": "ledger_merchant_spending_summary",
            "as_of": as_of.isoformat(),
            "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
            "start_date": start_date.isoformat(),
            "end_date": effective_end.isoformat(),
            "transaction_types": ["expense"],
            "account_ids": list(normalized_accounts),
            "category_ids": list(normalized_categories),
            "currencies": list(normalized_currencies),
        }
        query_fingerprint = str(
            scope_payload_with_fingerprint(query_identity)["scope_fingerprint"]
        )
        source_revision = source_hasher.hexdigest()
        start_index = 0
        cursor_after_currency: str | None = None
        cursor_after_rank: int | None = None
        cursor_after_merchant_key: str | None = None
        if cursor not in (None, ""):
            decoded_cursor = decode_merchant_spending_cursor(str(cursor))
            if decoded_cursor.query_fingerprint != query_fingerprint:
                raise ValueError("cursor does not belong to this merchant query")
            if decoded_cursor.source_revision != source_revision:
                raise ValueError(
                    "merchant ranking changed; restart from the first page"
                )
            after_key = (
                decoded_cursor.after_currency,
                decoded_cursor.after_rank,
                decoded_cursor.after_merchant_key,
            )
            (
                cursor_after_currency,
                cursor_after_rank,
                cursor_after_merchant_key,
            ) = after_key
            for index, item in enumerate(ranked_merchants):
                item_key = (
                    str(item["currency"]),
                    int(item["rank"]),
                    str(item["merchant_key"]),
                )
                if item_key == after_key:
                    start_index = index + 1
                    break
            else:
                raise ValueError(
                    "merchant ranking changed; restart from the first page"
                )

        safe_limit = max(1, min(int(limit), 50))
        query_scope = scope_payload_with_fingerprint(
            {
                **query_identity,
                "cursor_after_currency": cursor_after_currency,
                "cursor_after_rank": cursor_after_rank,
                "cursor_after_merchant_key": cursor_after_merchant_key,
                "limit": safe_limit,
                "query_fingerprint": query_fingerprint,
            }
        )
        merchants = ranked_merchants[start_index : start_index + safe_limit]
        has_more = start_index + len(merchants) < len(ranked_merchants)
        next_cursor = None
        if has_more and merchants:
            last = merchants[-1]
            next_cursor = encode_merchant_spending_cursor(
                after_currency=str(last["currency"]),
                after_rank=int(last["rank"]),
                after_merchant_key=str(last["merchant_key"]),
                query_fingerprint=query_fingerprint,
                source_revision=source_revision,
            )
        return {
            "availability": "available",
            "summary_text": "Merchant spending aggregation completed.",
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "source_revision": source_revision,
            "matched_transaction_count": matched_transaction_count,
            "merchant_count": len(ranked_merchants),
            "returned_merchant_count": len(merchants),
            "next_cursor": next_cursor,
            "has_more": has_more,
            "excluded_unidentified_count": excluded_unidentified_count,
            "currency_totals": [
                {
                    "currency": currency,
                    "amount": format(amount, "f"),
                    "count": count,
                }
                for currency, (amount, count) in sorted(currency_totals.items())
            ],
            "merchants": merchants,
        }

    async def query_transactions(
        self,
        *,
        as_of: date,
        start_date: date | None = None,
        end_date: date | None = None,
        transaction_types: list[str] | None = None,
        text_query: str | None = None,
        text_match: Literal["exact", "contains", "fuzzy"] = "contains",
        account_ids_any: list[str] | None = None,
        category_ids_any: list[str] | None = None,
        tags_any: list[str] | None = None,
        currencies_any: list[str] | None = None,
        currencies_exclude: list[str] | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        sort_by: Literal[
            "transaction_date", "amount", "description", "relevance"
        ] = "transaction_date",
        sort_direction: Literal["asc", "desc"] = "desc",
        cursor: str | None = None,
        limit: int | None = None,
        exclude_from_ei: bool | None = None,
        exclude_from_budget: bool | None = None,
        include_reporting_amount: bool = False,
        include_items: bool = True,
    ) -> dict[str, Any]:
        """Execute the sole Chat-facing transaction detail query contract."""

        effective_end = end_date or as_of
        if effective_end > as_of:
            raise ValueError("end_date must not be after as_of")
        if start_date is not None and start_date > effective_end:
            raise ValueError("end_date must be on or after start_date")
        if any(
            not amount.is_finite()
            for amount in (amount_min, amount_max)
            if amount is not None
        ):
            raise ValueError("amount filters must be finite")
        if (
            amount_min is not None
            and amount_max is not None
            and amount_min > amount_max
        ):
            raise ValueError("amount_max must be on or after amount_min")
        if text_match not in {"exact", "contains", "fuzzy"}:
            raise ValueError("unsupported text_match")
        if sort_by not in {
            "transaction_date",
            "amount",
            "description",
            "relevance",
        }:
            raise ValueError("unsupported sort_by")
        if sort_direction not in {"asc", "desc"}:
            raise ValueError("unsupported sort_direction")

        safe_limit = None if limit is None else max(1, int(limit))
        (
            cursor_after_transaction_id,
            cursor_query_fingerprint,
            cursor_source_revision,
        ) = self._parse_transaction_query_cursor(cursor)
        normalized_types = self._normalized_transaction_types(transaction_types)
        normalized_accounts = self._normalized_values(account_ids_any)
        normalized_categories = self._normalized_values(category_ids_any)
        normalized_tags = self._normalized_transaction_tags(tags_any)
        normalized_currencies = [
            value.upper() for value in self._normalized_values(currencies_any)
        ]
        excluded_currencies = [
            value.upper() for value in self._normalized_values(currencies_exclude)
        ]
        for name, values in (
            ("currencies_any", normalized_currencies),
            ("currencies_exclude", excluded_currencies),
        ):
            if any(
                len(currency) != 3 or not currency.isascii() or not currency.isalpha()
                for currency in values
            ):
                raise ValueError(f"{name} must contain three-letter ISO codes")
        if (
            amount_min is not None or amount_max is not None or sort_by == "amount"
        ) and len(normalized_currencies) != 1:
            raise LedgerTransactionQueryArgumentError(
                "amount filtering or sorting requires exactly one currency",
                code="single_currency_required_for_amount_semantics",
                field="currencies_any",
                correction={
                    "cross_currency_query": {
                        "sort_by": "transaction_date",
                        "omit": ["amount_min", "amount_max"],
                    },
                    "single_currency_query": {
                        "currencies_any": ["<ISO-4217 currency code>"],
                    },
                },
            )
        normalized_text_query = str(text_query or "").strip() or None
        if sort_by == "relevance" and (
            normalized_text_query is None or text_match != "fuzzy"
        ):
            raise ValueError(
                "sort_by='relevance' requires text_match='fuzzy' and text_query"
            )
        timezone = get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE
        ledger_id = await self._transaction_repo.resolved_ledger_id()
        query_identity_scope = make_ledger_transaction_query_scope(
            ledger_id=ledger_id,
            as_of=as_of,
            timezone=timezone,
            start_date=start_date,
            end_date=effective_end,
            transaction_types=normalized_types,
            text_query=normalized_text_query,
            text_match=text_match,
            account_ids_any=normalized_accounts,
            category_ids_any=normalized_categories,
            tags_any=normalized_tags,
            currencies_any=normalized_currencies,
            currencies_exclude=excluded_currencies,
            amount_min=amount_min,
            amount_max=amount_max,
            sort_by=sort_by,
            sort_direction=sort_direction,
            cursor_offset=0,
            limit=safe_limit,
            exclude_from_ei=exclude_from_ei,
            exclude_from_budget=exclude_from_budget,
        )
        if (
            cursor_query_fingerprint is not None
            and cursor_query_fingerprint != query_identity_scope["query_fingerprint"]
        ):
            raise ValueError("cursor does not belong to this transaction query")

        page = await self._transaction_repo.query_transactions(
            LedgerTransactionQueryRequest(
                start_date=start_date,
                end_date=effective_end,
                transaction_types=tuple(normalized_types),
                text_query=normalized_text_query,
                text_match=text_match,
                account_ids_any=tuple(normalized_accounts),
                category_ids_any=tuple(normalized_categories),
                tags_any=tuple(normalized_tags),
                currencies_any=tuple(normalized_currencies),
                currencies_exclude=tuple(excluded_currencies),
                amount_min=amount_min,
                amount_max=amount_max,
                sort_by=sort_by,
                sort_direction=sort_direction,
                after_transaction_id=cursor_after_transaction_id,
                expected_source_revision=cursor_source_revision,
                limit=safe_limit,
                exclude_from_ei=exclude_from_ei,
                exclude_from_budget=exclude_from_budget,
                include_reporting_amount=include_reporting_amount,
            )
        )
        if page.ledger_id != ledger_id:
            raise ValueError("transaction query producer changed ledger identity")
        accounts = {
            account.id: {
                "id": account.id,
                "name": account.name,
                "card_network": account.card_network,
                "card_last4": account.card_last4,
            }
            for account in page.account_identities
        }
        query_scope = make_ledger_transaction_query_scope(
            ledger_id=ledger_id,
            as_of=as_of,
            timezone=timezone,
            start_date=start_date,
            end_date=effective_end,
            transaction_types=normalized_types,
            text_query=normalized_text_query,
            text_match=text_match,
            account_ids_any=normalized_accounts,
            category_ids_any=normalized_categories,
            tags_any=normalized_tags,
            currencies_any=normalized_currencies,
            currencies_exclude=excluded_currencies,
            amount_min=amount_min,
            amount_max=amount_max,
            sort_by=sort_by,
            sort_direction=sort_direction,
            cursor_offset=page.start_index,
            limit=safe_limit,
            exclude_from_ei=exclude_from_ei,
            exclude_from_budget=exclude_from_budget,
        )
        next_cursor = (
            encode_ledger_transaction_cursor(
                after_transaction_id=page.next_record_id,
                query_fingerprint=query_scope["query_fingerprint"],
                source_revision=page.source_revision,
            )
            if page.next_record_id is not None
            else None
        )
        items = [
            self._transaction_query_payload(tx, account_by_id=accounts)
            for tx in page.rows
        ]
        if include_reporting_amount:
            for item, reporting_amount in zip(
                items, page.reporting_amounts, strict=True
            ):
                item["reporting_amount"] = {
                    "amount": format(reporting_amount, "f"),
                    "currency": page.reporting_currency,
                }

        def totals_for(field: str, date_width: int) -> list[dict[str, Any]]:
            totals: dict[tuple[str, str], tuple[Decimal, Decimal, int]] = {}
            for item in items:
                key = (item["transaction_date"][:date_width], item["currency"])
                amount, reporting, count = totals.get(key, (Decimal(0), Decimal(0), 0))
                totals[key] = (
                    amount + Decimal(item["amount"]),
                    reporting + Decimal(item["reporting_amount"]["amount"])
                    if include_reporting_amount
                    else reporting,
                    count + 1,
                )
            return [
                {
                    field: period,
                    "currency": currency,
                    "amount": format(amount, "f"),
                    **(
                        {
                            "reporting_amount": {
                                "amount": format(reporting, "f"),
                                "currency": page.reporting_currency,
                            }
                        }
                        if include_reporting_amount
                        else {}
                    ),
                    "count": count,
                }
                for (period, currency), (amount, reporting, count) in sorted(
                    totals.items()
                )
            ]

        payload = {
            "availability": "available",
            "summary_text": (
                (
                    "Transaction detail query completed; additional matching rows "
                    "are available."
                )
                if next_cursor is not None
                else "Transaction detail query completed."
            ),
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "source_revision": page.source_revision,
            "match_frontier": {
                "algorithm": TRANSACTION_FRONTIER_ALGORITHM,
                "source_revision": page.source_revision,
                "record_keys": list(page.record_keys),
                "record_dates": list(page.record_dates),
            },
            "items": items,
            "include_items": include_items,
            "returned_period_totals": totals_for("period", 7),
            "returned_date_totals": totals_for("transaction_date", 10),
            "matched_count": len(page.record_keys),
            "distinct_transaction_dates": sorted(set(page.record_dates)),
            "distinct_transaction_date_count": len(set(page.record_dates)),
            "returned_count": len(page.rows),
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
        }
        return validate_ledger_transaction_query_result(payload)

    @staticmethod
    def _parse_transaction_query_cursor(
        cursor: str | None,
    ) -> tuple[str | None, str | None, str | None]:
        if cursor in (None, ""):
            return None, None, None
        decoded = decode_ledger_transaction_cursor(str(cursor))
        return (
            decoded.after_transaction_id,
            decoded.query_fingerprint,
            decoded.source_revision,
        )

    @staticmethod
    def _normalized_values(
        values: list[str] | None,
    ) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in values or []:
            value = str(raw or "").strip()
            if not value:
                continue
            key = value.casefold()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(value)
        return normalized

    @staticmethod
    def _normalized_transaction_types(values: list[str] | None) -> list[str]:
        allowed = {item.value for item in TransactionType}
        normalized = LedgerReadService._normalized_values(values)
        if not normalized:
            return sorted(allowed)
        invalid = sorted(set(normalized) - allowed)
        if invalid:
            raise ValueError("unsupported transaction_types: " + ", ".join(invalid))
        return sorted(normalized)

    @staticmethod
    def _normalized_transaction_tags(values: list[str] | None) -> list[str]:
        return sorted(
            normalize_transaction_tags_for_write(
                LedgerReadService._normalized_values(values)
            ),
            key=str.casefold,
        )

    @classmethod
    def _transaction_payload(
        cls,
        tx: Transaction,
        *,
        account_by_id: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        account_id = str(
            tx.source_account_id or tx.destination_account_id or ""
        ).strip()
        account_name = str(tx.source_account or tx.destination_account or "").strip()
        return {
            "id": tx.id,
            "amount": float(tx.amount),
            "currency": tx.currency,
            "transaction_date": tx.date.isoformat(),
            "description": tx.description,
            "source_account_id": tx.source_account_id,
            "source_account": tx.source_account,
            "destination_account_id": tx.destination_account_id,
            "destination_account": tx.destination_account,
            "category_id": tx.category_id,
            "category": tx.category_path or tx.category_name or tx.category,
            "tags": normalize_tags_for_api(tx.tags),
            **cls._account_identity(
                account_by_id.get(account_id),
                account_id=account_id,
                account_name=account_name,
            ),
        }

    @classmethod
    def _transaction_query_payload(
        cls,
        tx: Transaction,
        *,
        account_by_id: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Project one exact transaction row into the typed query contract."""

        account_id = str(
            tx.source_account_id or tx.destination_account_id or ""
        ).strip()
        identity = cls._account_identity(
            account_by_id.get(account_id),
            account_id=account_id,
            account_name=str(tx.source_account or tx.destination_account or "").strip(),
        )
        return {
            "transaction_id": str(tx.id),
            "journal_entry_id": tx.journal_entry_id,
            "entry_kind": tx.entry_kind,
            "transaction_type": tx.transaction_type.value,
            "amount": format(tx.amount, "f"),
            "currency": tx.currency.upper(),
            "transaction_date": tx.date.isoformat(),
            "description": tx.description,
            "source_account_id": tx.source_account_id,
            "source_account": tx.source_account,
            "destination_account_id": tx.destination_account_id,
            "destination_account": tx.destination_account,
            **identity,
            "category_id": tx.category_id,
            "category": tx.category_path or tx.category_name or tx.category,
            "tags": normalize_tags_for_api(tx.tags),
            "subscription_id": tx.subscription_id,
            "subscription_name": tx.subscription_name,
            "installment_kind": tx.installment_kind,
            "installment_plan_id": tx.installment_plan_id,
            "installment_source_plan_ids": tx.installment_source_plan_ids,
            "installment_payment_number": tx.installment_payment_number,
            "installment_payments_total": tx.installment_payments_total,
            "exclude_from_ei": tx.exclude_from_ei,
            "exclude_from_budget": tx.exclude_from_budget,
        }

    async def accounts_summary(self) -> dict[str, Any]:
        ledger_id = await self._account_repo.resolved_ledger_id()
        accounts = await self._all_accounts()
        items = [self._json_safe_account(account) for account in accounts]
        for item in items:
            if item["type"] == "credit_card":
                state = await read_credit_card_assistant_state(
                    self._statement_repo, str(item["id"]), as_of=self._today()
                )
                item["statement_payment_status"] = state["statement_payment_status"]
        return {
            "accounts": items,
            "count": len(items),
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": ledger_id,
                    "entity_scope": f"ledger:{ledger_id}",
                    "as_of": self._today().isoformat(),
                    "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
                }
            ),
        }

    async def installments_summary(
        self, *, active_only: bool = False
    ) -> dict[str, Any]:
        rows = await self._installment_repo.list(active_only=active_only)
        ledger_id = await self._installment_repo.resolved_ledger_id()
        category_paths = {
            str(category["id"]): category["full_path"]
            for category in await self._category_repo.list_categories(
                include_archived=True, include_stats=False
            )
        }
        accounts = {
            str(account["id"]): account
            for account in await self._account_repo.get_account_identities(
                list(dict.fromkeys(str(row["account_id"]) for row in rows))
            )
        }
        rows = [
            {
                **row,
                "category": category_paths.get(str(row.get("category_id") or "")),
                **self._account_identity(
                    accounts.get(str(row["account_id"])),
                    account_id=str(row["account_id"]),
                ),
                "last_scheduled_date": row["schedule"][-1]["due_date"]
                if row.get("schedule")
                else None,
            }
            for row in rows
        ]
        return {
            "items": rows,
            "total": len(rows),
            "status_counts": {
                status: sum(row["status"] == status for row in rows)
                for status in ("active", "completed", "cancelled", "needs_repair")
            },
            "active_only": active_only,
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": ledger_id,
                    "entity_scope": f"ledger:{ledger_id}",
                    "as_of": self._today().isoformat(),
                    "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
                    "active_only": active_only,
                }
            ),
        }

    async def subscriptions_summary(
        self,
        *,
        active_only: bool = True,
        as_of: date,
    ) -> dict[str, Any]:
        ledger_id = await self._account_repo.resolved_ledger_id()
        query_scope = scope_payload_with_fingerprint(
            {
                "ledger_id": ledger_id,
                "entity_scope": f"ledger:{ledger_id}",
                "as_of": as_of.isoformat(),
                "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
                "active_only": active_only,
            }
        )
        rows = await self._subscription_repo.list(
            as_of=as_of,
            active_only=active_only,
        )
        if active_only:
            rows = [row for row in rows if row.get("active", True) is not False]
        category_paths = {
            str(category["id"]): category["full_path"]
            for category in await self._category_repo.list_categories(
                include_archived=True, include_stats=False
            )
        }
        account_by_id = {
            str(account.get("id") or ""): account
            for account in await self._all_accounts()
        }
        rows = [
            self._subscription_read_payload(
                row,
                account=account_by_id.get(str(row.get("account_id") or "")),
                category=category_paths.get(str(row.get("category_id") or "")),
            )
            for row in rows
        ]
        return {
            "subscriptions": rows,
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "count": len(rows),
            "active_only": active_only,
            "as_of": as_of.isoformat(),
            "state_counts": self.subscription_state_counts(rows),
            "duplicate_groups": self._subscription_duplicate_groups(rows),
            "frequency_currency_totals": self.subscription_frequency_totals(rows),
        }

    @staticmethod
    def subscription_state_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
        active = sum(row.get("active", True) is not False for row in rows)
        return {"active": active, "paused": len(rows) - active}

    @staticmethod
    def subscription_frequency_totals(
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Aggregate the selected plans without mixing active and paused costs."""
        totals: dict[tuple[bool, str, str], Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[tuple[bool, str, str], int] = defaultdict(int)
        for row in rows:
            frequency = (
                str(
                    row.get("frequency")
                    or (row.get("schedule") or {}).get("frequency")
                    or ""
                )
                .strip()
                .lower()
            )
            currency = str(row.get("currency") or "").strip().upper()
            amount = row.get("amount")
            if not frequency or not currency or amount is None:
                continue
            key = (row.get("active", True) is not False, frequency, currency)
            totals[key] += Decimal(str(amount))
            counts[key] += 1
        return [
            {
                "active": active,
                "frequency": frequency,
                "currency": currency,
                "amount": float(amount),
                "count": counts[(active, frequency, currency)],
            }
            for (active, frequency, currency), amount in sorted(totals.items())
        ]

    async def _assistant_card_statements(
        self, account_id: str, *, as_of: date
    ) -> list[dict[str, Any]]:
        """Only statements still available for assistant follow-up.

        Manual close is the user's acknowledgement that a bill is handled. Its
        audit record stays in the account page, outside the assistant's facts.
        A zero open-cycle forecast after a carry reset must not reintroduce those bills
        through the next cycle's carried accounting balance.
        """
        state = await read_credit_card_assistant_state(
            self._statement_repo, account_id, as_of=as_of
        )
        return state["statements"]

    async def card_statements(self, *, account_id: str | None = None) -> dict[str, Any]:
        """Read assistant-visible cycles; account-page audit history stays separate."""
        as_of = self._today()
        ledger_id = await self._account_repo.resolved_ledger_id()
        cards = []
        for account in await self._all_accounts(as_of=as_of):
            card_id = str(account["id"])
            if account.get("type") != "credit_card" or (
                account_id is not None and card_id != account_id
            ):
                continue
            state = await read_credit_card_assistant_state(
                self._statement_repo, card_id, as_of=as_of
            )
            rows = state["statements"]
            cards.append(
                {
                    **self._account_identity(account),
                    "statement_payment_status": state["statement_payment_status"],
                    "currency": self._required_currency(
                        account.get("currency_code"), source="account"
                    ),
                    "visible_statement_count": len(rows),
                    "statements": [
                        self._card_statement_history_item(
                            row,
                            current_id=state["current_statement_id"],
                            currency=self._required_currency(
                                account.get("currency_code"), source="account"
                            ),
                        )
                        for row in rows
                    ],
                }
            )
        return {
            "cards": cards,
            "count": len(cards),
            "visible_statement_count": sum(
                card["visible_statement_count"] for card in cards
            ),
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": ledger_id,
                    "entity_scope": f"account:{account_id}"
                    if account_id
                    else f"ledger:{ledger_id}",
                    "account_id": account_id,
                    "as_of": as_of.isoformat(),
                    "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
                }
            ),
        }

    def _card_statement_history_item(
        self, row: dict[str, Any], *, current_id: str | None, currency: str
    ) -> dict[str, Any]:
        item = {
            field: row[field]
            for field in LedgerStatementHistoryItem.model_fields
            if field not in {"is_current", "payment_eligible", "spending_progress"}
        }
        item["is_current"] = str(row["id"]) == current_id
        item["payment_eligible"] = is_credit_card_statement_payment_eligible(
            row, current_statement_id=current_id
        )
        progress = row.get("spending_progress")
        if progress is not None:
            progress = dict(progress)
            for field in (
                "credit_limit",
                "projected_due_date_amount",
                "daily_average_amount",
            ):
                if progress[field] is not None:
                    progress[field] = self._normalize_amount(progress[field], currency)
            for field in (
                "daily_spend",
                "cumulative_spend",
                "daily_payments",
                "cumulative_payments",
                "daily_statement_balances",
                "projected_cumulative_spend",
            ):
                if progress[field] is not None:
                    progress[field] = [
                        self._normalize_amount(value, currency)
                        if value is not None
                        else None
                        for value in progress[field]
                    ]
        item["spending_progress"] = progress
        return item

    async def card_statement_preview(
        self,
        *,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        accounts = [
            account
            for account in await self._all_accounts()
            if account.get("type") == "credit_card"
            and (account_id is None or str(account.get("id")) == str(account_id))
        ]
        pending_by_account = await self._pending_card_statement_by_account(
            [str(account.get("id") or "") for account in accounts],
            currencies_by_account={
                str(account.get("id") or ""): self._required_currency(
                    account.get("currency_code"), source="account"
                )
                for account in accounts
            },
        )
        previews = [
            self._card_statement_preview_payload(
                account,
                pending_by_account.get(str(account.get("id") or "")),
            )
            for account in accounts
        ]
        ledger_id = await self._account_repo.resolved_ledger_id()
        return {
            "cards": previews,
            "count": len(previews),
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": ledger_id,
                    "entity_scope": (
                        f"account:{account_id}" if account_id else f"ledger:{ledger_id}"
                    ),
                    "account_id": account_id,
                    "as_of": self._today().isoformat(),
                    "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
                }
            ),
        }

    async def credit_card_payment_options(
        self,
        *,
        account_id: str | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        """Return authoritative inputs for an explicit statement-payment decision.

        Only the current issued statement with a positive remaining obligation
        is a payment choice. Historical statements and open-cycle forecasts
        remain readable but never become payment entries. Handled or paid current
        statements do not cause a fallback to an older bill.
        """

        effective_as_of = as_of or self._today()
        ledger_id = await self._account_repo.resolved_ledger_id()
        timezone = get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE
        query_scope = scope_payload_with_fingerprint(
            {
                "ledger_id": ledger_id,
                "entity_scope": f"account:{account_id}"
                if account_id is not None
                else f"ledger:{ledger_id}",
                "account_id": account_id,
                "as_of": effective_as_of.isoformat(),
                "timezone": timezone,
                "source_types": ["credit_card_statement", "asset_account"],
            }
        )
        all_accounts = await self._all_accounts(as_of=effective_as_of)
        cards = [
            account
            for account in all_accounts
            if account.get("type") == "credit_card"
            and (account_id is None or str(account.get("id")) == str(account_id))
        ]
        funding_accounts = [
            {
                "account_id": str(account.get("id") or ""),
                "account_name": str(account.get("name") or ""),
                "currency": self._required_currency(
                    account.get("currency_code"), source="funding account"
                ),
                "current_balance": account.get("current_balance"),
                "liquidity_class": account.get("liquidity_class"),
                "managed_by_goal_id": account.get("managed_by_goal_id"),
            }
            for account in all_accounts
            if account.get("type") == "asset" and not bool(account.get("is_system"))
        ]

        card_options: list[dict[str, Any]] = []
        issues: list[ObligationProjectionIssue] = []
        for account in cards:
            card_id = str(account.get("id") or "")
            currency = self._required_currency(
                account.get("currency_code"), source="card account"
            )
            state = await read_credit_card_assistant_state(
                self._statement_repo, card_id, as_of=effective_as_of
            )
            statements = state["statements"]
            current_id = state["current_statement_id"]
            payable = []
            for row in statements:
                if not is_credit_card_statement_payment_eligible(
                    row, current_statement_id=current_id
                ):
                    continue
                statement_balance = self._normalize_amount(
                    row.get("statement_balance"), currency
                )
                remaining_due = self._normalize_amount(
                    row.get("remaining_due"), currency
                )
                minimum_payment_due = self._normalize_amount(
                    row.get("minimum_payment_due"), currency
                )
                paid_amount = self._normalize_amount(row.get("paid_amount"), currency)
                payable.append(
                    {
                        "statement_id": str(row.get("id") or ""),
                        "closing_date": str(row.get("closing_date") or ""),
                        "due_date": str(row.get("due_date") or ""),
                        "statement_balance": statement_balance,
                        "remaining_due": remaining_due,
                        "minimum_payment_due": minimum_payment_due,
                        "paid_amount": paid_amount,
                        "cash_paid_amount": self._normalize_amount(
                            row["cash_paid_amount"], currency
                        ),
                        "is_confirmed": bool(row.get("is_confirmed")),
                        "cycle_state": row.get("cycle_state"),
                        "obligation_state": row.get("obligation_state"),
                        "payment_attribution_basis": row.get(
                            "payment_attribution_basis"
                        ),
                        "reminder_state": row.get("reminder_state"),
                        "reminder_reason": row.get("reminder_reason"),
                        "recommendation_allowed": bool(
                            row.get("recommendation_allowed")
                        ),
                        "payment_eligible": (
                            is_credit_card_statement_payment_eligible(
                                row, current_statement_id=current_id
                            )
                        ),
                        "payment_snapshot_fingerprint": (
                            credit_card_payment_snapshot_fingerprint(
                                account_id=card_id,
                                statement_id=str(row.get("id") or ""),
                                closing_date=str(row.get("closing_date") or ""),
                                due_date=str(row.get("due_date") or ""),
                                currency=currency,
                                statement_balance=Decimal(str(statement_balance)),
                                minimum_payment_due=Decimal(str(minimum_payment_due)),
                                paid_amount=Decimal(str(paid_amount)),
                                cash_paid_amount=Decimal(str(row["cash_paid_amount"])),
                                remaining_due=Decimal(str(remaining_due)),
                            )
                        ),
                    }
                )
            payable.sort(
                key=lambda row: self._parse_date(row.get("due_date")) or date.max
            )
            profile = (
                account.get("credit_card")
                if isinstance(account.get("credit_card"), dict)
                else {}
            )
            if not statements and any(
                profile.get(field) is None
                for field in ("statement_day", "payment_due_day")
            ):
                issues.append(
                    ObligationProjectionIssue(
                        source_type=ObligationSourceType.CARD_STATEMENT,
                        source_id=card_id,
                        code="missing_card_schedule",
                        reason="No statement or complete billing calendar available.",
                    )
                )
            card_options.append(
                {
                    **self._account_identity(account),
                    "currency": currency,
                    "default_funding_account_id": profile.get(
                        "default_funding_account_id"
                    ),
                    "payable_statements": payable,
                }
            )

        payable_obligations = [
            statement
            for card in card_options
            for statement in card["payable_statements"]
        ]
        return {
            "availability": availability_payload(
                obligations=payable_obligations, issues=issues
            ),
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "as_of": effective_as_of.isoformat(),
            "timezone": timezone,
            "cards": card_options,
            "card_count": len(card_options),
            "funding_accounts": funding_accounts,
            "funding_account_count": len(funding_accounts),
        }

    async def upcoming_payments(
        self,
        *,
        as_of: date,
        horizon_days: int = 7,
        include_overdue: bool = True,
        source_types: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        ledger_id = await self._account_repo.resolved_ledger_id()
        scope = ObligationQueryScope.create(
            ledger_id=str(ledger_id),
            as_of=as_of,
            horizon_days=horizon_days,
            timezone=get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
            include_overdue=include_overdue,
            source_types=source_types,
        )
        obligations: list[PaymentObligation] = []
        issues: list[ObligationProjectionIssue] = []

        all_accounts = await self._all_accounts()
        account_by_id = {
            str(account.get("id") or ""): account for account in all_accounts
        }
        categories = await self._category_repo.list_categories()
        category_by_id = {
            str(category.get("id") or ""): category for category in categories
        }

        if scope.includes(ObligationSourceType.INSTALLMENT):
            for row in await self._installment_repo.list(active_only=False):
                if row.get("status") == "needs_repair":
                    issues.append(
                        ObligationProjectionIssue(
                            source_type=ObligationSourceType.INSTALLMENT,
                            source_id=str(row.get("id") or "") or None,
                            code="installment_needs_repair",
                            reason=(
                                f"{row.get('name') or 'Installment'}: "
                                f"{row.get('repair_reason') or 'Needs repair.'}"
                            ),
                        )
                    )
                    continue
                if row.get("status") != "active":
                    continue
                account_id = str(row.get("account_id") or "")
                try:
                    obligations.extend(
                        project_installment_obligations(
                            row,
                            scope=scope,
                            account_name=str(
                                account_by_id.get(account_id, {}).get("name") or ""
                            ),
                            category=category_by_id.get(
                                str(row.get("category_id") or "")
                            ),
                        )
                    )
                except (RuntimeError, ValueError) as exc:
                    issues.append(
                        ObligationProjectionIssue(
                            source_type=ObligationSourceType.INSTALLMENT,
                            source_id=str(row.get("id") or "") or None,
                            code="invalid_source_snapshot",
                            reason=str(exc),
                        )
                    )

        if scope.includes(ObligationSourceType.SUBSCRIPTION):
            subscription_rows = await self._subscription_repo.list(
                as_of=as_of,
                active_only=True,
            )
            for row in subscription_rows:
                account_id = str(row.get("account_id") or "")
                try:
                    obligations.extend(
                        project_subscription_obligations(
                            row,
                            scope=scope,
                            account_name=str(
                                account_by_id.get(account_id, {}).get("name") or ""
                            ),
                            category=category_by_id.get(
                                str(row.get("category_id") or "")
                            ),
                        )
                    )
                except (RuntimeError, ValueError) as exc:
                    issues.append(
                        ObligationProjectionIssue(
                            source_type=ObligationSourceType.SUBSCRIPTION,
                            source_id=str(row.get("id") or "") or None,
                            code="invalid_source_snapshot",
                            reason=str(exc),
                        )
                    )

        if scope.includes(ObligationSourceType.CARD_STATEMENT):
            accounts = [
                account
                for account in all_accounts
                if account.get("type") == "credit_card"
            ]
            actionable_by_account = (
                await self._actionable_card_statement_rows_by_account(
                    [str(account.get("id") or "") for account in accounts],
                    as_of=scope.as_of,
                )
            )
            for account in accounts:
                account_id = str(account.get("id") or "")
                profile = account.get("credit_card") or {}
                if any(
                    profile.get(field) is None
                    for field in ("statement_day", "payment_due_day")
                ):
                    issues.append(
                        ObligationProjectionIssue(
                            source_type=ObligationSourceType.CARD_STATEMENT,
                            source_id=account_id,
                            code="missing_card_schedule",
                            reason=(
                                f"{account.get('name') or 'Credit card'}: "
                                "statement_day and payment_due_day are needed "
                                "to project unrecorded cycles."
                            ),
                        )
                    )
                covered_statement_amount = Decimal("0")
                profile = account.get("credit_card") or {}
                if not actionable_by_account.get(account_id) and (
                    profile.get("statement_day") is None
                    or profile.get("payment_due_day") is None
                ):
                    issues.append(
                        ObligationProjectionIssue(
                            source_type=ObligationSourceType.CARD_STATEMENT,
                            source_id=account_id,
                            code="missing_card_schedule",
                            reason=(
                                "Credit card statement and payment due days "
                                "are missing."
                            ),
                        )
                    )
                for statement in actionable_by_account.get(account_id, []):
                    due = self._parse_date(statement.get("due_date"))
                    if due is None:
                        issues.append(
                            ObligationProjectionIssue(
                                source_type=ObligationSourceType.CARD_STATEMENT,
                                source_id=str(statement.get("id") or "") or None,
                                code="invalid_source_snapshot",
                                reason="card statement due date is missing or invalid",
                            )
                        )
                        continue
                    try:
                        obligation = project_card_statement_obligation(
                            statement,
                            scope=scope,
                            due_date=due,
                            account_name=str(
                                account_by_id.get(account_id, {}).get("name")
                                or "Credit card"
                            ),
                            currency=self._required_currency(
                                account.get("currency_code"), source="account"
                            ),
                            covered_statement_amount=covered_statement_amount,
                        )
                        covered_statement_amount = max(
                            covered_statement_amount,
                            obligation.detail_snapshot["settlement_remaining_due"],
                        )
                        if scope.contains(due) and obligation.amount > 0:
                            obligations.append(obligation)
                    except (RuntimeError, ValueError) as exc:
                        issues.append(
                            ObligationProjectionIssue(
                                source_type=ObligationSourceType.CARD_STATEMENT,
                                source_id=str(statement.get("id") or "") or None,
                                code="invalid_source_snapshot",
                                reason=str(exc),
                            )
                        )

        obligations.sort(
            key=lambda item: (
                item.due_date,
                item.source_type.value,
                item.occurrence_key,
            )
        )
        serialized_obligations = []
        for item in obligations:
            payload = item.to_dict(scope_fingerprint=scope.fingerprint)
            account_id = str(payload.get("account_id") or "")
            payload.update(
                self._account_identity(
                    account_by_id.get(account_id),
                    account_id=account_id,
                    account_name=str(payload.get("account_name") or ""),
                )
            )
            payload["account_type"] = account_by_id.get(account_id, {}).get("type")
            # A schedule occurrence posts to its account; only asset debits and
            # finalized statement repayments require cash on that date.
            if (
                item.source_type == ObligationSourceType.CARD_STATEMENT
                or payload["account_type"] == "asset"
            ):
                payload["payment_effect"] = "cash_payment"
            elif payload["account_type"] in {"credit_card", "liability"}:
                payload["payment_effect"] = "debt_charge"
                profile = account_by_id.get(account_id, {}).get("credit_card") or {}
                if (
                    payload["account_type"] == "credit_card"
                    and item.due_date >= scope.as_of
                    and profile.get("statement_day") is not None
                    and profile.get("payment_due_day") is not None
                ):
                    cycle = current_open_cycle(
                        statement_day=profile["statement_day"],
                        payment_due_day=profile["payment_due_day"],
                        as_of=item.due_date,
                    )
                    if profile.get("cycle_start_date"):
                        anchor = CardCycle(
                            *(
                                date.fromisoformat(profile[field])
                                for field in (
                                    "cycle_start_date",
                                    "closing_date",
                                    "due_date",
                                )
                            )
                        )
                        cycle = statement_cycles(
                            statement_day=None,
                            payment_due_day=None,
                            first_cycle_start=anchor.cycle_start,
                            as_of=item.due_date,
                            schedule_anchor=anchor,
                        )[-1]
                    payload.update(
                        projected_statement_date=cycle.closing_date.isoformat(),
                        projected_payment_due_date=cycle.due_date.isoformat(),
                    )
            else:
                payload["payment_effect"] = "unknown"
            serialized_obligations.append(payload)
        query_scope = scope.metadata()
        availability = availability_payload(obligations=obligations, issues=issues)
        summaries = self._obligation_summary(serialized_obligations)
        return {
            "availability": availability,
            "obligations": serialized_obligations,
            "count": len(serialized_obligations),
            "horizon_days": scope.horizon_days,
            "include_overdue": scope.include_overdue,
            "as_of": scope.as_of.isoformat(),
            "horizon_date": scope.horizon_date.isoformat(),
            "timezone": scope.timezone,
            "source_types": [item.value for item in scope.source_types],
            "scope_fingerprint": scope.fingerprint,
            "query_scope": query_scope,
            "source_currency_totals": summaries,
        }

    async def payment_occurrences(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        start, end = self._bounded_payment_occurrence_range(
            start_date=start_date,
            end_date=end_date,
        )
        today = as_of or self._today()
        items: list[dict[str, Any]] = []

        for occurrence in await self._subscription_repo.list_payment_occurrences(
            start=start,
            end=end,
            as_of=today,
        ):
            items.append(
                self._payment_occurrence_payload(
                    source_type="subscription",
                    source_id=occurrence["subscription_id"],
                    occurrence_date=date.fromisoformat(occurrence["due_date"]),
                    status=occurrence["status"],
                    name=occurrence["subscription_name"],
                    amount=occurrence["amount"],
                    currency=occurrence["currency"],
                    account_id=occurrence["account_id"],
                    category_id=occurrence["category_id"],
                    tags=occurrence["tags"],
                    transaction_id=occurrence.get("transaction_id"),
                )
            )

        for row in await self._installment_repo.list(active_only=False):
            items.extend(
                self._installment_payment_occurrences(
                    row=row,
                    start_date=start,
                    end_date=end,
                    today=today,
                )
            )

        items.sort(
            key=lambda item: (
                item["occurrence_date"],
                item["source_type"],
                item["name"],
                item.get("payment_number") or 0,
            )
        )
        return {
            "items": items,
            "count": len(items),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "as_of": today.isoformat(),
        }

    async def _all_accounts(self, *, as_of: date | None = None) -> list[dict[str, Any]]:
        accounts: list[dict[str, Any]] = []
        for account_type in ("asset", "liability"):
            accounts.extend(
                await self._account_repo.list_accounts(
                    account_type,
                    balance_as_of=as_of,
                )
            )
        return accounts

    @staticmethod
    def _json_safe_account(account: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "id": str(account.get("id") or ""),
            "name": str(account.get("name") or ""),
            "type": str(account.get("type") or ""),
            "currency_code": str(account.get("currency_code") or "").upper(),
            "current_balance": float(account.get("current_balance") or 0),
            "opening_balance_as_of": account.get("opening_balance_as_of"),
            "account_role": account.get("account_role"),
            "liquidity_class": account.get("liquidity_class"),
            "debt_class": account.get("debt_class"),
            "include_net_worth": bool(account.get("include_net_worth", True)),
            "is_system": bool(account.get("is_system", False)),
            "system_purpose": account.get("system_purpose"),
            "managed_by_goal_id": account.get("managed_by_goal_id"),
            "card_network": str(account.get("card_network") or "generic"),
            "card_last4": str(account.get("card_last4") or "").strip() or None,
            "last_activity_date": account.get("last_activity_date"),
        }
        profile = account.get("credit_card")
        if account.get("type") == "credit_card" and isinstance(profile, dict):
            payload["installment_outstanding_amount"] = profile.get(
                "installment_outstanding_amount"
            )
        for field_name in ("opening_balance_as_of", "last_activity_date"):
            field_value = payload.get(field_name)
            if isinstance(field_value, date):
                payload[field_name] = field_value.isoformat()
        return payload

    def _subscription_read_payload(
        self,
        row: Mapping[str, Any],
        *,
        account: Mapping[str, Any] | None,
        category: str | None = None,
    ) -> dict[str, Any]:
        currency = self._required_currency(row.get("currency"), source="subscription")
        schedule = row.get("schedule")
        schedule = schedule if isinstance(schedule, Mapping) else {}
        return {
            "id": str(row.get("id") or ""),
            "name": str(row.get("name") or ""),
            "source_url": str(row.get("source_url") or "").strip() or None,
            "amount": self._normalize_amount(row.get("amount"), currency),
            "currency": currency,
            "frequency": str(schedule.get("frequency") or "").strip().lower(),
            "next_due_date": (
                str(row.get("next_due_date")) if row.get("next_due_date") else None
            ),
            "category_id": (
                str(row.get("category_id")) if row.get("category_id") else None
            ),
            "category": category,
            "account_id": str(row.get("account_id") or ""),
            "tags": normalize_tags_for_api(row.get("tags")),
            "auto_post": bool(row.get("auto_post", False)),
            "active": bool(row.get("active", True)),
            **self._account_identity(
                account,
                account_id=str(row.get("account_id") or ""),
                account_name=str(row.get("account_name") or ""),
            ),
        }

    @staticmethod
    def _account_identity(
        account: Mapping[str, Any] | None,
        *,
        account_id: str = "",
        account_name: str = "",
    ) -> dict[str, Any]:
        snapshot = account or {}
        return {
            "account_id": str(snapshot.get("id") or account_id).strip(),
            "account_name": str(snapshot.get("name") or account_name).strip(),
            "card_network": str(snapshot.get("card_network") or "generic").strip(),
            "card_last4": str(snapshot.get("card_last4") or "").strip() or None,
        }

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value))
        except ValueError:
            return None

    @staticmethod
    def _parse_iso_dateish(value: Any) -> date | None:
        parsed = LedgerReadService._parse_date(value)
        if parsed is not None:
            return parsed
        raw = str(value or "").strip()
        if len(raw) < 10:
            return None
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None

    @staticmethod
    def _normalize_amount(value: Any, currency: Any) -> Decimal:
        code = LedgerReadService._required_currency(currency, source="money")
        amount = Decimal(str(value or 0))
        validate_currency_amount_precision(amount, code)
        return quantize_currency_amount(amount, code)

    def _bounded_payment_occurrence_range(
        self,
        *,
        start_date: date | None,
        end_date: date | None,
    ) -> tuple[date, date]:
        today = self._today()
        default_days = 30
        max_days = 366

        if start_date is None and end_date is None:
            start = today
            end = today + timedelta(days=default_days)
        elif start_date is None:
            end = end_date or today
            start = end - timedelta(days=default_days)
        elif end_date is None:
            start = start_date
            end = start + timedelta(days=default_days)
        else:
            start = start_date
            end = end_date

        if end < start:
            raise ValueError("end_date must be on or after start_date")

        bounded_end = min(end, start + timedelta(days=max_days))
        return start, bounded_end

    def _installment_payment_occurrences(
        self,
        *,
        row: dict[str, Any],
        start_date: date,
        end_date: date,
        today: date,
    ) -> list[dict[str, Any]]:
        first_due_date = self._parse_date(row.get("start_date"))
        if first_due_date is None:
            return []

        try:
            installments_total = max(0, int(row.get("installments_total") or 0))
            installments_paid = max(0, int(row.get("installments_paid") or 0))
        except (TypeError, ValueError):
            return []

        installments_paid = min(installments_paid, installments_total)
        occurrences: list[dict[str, Any]] = []
        frequency = str(row.get("frequency") or "monthly")
        regular_amount = Decimal(
            str(row.get("regular_payment_amount") or row.get("installment_amount") or 0)
        )
        repayment_total_value = row.get("repayment_total") or row.get("total_amount")
        repayment_total = (
            Decimal(str(repayment_total_value))
            if repayment_total_value is not None
            else regular_amount * Decimal(installments_total)
        )
        currency = str(row.get("currency") or "")
        snapshot = (
            persisted_installment_schedule(row)
            if row.get("schedule_snapshot") is not None
            else None
        )
        for payment_number in range(1, installments_total + 1):
            entry = snapshot[payment_number - 1] if snapshot is not None else None
            due_date = scheduled_due_date(
                anchor_date=first_due_date,
                frequency=frequency,
                payment_number=payment_number,
            )
            is_paid = payment_number <= installments_paid
            if entry is not None:
                due_date = date.fromisoformat(entry["due_date"])
            if not is_paid and str(row.get("status") or "active") != "active":
                continue
            if start_date <= due_date <= end_date:
                occurrences.append(
                    self._payment_occurrence_payload(
                        source_type="installment",
                        source_id=str(row.get("id") or ""),
                        occurrence_date=due_date,
                        status=(
                            "posted"
                            if is_paid
                            else self._open_status(
                                occurrence_date=due_date,
                                today=today,
                            )
                        ),
                        name=str(row.get("name") or "Installment"),
                        amount=Decimal(entry["total"])
                        if entry is not None
                        else scheduled_installment_amount(
                            total_amount=repayment_total,
                            regular_amount=regular_amount,
                            installments_total=installments_total,
                            payment_number=payment_number,
                            currency=currency,
                        ),
                        currency=currency,
                        account_id=entry["account_id"]
                        if entry is not None
                        else row.get("account_id"),
                        category_id=entry["category_id"]
                        if entry is not None
                        else row.get("category_id"),
                        tags=entry["tags"] if entry is not None else row.get("tags"),
                        payment_number=payment_number,
                        installments_total=installments_total,
                        transaction_id=None,
                    )
                )

        return occurrences

    @staticmethod
    def _payment_occurrence_payload(
        *,
        source_type: str,
        source_id: str,
        occurrence_date: date,
        status: str,
        name: str,
        amount: Any,
        currency: Any,
        account_id: Any,
        category_id: Any,
        tags: Any,
        payment_number: int | None = None,
        installments_total: int | None = None,
        transaction_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "source_type": source_type,
            "source_id": source_id,
            "occurrence_date": occurrence_date.isoformat(),
            "status": status,
            "name": name,
            "amount": LedgerReadService._normalize_amount(amount, currency),
            "currency": LedgerReadService._required_currency(
                currency, source=source_type
            ),
            "account_id": str(account_id or ""),
            "category_id": str(category_id) if category_id else None,
            "tags": normalize_tags_for_api(tags),
            "payment_number": payment_number,
            "installments_total": installments_total,
            "transaction_id": transaction_id,
        }

    @staticmethod
    def _open_status(*, occurrence_date: date, today: date) -> str:
        return "overdue" if occurrence_date < today else "due"

    def _card_statement_preview_payload(
        self,
        account: dict[str, Any],
        pending_statement: dict[str, Any] | None,
    ) -> dict[str, Any]:
        credit_card = (
            account.get("credit_card")
            if isinstance(account.get("credit_card"), dict)
            else {}
        )
        forecast = {
            **{
                field: self._normalize_amount(
                    credit_card[f"next_statement_{profile_field}"],
                    account.get("currency_code"),
                )
                if credit_card.get(f"next_statement_{profile_field}") is not None
                else None
                for field, profile_field in (
                    ("previous_balance", "previous_balance"),
                    ("payments_credits", "payments_credits"),
                    ("statement_balance", "balance"),
                    ("paid_amount", "paid_amount"),
                    ("excluded_carry_amount", "excluded_carry_amount"),
                    ("balance_correction_amount", "balance_correction_amount"),
                )
            },
            "statement_amount": (
                self._normalize_amount(
                    credit_card.get("next_statement_amount"),
                    account.get("currency_code"),
                )
                if credit_card.get("next_statement_amount") is not None
                else None
            ),
            "new_charges": (
                self._normalize_amount(
                    credit_card.get("next_statement_new_charges"),
                    account.get("currency_code"),
                )
                if credit_card.get("next_statement_new_charges") is not None
                else None
            ),
            "cycle_start": credit_card.get("next_statement_cycle_start"),
            "cycle_end": credit_card.get("next_statement_cycle_end"),
            "due_date": self._forecast_due_date(credit_card),
            "source": "open_cycle_forecast",
        }
        return {
            **self._account_identity(account),
            "currency": self._required_currency(
                account.get("currency_code"), source="account"
            ),
            "forecast": forecast,
            "pending_statement": pending_statement,
        }

    @staticmethod
    def _forecast_due_date(credit_card: dict[str, Any]) -> str | None:
        if credit_card.get("next_statement_due_date") is not None:
            return credit_card["next_statement_due_date"]
        cycle_end = LedgerReadService._parse_date(
            credit_card.get("next_statement_cycle_end")
        )
        payment_due_day = credit_card.get("payment_due_day")
        if cycle_end is None or payment_due_day is None:
            return None
        try:
            return compute_due_date(cycle_end, int(payment_due_day)).isoformat()
        except (TypeError, ValueError):
            return None

    async def _pending_card_statement_by_account(
        self,
        account_ids: list[str],
        *,
        currencies_by_account: Mapping[str, str] | None = None,
    ) -> dict[str, dict[str, Any]]:
        ids = [str(account_id) for account_id in account_ids if str(account_id)]
        if not ids:
            return {}
        pending: dict[str, dict[str, Any]] = {}
        currency_map = currencies_by_account or {}
        today = self._today()
        for account_id in ids:
            currency = self._required_currency(
                currency_map.get(account_id), source="account"
            )
            statements = await self._statement_repo.list_statements(
                account_id,
                as_of=today,
            )
            actionable = [
                row
                for row in statements
                if row.get("recommendation_allowed") is True
                and row.get("reminder_state") in {"upcoming", "overdue"}
            ]
            if not actionable:
                continue
            row = min(
                actionable,
                key=lambda item: self._parse_date(item.get("due_date")) or date.max,
            )
            remaining = Decimal(str(row.get("remaining_due") or 0))
            payload = {
                "id": str(row.get("id") or ""),
                "account_id": account_id,
                "due_date": str(row.get("due_date") or ""),
                "closing_date": str(row.get("closing_date") or ""),
                "statement_balance": self._normalize_amount(
                    row.get("statement_balance"), currency
                ),
                "remaining_due": self._normalize_amount(remaining, currency),
                "minimum_payment_due": self._normalize_amount(
                    row.get("minimum_payment_due"), currency
                ),
                "paid_amount": self._normalize_amount(row.get("paid_amount"), currency),
                "status": str(row.get("reminder_state") or "upcoming"),
                "source": str(row.get("source") or "credit_card_statement"),
                "is_confirmed": bool(row.get("is_confirmed")),
            }
            pending[account_id] = payload
        return pending

    async def _actionable_card_statement_rows_by_account(
        self,
        account_ids: list[str],
        *,
        as_of: date | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Return every source-owned actionable finalized statement."""

        ids = [str(account_id) for account_id in account_ids if str(account_id)]
        actionable_by_account: dict[str, list[dict[str, Any]]] = {}
        effective_as_of = as_of or self._today()
        for account_id in ids:
            statements = await self._statement_repo.list_statements(
                account_id,
                as_of=effective_as_of,
            )
            rows: list[dict[str, Any]] = []
            for statement in statements:
                if statement.get("recommendation_allowed") is not True:
                    continue
                if statement.get("reminder_state") not in {"upcoming", "overdue"}:
                    continue
                rows.append(
                    {
                        **statement,
                        "account_id": account_id,
                        "remaining_due": statement.get("remaining_due"),
                        "paid_amount": statement.get("paid_amount"),
                        "status": statement.get("reminder_state"),
                    }
                )
            if rows:
                rows.sort(
                    key=lambda item: self._parse_date(item.get("due_date")) or date.max
                )
                actionable_by_account[account_id] = rows
        return actionable_by_account

    @staticmethod
    def _subscription_duplicate_groups(
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        active = [row for row in rows if row.get("active", True) is not False]
        groups: list[dict[str, Any]] = []
        used: set[str] = set()
        for idx, left in enumerate(active):
            left_id = str(left.get("id") or "")
            if left_id in used:
                continue
            matches = [left]
            for right in active[idx + 1 :]:
                right_id = str(right.get("id") or "")
                if right_id in used:
                    continue
                reason = LedgerReadService._subscription_duplicate_reason(left, right)
                if reason:
                    matches.append(dict(right))
            if len(matches) > 1:
                used.update(str(row.get("id") or "") for row in matches)
                groups.append(
                    {
                        "group_id": f"dup_{len(groups) + 1}",
                        "reason": "conservative_name_or_domain_amount_frequency_match",
                        "subscriptions": matches,
                    }
                )
        return groups

    @staticmethod
    def _subscription_duplicate_reason(
        left: dict[str, Any],
        right: dict[str, Any],
    ) -> str | None:
        if (
            str(left.get("currency") or "").upper()
            != str(right.get("currency") or "").upper()
        ):
            return None
        if (
            str(left.get("frequency") or "").lower()
            != str(right.get("frequency") or "").lower()
        ):
            return None
        left_amount = Decimal(str(left.get("amount") or 0))
        right_amount = Decimal(str(right.get("amount") or 0))
        tolerance = max(
            Decimal("1.00"),
            max(left_amount, right_amount) * Decimal("0.02"),
        )
        if abs(left_amount - right_amount) > tolerance:
            return None
        if LedgerReadService._normalized_domain(left.get("source_url")) and (
            LedgerReadService._normalized_domain(left.get("source_url"))
            == LedgerReadService._normalized_domain(right.get("source_url"))
        ):
            return "same_domain_amount_currency_frequency"
        left_name = LedgerReadService._normalized_name(left.get("name"))
        right_name = LedgerReadService._normalized_name(right.get("name"))
        if (
            left_name
            and right_name
            and SequenceMatcher(None, left_name, right_name).ratio() >= 0.88
        ):
            return "similar_name_amount_currency_frequency"
        return None

    @staticmethod
    def _normalized_name(value: Any) -> str:
        return "".join(ch for ch in str(value or "").casefold() if ch.isalnum())

    @staticmethod
    def _normalized_domain(value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
        host = parsed.netloc.casefold()
        if host.startswith("www."):
            host = host[4:]
        return host

    @staticmethod
    def _obligation_summary(obligations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        totals: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[tuple[str, str, str], int] = defaultdict(int)
        for item in obligations:
            key = (item["source_type"], item["currency"], item["payment_effect"])
            totals[key] += Decimal(str(item["amount"]))
            counts[key] += 1
        return [
            {
                "source_type": source_type,
                "currency": currency,
                "payment_effect": payment_effect,
                "amount": float(amount),
                "count": counts[(source_type, currency, payment_effect)],
            }
            for (source_type, currency, payment_effect), amount in sorted(
                totals.items()
            )
        ]
