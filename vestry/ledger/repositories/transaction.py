"""
Transaction repository backed by self-hosted ledger tables.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import (
    Date,
    Integer,
    String,
    and_,
    case,
    cast,
    func,
    or_,
    select,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by
from sqlalchemy.orm import aliased, load_only

from vestry.domain.entities import Transaction
from vestry.domain.entities.transaction import TransactionType
from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CurrentTransactionModel,
    FxExecutionContextModel,
    InstallmentModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.journal_projection import journal_transaction_relation
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    TAG_QUERY_UNTAGGED,
    business_tag_literals_for_filter,
)
from vestry.ledger.transaction_query import (
    LedgerTransactionAccountIdentity,
    LedgerTransactionQueryPage,
    LedgerTransactionQueryRequest,
    select_transaction_query_page,
)
from vestry.market.tools import MarketDataProvider


@dataclass(frozen=True, slots=True)
class MerchantExpenseRow:
    id: str
    amount: Decimal
    currency: str
    date: date
    description: str


class LedgerTransactionRepository(LedgerRepositoryBase):
    """Transaction CRUD + list operations."""

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider

    @staticmethod
    def posted_relation(ledger_id, *, as_of, entry_kind=None, known_at=None):
        """Composable posted records, with stored identities joined in SQL.

        This is a relation, not a page. Selection, ordering and aggregation belong
        to its consumer. Journal descriptions and category snapshots are returned
        verbatim; current category names cannot rewrite historical bookings.
        """
        relation = journal_transaction_relation(known_at=known_at)
        tx = relation.c
        source = aliased(AccountModel, name="source_account")
        destination = aliased(AccountModel, name="destination_account")
        fx = FxExecutionContextModel
        subscription = SubscriptionModel
        plan = InstallmentModel
        linked = aliased(InstallmentModel, name="source_plan")
        source_plans = (
            select(
                func.jsonb_agg(aggregate_order_by(cast(linked.id, String), linked.id))
            )
            .where(
                linked.ledger_id == tx.ledger_id,
                linked.source_transaction_id == tx.id,
            )
            .correlate(relation)
            .scalar_subquery()
        )
        occurrence = func.split_part(tx.external_ref, ":", 3)
        periodic = and_(
            tx.source_type.in_(("installment", "installment_fee")),
            func.split_part(tx.external_ref, ":", 1) == tx.source_type,
            func.split_part(tx.external_ref, ":", 2) == tx.source_id,
            occurrence.op("~")(r"^[1-9][0-9]*$"),
        )
        adjustment = and_(
            tx.source_type.in_(("installment", "installment_fee")),
            func.split_part(tx.external_ref, ":", 1) == "installment_adjustment",
            func.split_part(tx.external_ref, ":", 2) == tx.source_id,
        )
        installment_kind = case(
            (adjustment, "adjustment"),
            (and_(periodic, tx.source_type == "installment_fee"), "fee"),
            (periodic, "charge"),
        )
        statement = (
            select(
                cast(tx.id, String).label("transaction_id"),
                cast(tx.journal_entry_id, String).label("journal_entry_id"),
                tx.entry_kind,
                tx.type.label("transaction_type"),
                tx.amount,
                func.upper(tx.currency, type_=String).label("currency"),
                fx.original_amount,
                fx.original_currency,
                tx.date.label("transaction_date"),
                tx.description,
                tx.recorded_at,
                tx.notes,
                tx.exclude_from_ei,
                tx.exclude_from_budget,
                cast(tx.account_id, String).label("source_account_id"),
                source.name.label("source_account"),
                source.type.label("source_account_type"),
                source.is_system.label("source_account_is_system"),
                source.system_purpose.label("source_account_system_purpose"),
                cast(source.linked_account_id, String).label(
                    "source_account_linked_account_id"
                ),
                cast(tx.counter_account_id, String).label("destination_account_id"),
                destination.name.label("destination_account"),
                destination.type.label("destination_account_type"),
                destination.is_system.label("destination_account_is_system"),
                destination.system_purpose.label("destination_account_system_purpose"),
                cast(destination.linked_account_id, String).label(
                    "destination_account_linked_account_id"
                ),
                source.card_network,
                source.card_last4,
                cast(tx.category_id, String).label("category_id"),
                func.coalesce(
                    tx.category_snapshot["path"].astext,
                    tx.category_snapshot["name"].astext,
                ).label("category"),
                tx.tags,
                cast(subscription.id, String).label("subscription_id"),
                subscription.name.label("subscription_name"),
                installment_kind.label("installment_kind"),
                case((or_(periodic, adjustment), tx.source_id)).label(
                    "installment_plan_id"
                ),
                func.coalesce(source_plans, cast("[]", JSONB)).label(
                    "installment_source_plan_ids"
                ),
                case((periodic, cast(occurrence, Integer))).label(
                    "installment_payment_number"
                ),
                case((periodic, plan.installments_total)).label(
                    "installment_payments_total"
                ),
                tx.source_type,
                tx.source_id,
                tx.external_ref,
            )
            .join(
                source,
                and_(source.ledger_id == tx.ledger_id, source.id == tx.account_id),
            )
            .outerjoin(
                fx,
                and_(
                    fx.ledger_id == tx.ledger_id,
                    fx.journal_entry_id == tx.journal_entry_id,
                ),
            )
            .outerjoin(
                destination,
                and_(
                    destination.ledger_id == tx.ledger_id,
                    destination.id == tx.counter_account_id,
                ),
            )
            .outerjoin(
                subscription,
                and_(
                    subscription.ledger_id == tx.ledger_id,
                    tx.source_type == "subscription",
                    cast(subscription.id, String) == tx.source_id,
                ),
            )
            .outerjoin(
                plan,
                and_(
                    plan.ledger_id == tx.ledger_id,
                    tx.source_type.in_(("installment", "installment_fee")),
                    cast(plan.id, String) == tx.source_id,
                ),
            )
            .where(tx.ledger_id == ledger_id, tx.date <= as_of)
        )
        return statement.where(tx.entry_kind == entry_kind) if entry_kind else statement

    @staticmethod
    def tag_relation(ledger_id, *, as_of, known_at=None):
        relation = journal_transaction_relation(known_at=known_at)
        tx = relation.c
        tags = (
            func.jsonb_array_elements_text(tx.tags)
            .table_valued("tag", with_ordinality="position")
            .render_derived(name="tag_item")
        )
        return (
            select(
                cast(tx.id, String).label("transaction_id"),
                cast(tx.journal_entry_id, String).label("journal_entry_id"),
                cast(tags.c.tag, String).label("tag"),
                cast(tags.c.position, Integer).label("position"),
            )
            .select_from(relation)
            .join(tags, true())
            .where(tx.ledger_id == ledger_id, tx.date <= as_of)
        )

    async def bookkeeping_activity(self, *, days: int = 365) -> dict[str, Any]:
        """Count current posted transactions by their original booking time.

        Transfers count once, revisions keep the original booking date, and
        deleted/voided transactions are absent from the canonical projection.
        """
        timezone = resolve_ledger_timezone()
        end = ledger_business_date(tz=timezone)
        start = end - timedelta(days=days - 1)
        lower = datetime.combine(start, time.min, tzinfo=timezone)
        upper = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone)
        day = cast(
            func.timezone(timezone.key, CurrentTransactionModel.created_at), Date
        )
        counts: dict[date, int] = {}
        async with session_scope() as session:
            ledger = await self._find_existing_ledger(session, self._ledger_id)
            if ledger is not None:
                rows = (
                    await session.execute(
                        select(day, func.count(CurrentTransactionModel.id))
                        .where(
                            CurrentTransactionModel.ledger_id == ledger.id,
                            CurrentTransactionModel.created_at >= lower,
                            CurrentTransactionModel.created_at < upper,
                        )
                        .group_by(day)
                        .order_by(day)
                    )
                ).all()
                counts = dict(rows)
        return {
            "start_date": start,
            "end_date": end,
            "timezone": timezone.key,
            "days": [
                {
                    "date": start + timedelta(days=offset),
                    "count": counts.get(start + timedelta(days=offset), 0),
                }
                for offset in range(days)
            ],
        }

    async def source_records(self, transaction_ids=None):
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = await session.execute(
                self.source_record_relation(ledger_id, transaction_ids)
            )
            return {
                "items": [dict(row) for row in rows.mappings()],
                "query_scope": {
                    "ledger_id": str(ledger_id),
                    "transaction_ids": transaction_ids,
                },
            }

    def source_record_relation(self, ledger_id, transaction_ids=None):
        source = TransactionSourceIdentityModel
        query = select(
            cast(source.transaction_id, String).label("transaction_id"),
            source.provider,
            source.external_id,
            cast(source.source_account_id, String).label("account_id"),
            source.record_kind,
            source.is_primary,
            source.source_data_json.label("data_json"),
        ).where(source.ledger_id == ledger_id)
        if transaction_ids is not None:
            query = query.where(
                source.transaction_id.in_(
                    [self._coerce_uuid(value) for value in transaction_ids]
                )
            )
        return query.order_by(
            source.transaction_id, source.is_primary.desc(), source.id
        )

    async def import_match_evidence(self, probes):
        """Find every posted identity or financial candidate in one ledger snapshot."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            return (
                await session.execute(
                    text("""
                    WITH input AS (
                        SELECT * FROM jsonb_to_recordset(CAST(:probes AS jsonb))
                        AS i(ordinal int, account_id uuid, destination uuid, day date,
                             direction text, currency text, amount numeric,
                             sources jsonb)
                    ), sources AS (
                        SELECT i.ordinal, s.*
                        FROM input i CROSS JOIN LATERAL jsonb_to_recordset(i.sources)
                        AS s(provider text, account_id uuid, external_id text)
                    ), exact AS (
                        SELECT DISTINCT s.ordinal, t.id
                        FROM sources s
                        JOIN LATERAL (
                            SELECT transaction_id FROM transaction_source_identities
                            WHERE ledger_id = :ledger AND provider = s.provider
                              AND source_account_id = s.account_id
                              AND external_id = s.external_id
                            OFFSET 0
                        ) x ON true
                        JOIN LATERAL (
                            SELECT id FROM current_transactions
                            WHERE ledger_id = :ledger AND id = x.transaction_id
                            OFFSET 0
                        ) t ON true
                    ), unresolved AS (
                        SELECT i.* FROM input i WHERE NOT EXISTS (
                            SELECT 1 FROM exact e WHERE e.ordinal = i.ordinal
                        )
                    ), posted AS MATERIALIZED (
                        -- Scan each requested journal date once, regardless of the
                        -- number of notifications for that day.
                        SELECT t.id, d.day, t.account_id, t.counter_account_id, t.type,
                               COALESCE(fx.original_currency, t.currency) AS currency,
                               COALESCE(fx.original_amount, t.amount) AS amount
                        FROM (
                            SELECT DISTINCT day FROM unresolved WHERE day IS NOT NULL
                        ) d
                        CROSS JOIN LATERAL (
                            SELECT id, account_id, counter_account_id, type,
                                   journal_entry_id, currency, amount
                            FROM current_transactions
                            WHERE ledger_id = :ledger AND date = d.day
                            OFFSET 0
                        ) t
                        LEFT JOIN fx_execution_contexts fx
                          ON fx.journal_entry_id = t.journal_entry_id
                    )
                    SELECT ordinal, true AS exact_match, id FROM exact
                    UNION ALL
                    SELECT i.ordinal, false, t.id FROM unresolved i JOIN posted t
                      ON t.day = i.day AND t.account_id = i.account_id
                     AND t.type = i.direction
                     AND t.currency = i.currency AND t.amount = i.amount
                     AND t.counter_account_id IS NOT DISTINCT FROM i.destination
                    WHERE NOT EXISTS (
                          SELECT 1 FROM sources s
                          JOIN transaction_source_identities x
                            ON x.provider = s.provider
                            AND x.source_account_id = s.account_id
                          WHERE s.ordinal = i.ordinal AND x.transaction_id = t.id
                            AND x.ledger_id = :ledger
                      )
                    ORDER BY ordinal, id
                """),
                    {"probes": json.dumps(probes, default=str), "ledger": ledger_id},
                )
            ).all()

    async def list_business_tag_counts(self) -> dict[str, Any]:
        """Count the three budget tags among current revisions in this ledger."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            counts = (
                await session.execute(
                    select(
                        *(
                            func.count().filter(
                                CurrentTransactionModel.tags.contains([tag])
                            )
                            for tag in CANONICAL_LEDGER_TAGS
                        )
                    ).where(CurrentTransactionModel.ledger_id == ledger_id)
                )
            ).one()
        totals = sorted(
            zip(CANONICAL_LEDGER_TAGS, counts), key=lambda item: (-item[1], item[0])
        )
        return {
            "tags": [{"tag": tag, "count": count} for tag, count in totals if count],
            "total_transactions_with_business_tag": sum(counts),
        }

    @staticmethod
    def _normalize_filter_values(values: str | list[str] | None) -> list[str]:
        raw_values = [values] if isinstance(values, str) else values or []
        normalized: list[str] = []
        seen: set[str] = set()
        for value in raw_values:
            item = value.strip()
            if not item or item.casefold() == "all" or item in seen:
                continue
            seen.add(item)
            normalized.append(item)
        return normalized

    def _build_conditions(
        self,
        *,
        ledger_id,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | list[str] | None = None,
        category_ids: set[Any] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
        account_id: str | None = None,
        root_category_id: str | None = None,
        subscription_id: str | None = None,
        installment_id: str | None = None,
    ) -> list[Any]:
        conditions: list[Any] = [CurrentTransactionModel.ledger_id == ledger_id]
        if subscription_id is not None:
            subscription_uuid = self._coerce_uuid(subscription_id)
            if subscription_uuid is None:
                raise ValueError("Invalid subscription id")
            conditions.append(
                or_(
                    and_(
                        CurrentTransactionModel.source_type == "subscription",
                        CurrentTransactionModel.source_id == str(subscription_uuid),
                    ),
                    CurrentTransactionModel.id.in_(
                        select(SubscriptionOccurrenceBindingModel.transaction_id)
                        .join(
                            SubscriptionModel,
                            SubscriptionModel.id
                            == SubscriptionOccurrenceBindingModel.subscription_id,
                        )
                        .where(
                            SubscriptionModel.ledger_id == ledger_id,
                            SubscriptionOccurrenceBindingModel.subscription_id
                            == subscription_uuid,
                        )
                    ),
                )
            )
        if installment_id is not None:
            installment_uuid = self._coerce_uuid(installment_id)
            if installment_uuid is None:
                raise ValueError("Invalid installment id")
            conditions.append(
                or_(
                    and_(
                        CurrentTransactionModel.source_type.in_(
                            ("installment", "installment_fee")
                        ),
                        CurrentTransactionModel.source_id == str(installment_uuid),
                    ),
                    CurrentTransactionModel.id.in_(
                        select(InstallmentModel.source_transaction_id).where(
                            InstallmentModel.ledger_id == ledger_id,
                            InstallmentModel.id == installment_uuid,
                            InstallmentModel.source_transaction_id.is_not(None),
                        )
                    ),
                )
            )
        if account_id is not None:
            account_uuid = self._coerce_uuid(account_id)
            if account_uuid is None:
                raise ValueError("Invalid account id")
            conditions.append(
                or_(
                    CurrentTransactionModel.account_id == account_uuid,
                    CurrentTransactionModel.counter_account_id == account_uuid,
                )
            )
        if start_date is not None:
            conditions.append(CurrentTransactionModel.date >= start_date)
        if end_date is not None:
            conditions.append(CurrentTransactionModel.date <= end_date)
        if category_ids is not None:
            category_predicate = CurrentTransactionModel.category_id.in_(category_ids)
            if include_descendants:
                category_predicate = or_(
                    category_predicate,
                    CurrentTransactionModel.category_snapshot["root_id"].astext.in_(
                        [str(value) for value in category_ids]
                    ),
                )
            conditions.append(
                category_predicate
                if category_operator == "any"
                else or_(
                    CurrentTransactionModel.category_id.is_(None),
                    ~category_predicate,
                )
            )
        if root_category_id is not None:
            conditions.append(
                CurrentTransactionModel.category_snapshot["root_id"].astext
                == str(self._coerce_uuid(root_category_id))
            )
        tag_predicates: list[Any] = []
        for normalized_tag in self._normalize_filter_values(tag):
            if normalized_tag.casefold() == TAG_QUERY_UNTAGGED.casefold():
                has_canonical = or_(
                    *[
                        CurrentTransactionModel.tags.contains([label])
                        for label in CANONICAL_LEDGER_TAGS
                    ]
                )
                tag_predicates.append(~has_canonical)
            else:
                literals = business_tag_literals_for_filter(normalized_tag)
                if literals:
                    tag_predicates.append(
                        or_(
                            *[
                                CurrentTransactionModel.tags.contains([lit])
                                for lit in literals
                            ]
                        )
                    )
        if tag_predicates:
            tag_predicate = or_(*tag_predicates)
            conditions.append(
                tag_predicate if tag_operator == "any" else ~tag_predicate
            )
        return conditions

    async def get_balances_after(
        self, account_id: str, transactions: list[Transaction]
    ):
        from vestry.ledger.services.transaction_balances import (
            transaction_balances_after,
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            account = (
                await session.execute(
                    select(AccountModel).where(
                        AccountModel.id == self._coerce_uuid(account_id),
                        AccountModel.ledger_id == ledger_id,
                    )
                )
            ).scalar_one_or_none()
            if account is None:
                return {}, None
            balances = await transaction_balances_after(
                session=session, account=account, transactions=transactions
            )
            return balances, account.currency

    async def get_all(
        self,
        limit: int = 500,
        max_pages: int = 20,
        *,
        as_of: date | None = None,
        transaction_type: str | None = None,
        include_fx: bool = True,
    ) -> list[Transaction]:
        total_limit = max(1, limit) * max(1, max_pages)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(CurrentTransactionModel).where(
                CurrentTransactionModel.ledger_id == ledger_id
            )
            if as_of is not None:
                stmt = stmt.where(CurrentTransactionModel.date <= as_of)
            if transaction_type is not None:
                stmt = stmt.where(CurrentTransactionModel.type == transaction_type)
            stmt = stmt.order_by(
                CurrentTransactionModel.date.desc(),
                CurrentTransactionModel.created_at.desc(),
                CurrentTransactionModel.id.desc(),
            ).limit(total_limit)
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows, include_fx=include_fx)

    async def iter_expenses_for_merchant_summary(
        self,
        *,
        start_date: date,
        end_date: date,
        account_ids: tuple[str, ...],
        category_ids: tuple[str, ...],
        currencies: tuple[str, ...],
    ) -> AsyncIterator[MerchantExpenseRow]:
        """Stream the complete expense frontier for server-side aggregation."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            conditions: list[Any] = [
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.type == TransactionType.EXPENSE.value,
                CurrentTransactionModel.date >= start_date,
                CurrentTransactionModel.date <= end_date,
            ]
            if account_ids:
                conditions.append(
                    or_(
                        cast(CurrentTransactionModel.account_id, String).in_(
                            account_ids
                        ),
                        cast(CurrentTransactionModel.counter_account_id, String).in_(
                            account_ids
                        ),
                    )
                )
            if category_ids:
                conditions.append(
                    cast(CurrentTransactionModel.category_id, String).in_(category_ids)
                )
            if currencies:
                conditions.append(
                    func.upper(CurrentTransactionModel.currency).in_(currencies)
                )
            result = await session.stream(
                select(
                    CurrentTransactionModel.id,
                    CurrentTransactionModel.amount,
                    CurrentTransactionModel.currency,
                    CurrentTransactionModel.date,
                    CurrentTransactionModel.description,
                )
                .where(and_(*conditions))
                .order_by(
                    CurrentTransactionModel.date.asc(),
                    CurrentTransactionModel.id.asc(),
                )
            )
            async for row in result.mappings():
                yield MerchantExpenseRow(
                    id=str(row["id"]),
                    amount=Decimal(str(row["amount"])),
                    currency=str(row["currency"]),
                    date=row["date"],
                    description=str(row["description"] or ""),
                )

    async def get_by_id(self, transaction_id: str) -> Transaction | None:
        """Return one actor-ledger transaction with the full editable projection."""
        try:
            resolved_id = self._coerce_uuid(transaction_id)
        except ValueError:
            return None
        if resolved_id is None:
            return None

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.scalar(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.ledger_id == ledger_id,
                    CurrentTransactionModel.id == resolved_id,
                )
            )
            if row is None:
                return None
            return (await self._map_many(session, [row]))[0]

    def _query_source_transaction(self, row: Any) -> Transaction:
        """Use identical raw journal fields for frontier and page validation."""
        return Transaction(
            id=str(row.id),
            amount=self._to_decimal(row.amount),
            currency=str(row.currency),
            transaction_type={
                "income": TransactionType.INCOME,
                "expense": TransactionType.EXPENSE,
                "transfer": TransactionType.TRANSFER,
                "investment": TransactionType.INVESTMENT,
            }.get(str(row.type), TransactionType.EXPENSE),
            date=row.date,
            description=str(row.description or ""),
            notes=row.notes,
            journal_entry_id=str(row.journal_entry_id),
            entry_kind=str(row.entry_kind),
            source_account_id=self._uuid_str(row.account_id),
            destination_account_id=self._uuid_str(row.counter_account_id),
            category_id=self._uuid_str(row.category_id),
            tags=list(row.tags or []),
            exclude_from_ei=bool(row.exclude_from_ei),
            exclude_from_budget=bool(row.exclude_from_budget),
        )

    async def query_transactions(
        self,
        request: LedgerTransactionQueryRequest,
        *,
        selection=None,
    ) -> LedgerTransactionQueryPage:
        """Return one source-revision-bound page plus the complete match frontier."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            conditions: list[Any] = [
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.date <= request.end_date,
                CurrentTransactionModel.type.in_(request.transaction_types),
            ]
            if request.exclude_from_ei is not None:
                conditions.append(
                    CurrentTransactionModel.exclude_from_ei.is_(request.exclude_from_ei)
                )
            if request.exclude_from_budget is not None:
                conditions.append(
                    CurrentTransactionModel.exclude_from_budget.is_(
                        request.exclude_from_budget
                    )
                )
            if request.start_date is not None:
                conditions.append(CurrentTransactionModel.date >= request.start_date)
            if request.entry_kinds_any:
                conditions.append(
                    CurrentTransactionModel.entry_kind.in_(request.entry_kinds_any)
                )
            if request.account_ids_any:
                conditions.append(
                    or_(
                        cast(CurrentTransactionModel.account_id, String).in_(
                            request.account_ids_any
                        ),
                        cast(CurrentTransactionModel.counter_account_id, String).in_(
                            request.account_ids_any
                        ),
                    )
                )
            if request.category_ids_any:
                conditions.append(
                    cast(CurrentTransactionModel.category_id, String).in_(
                        request.category_ids_any
                    )
                )
            if request.tags_any:
                tag_predicates: list[Any] = []
                for requested_tag in request.tags_any:
                    literals = business_tag_literals_for_filter(requested_tag)
                    tag_predicates.extend(
                        CurrentTransactionModel.tags.contains([literal])
                        for literal in literals
                    )
                conditions.append(or_(*tag_predicates))
            if request.currencies_any:
                conditions.append(
                    func.upper(CurrentTransactionModel.currency).in_(
                        request.currencies_any
                    )
                )
            if request.currencies_exclude:
                conditions.append(
                    func.upper(CurrentTransactionModel.currency).not_in(
                        request.currencies_exclude
                    )
                )
            if request.amount_min is not None:
                conditions.append(CurrentTransactionModel.amount >= request.amount_min)
            if request.amount_max is not None:
                conditions.append(CurrentTransactionModel.amount <= request.amount_max)

            # Page membership and source evidence share one database read. A
            # second projection can omit fields or observe a different revision.
            statement = select(CurrentTransactionModel).where(and_(*conditions))
            if selection is not None:
                statement = selection.apply(statement, CurrentTransactionModel)
            models = list(await session.scalars(statement))
            candidates = [self._query_source_transaction(row) for row in models]
            selection = select_transaction_query_page(candidates, request)
            model_by_id = {str(row.id): row for row in models}
            ordered_models = [
                model_by_id[record_key] for record_key in selection.selected_record_keys
            ]
            account_models = {}
            if ordered_models:
                account_models = await self._load_transaction_accounts(
                    session, ordered_models
                )
                mapped_rows = await self._map_many(
                    session,
                    ordered_models,
                    account_models=account_models,
                    include_fx=False,
                )
            else:
                mapped_rows = []
            reporting_currency = None
            reporting_amounts = []
            if request.include_reporting_amount:
                reporting_currency = await load_reporting_currency(session, ledger_id)
                analytics = LedgerAnalyticsRepository(
                    ledger_id=str(ledger_id),
                    market_data_provider=self._market_data_provider,
                )
                reporting_amounts = await analytics.convert_projection_amounts_to_base(
                    [(tx.amount, tx.currency, tx.date) for tx in mapped_rows],
                    session=session,
                    ledger_id=ledger_id,
                    reporting_currency=reporting_currency,
                )
            return LedgerTransactionQueryPage(
                ledger_id=str(ledger_id),
                rows=tuple(mapped_rows),
                reporting_currency=reporting_currency,
                reporting_amounts=tuple(reporting_amounts),
                account_identities=tuple(
                    LedgerTransactionAccountIdentity(
                        id=str(account.id),
                        name=account.name,
                        card_network=account.card_network,
                        card_last4=account.card_last4,
                    )
                    for account in account_models.values()
                ),
                record_keys=selection.record_keys,
                record_dates=selection.record_dates,
                source_revision=selection.source_revision,
                start_index=selection.start_index,
                next_record_id=selection.next_record_id,
            )

    async def get_transactions_by_ids(
        self, transaction_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Minimal identity fields for referenced transactions.

        Used to show which ledger transaction a CSV duplicate match refers to.
        """
        ids = []
        for raw in transaction_ids:
            try:
                coerced = self._coerce_uuid(str(raw))
            except ValueError:
                continue
            if coerced is not None:
                ids.append(coerced)
        if not ids:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(CurrentTransactionModel).where(
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.id.in_(ids),
            )
            rows = (await session.execute(stmt)).scalars().all()
        return [
            {
                "id": str(row.id),
                "description": row.description,
                "date": row.date.isoformat(),
                "amount": float(row.amount),
                "currency": row.currency,
            }
            for row in rows
        ]

    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
        tag: str | list[str] | None = None,
        category_id: str | list[str] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
        account_id: str | None = None,
        root_category_id: str | None = None,
        subscription_id: str | None = None,
        installment_id: str | None = None,
    ) -> list[Transaction]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            category_ids = {
                self._coerce_uuid(value)
                for value in self._normalize_filter_values(category_id)
            } or None
            conditions = self._build_conditions(
                ledger_id=ledger_id,
                start_date=start_date,
                end_date=end_date,
                account_id=account_id,
                root_category_id=root_category_id,
                subscription_id=subscription_id,
                installment_id=installment_id,
                tag=tag,
                category_ids=category_ids,
                include_descendants=include_descendants,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )
            stmt = (
                select(CurrentTransactionModel)
                .where(and_(*conditions))
                .order_by(
                    CurrentTransactionModel.date.desc(),
                    CurrentTransactionModel.created_at.desc(),
                    CurrentTransactionModel.id.desc(),
                )
            )
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows)

    @staticmethod
    def _ordered_page_statement(*, offset: int, limit: int):
        return (
            select(CurrentTransactionModel)
            .order_by(
                CurrentTransactionModel.date.desc(),
                CurrentTransactionModel.created_at.desc(),
                CurrentTransactionModel.id.desc(),
            )
            .offset(offset)
            .limit(limit)
        )

    async def subscription_charge_counts(
        self, *, start_date: date, limit: int = 500
    ) -> dict[str, int]:
        """Project the existing recent-page counting rule without monetary data."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = (
                self._ordered_page_statement(offset=0, limit=limit)
                .options(
                    load_only(
                        CurrentTransactionModel.ledger_id,
                        CurrentTransactionModel.date,
                        CurrentTransactionModel.source_type,
                        CurrentTransactionModel.source_id,
                    )
                )
                .where(and_(*self._build_conditions(ledger_id=ledger_id)))
            )
            rows = (await session.scalars(stmt)).all()
            linked = [
                identity
                for row in rows
                if row.date >= start_date
                if (identity := self._subscription_source_id(transaction_row=row))
                is not None
            ]
            if not linked:
                return {}
            visible = set(
                await session.scalars(
                    select(SubscriptionModel.id).where(
                        SubscriptionModel.ledger_id == ledger_id,
                        SubscriptionModel.id.in_(set(linked)),
                    )
                )
            )
            return dict(
                Counter(str(identity) for identity in linked if identity in visible)
            )

    async def get_page(
        self,
        page: int,
        limit: int = 50,
        tag: str | list[str] | None = None,
        user_id: str | None = None,
        category_id: str | list[str] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
        account_id: str | None = None,
        root_category_id: str | None = None,
        subscription_id: str | None = None,
        installment_id: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> tuple[list[Transaction], int]:
        if user_id and user_id != self._owner_user_id:
            scoped = type(self)(
                ledger_id=self._ledger_id,
                market_data_provider=self._market_data_provider,
                owner_user_id=user_id,
            )
            return await scoped.get_page(
                page=page,
                limit=limit,
                account_id=account_id,
                root_category_id=root_category_id,
                subscription_id=subscription_id,
                installment_id=installment_id,
                start_date=start_date,
                end_date=end_date,
                tag=tag,
                category_id=category_id,
                include_descendants=include_descendants,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )

        safe_page = max(1, page)
        safe_limit = max(1, limit)
        offset = (safe_page - 1) * safe_limit

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            category_ids = {
                self._coerce_uuid(value)
                for value in self._normalize_filter_values(category_id)
            } or None
            conditions = self._build_conditions(
                ledger_id=ledger_id,
                account_id=account_id,
                root_category_id=root_category_id,
                subscription_id=subscription_id,
                installment_id=installment_id,
                start_date=start_date,
                end_date=end_date,
                tag=tag,
                category_ids=category_ids,
                include_descendants=include_descendants,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )
            count_stmt = select(func.count(CurrentTransactionModel.id))
            list_stmt = self._ordered_page_statement(offset=offset, limit=safe_limit)
            count_stmt = count_stmt.where(and_(*conditions))
            list_stmt = list_stmt.where(and_(*conditions))

            total = await session.scalar(count_stmt)
            rows = (await session.execute(list_stmt)).scalars().all()
            return await self._map_many(session, rows), int(total or 0)

    async def get_summary(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | list[str] | None = None,
        category_id: str | list[str] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
    ) -> dict[str, float | int]:
        analytics = LedgerAnalyticsRepository(
            ledger_id=self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        return await analytics.get_transaction_summary(
            start_date=start_date,
            end_date=end_date,
            tag=tag,
            category_id=category_id,
            include_descendants=include_descendants,
            tag_operator=tag_operator,
            category_operator=category_operator,
        )

    async def get_category_breakdown(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        tag: str | None = None,
    ) -> list[dict[str, float | int | str]]:
        analytics = LedgerAnalyticsRepository(
            ledger_id=self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        result = await analytics.get_transaction_category_breakdown(
            start_date=start_date,
            end_date=end_date,
            tag=tag,
        )
        return list(result["items"])

    async def get_account_identities(self) -> list[dict[str, Any]]:
        """Account references for writes; balances belong to the reporting path."""
        return await LedgerAccountRepository(
            ledger_id=self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        ).get_account_identities(include_goal_virtual=False)

    async def get_all_accounts(self) -> list[dict[str, Any]]:
        repo = LedgerAccountRepository(
            ledger_id=self._ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=self._owner_user_id,
        )
        return await repo.get_all_accounts()

    async def get_categories(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(CategoryModel)
                        .where(CategoryModel.ledger_id == ledger_id)
                        .order_by(CategoryModel.name.asc())
                    )
                )
                .scalars()
                .all()
            )
            rows = [
                row
                for row in rows
                if not is_internal_category_name(row.name) and row.archived_at is None
            ]
            row_by_id = {row.id: row for row in rows}
            child_ids = {row.parent_id for row in rows if row.parent_id is not None}
            return [
                {
                    "id": self._uuid_str(c.id),
                    "name": c.name,
                    "notes": c.notes,
                    "icon_key": c.icon_key,
                    "parent_id": self._uuid_str(c.parent_id),
                    "type": c.type,
                    "full_path": self._category_path_from_map(c, row_by_id),
                    "is_leaf": c.id not in child_ids,
                    "is_budgetable": bool(c.is_budgetable),
                }
                for c in rows
            ]

    @staticmethod
    async def _load_transaction_accounts(session, rows):
        account_ids = {
            account_id
            for row in rows
            for account_id in (row.account_id, row.counter_account_id)
            if account_id is not None
        }
        if not account_ids:
            return {}
        accounts = await session.scalars(
            select(AccountModel)
            .options(
                load_only(
                    AccountModel.id,
                    AccountModel.ledger_id,
                    AccountModel.name,
                    AccountModel.type,
                    AccountModel.card_network,
                    AccountModel.card_last4,
                )
            )
            .where(
                AccountModel.ledger_id.in_({row.ledger_id for row in rows}),
                AccountModel.id.in_(account_ids),
            )
        )
        return {account.id: account for account in accounts}

    async def _map_many(
        self,
        session,
        rows: list[CurrentTransactionModel],
        *,
        account_models=None,
        include_fx: bool = True,
    ) -> list[Transaction]:
        if not rows:
            return []
        if account_models is None:
            account_models = await self._load_transaction_accounts(session, rows)
        links = await self._installment_source_links(session, rows)
        ledger_ids = {row.ledger_id for row in rows}
        subscription_ids = {
            self._subscription_source_id(transaction_row=row) for row in rows
        }
        subscription_ids.discard(None)
        subscriptions = {}
        if subscription_ids:
            subscriptions = {
                row.id: row
                for row in await session.scalars(
                    select(SubscriptionModel).where(
                        SubscriptionModel.ledger_id.in_(ledger_ids),
                        SubscriptionModel.id.in_(subscription_ids),
                    )
                )
            }
        plan_ids = {
            self._coerce_uuid(row.source_id)
            for row in rows
            if row.source_type in {"installment", "installment_fee"} and row.source_id
        }
        plan_ids.discard(None)
        plans = {}
        if plan_ids:
            plans = {
                row.id: row
                for row in await session.scalars(
                    select(InstallmentModel).where(
                        InstallmentModel.ledger_id.in_(ledger_ids),
                        InstallmentModel.id.in_(plan_ids),
                    )
                )
            }
        fx_contexts = {}
        if include_fx:
            fx_contexts = {
                row.journal_entry_id: row
                for row in await session.scalars(
                    select(FxExecutionContextModel).where(
                        FxExecutionContextModel.ledger_id.in_(ledger_ids),
                        FxExecutionContextModel.journal_entry_id.in_(
                            {row.journal_entry_id for row in rows}
                        ),
                    )
                )
            }
        return [
            self._map_one(
                row,
                source=account_models.get(row.account_id),
                destination=account_models.get(row.counter_account_id),
                subscription_row=subscriptions.get(
                    self._subscription_source_id(transaction_row=row)
                ),
                plan=plans.get(self._coerce_uuid(row.source_id))
                if row.source_type in {"installment", "installment_fee"}
                else None,
                fx_row=fx_contexts.get(row.journal_entry_id),
                source_plan_ids=links.get(str(row.id), []),
            )
            for row in rows
        ]

    def _subscription_source_id(
        self,
        *,
        transaction_row: CurrentTransactionModel,
    ):
        if (
            transaction_row.source_type != "subscription"
            or not transaction_row.source_id
        ):
            return None
        return self._coerce_uuid(transaction_row.source_id)

    async def _installment_source_links(self, session, rows) -> dict[str, list[str]]:
        if not rows:
            return {}
        # One read per page, including completed contracts. Source purchases
        # are not necessarily payment 1; expose the persisted relation itself.
        ledger_transactions = {}
        for row in rows:
            ledger_transactions.setdefault(row.ledger_id, []).append(row.id)
        records = await session.scalar(
            select(
                func.jsonb_agg(
                    func.jsonb_build_object(
                        "transaction_id",
                        InstallmentModel.source_transaction_id,
                        "plan_id",
                        InstallmentModel.id,
                    )
                )
            ).where(
                or_(
                    *(
                        and_(
                            InstallmentModel.ledger_id == ledger_id,
                            InstallmentModel.source_transaction_id.in_(transaction_ids),
                        )
                        for ledger_id, transaction_ids in ledger_transactions.items()
                    )
                )
            )
        )
        links: dict[str, list[str]] = {}
        for record in records or []:
            links.setdefault(str(record["transaction_id"]), []).append(
                str(record["plan_id"])
            )
        return {key: sorted(values) for key, values in links.items()}

    def _map_one(
        self,
        row: CurrentTransactionModel,
        *,
        source: AccountModel | None,
        destination: AccountModel | None,
        subscription_row: SubscriptionModel | None,
        plan: InstallmentModel | None,
        fx_row: FxExecutionContextModel | None,
        source_plan_ids: list[str],
    ) -> Transaction:
        source_account_name = source.name if source is not None else None
        destination_account_name = destination.name if destination is not None else None
        category_name = None
        category_path = None
        category_icon_key = None
        if row.category_snapshot is not None:
            category_name = row.category_snapshot["name"]
            category_path = row.category_snapshot["path"]
            category_icon_key = row.category_snapshot.get("icon_key")

        tx_type = {
            "income": TransactionType.INCOME,
            "expense": TransactionType.EXPENSE,
            "transfer": TransactionType.TRANSFER,
            "investment": TransactionType.INVESTMENT,
        }.get(row.type, TransactionType.EXPENSE)
        description = row.description
        installment_kind: Literal["charge", "fee", "adjustment"] | None = None
        payment_number = None
        payments_total = None
        if row.source_type in {"installment", "installment_fee"} and row.source_id:
            occurrence = row.external_ref or ""
            prefix = f"{row.source_type}:{row.source_id}:"
            if occurrence.startswith(f"installment_adjustment:{row.source_id}:"):
                installment_kind = "adjustment"
            elif occurrence.startswith(prefix) and occurrence[len(prefix) :].isdigit():
                payment_number = int(occurrence[len(prefix) :])
                if payment_number > 0:
                    installment_kind = (
                        "fee" if row.source_type == "installment_fee" else "charge"
                    )
                else:
                    payment_number = None

            if installment_kind is not None:
                if plan is not None and plan.ledger_id == row.ledger_id:
                    payments_total = plan.installments_total if payment_number else None

                # Normalize legacy labels only for a proven source occurrence.
                # Keep the posted journal and user-authored descriptions intact.
                if installment_kind == "adjustment":
                    if (
                        plan is not None
                        and plan.ledger_id == row.ledger_id
                        and description == f"Installment adjustment: {plan.name}"
                    ):
                        description = plan.name
                else:
                    label_prefix = (
                        "Installment fee"
                        if installment_kind == "fee"
                        else "Installment"
                    )
                    legacy = re.fullmatch(
                        rf"{label_prefix}: (.+) \({payment_number}/([1-9]\d*)\)",
                        description,
                        flags=re.DOTALL,
                    )
                    if legacy:
                        description = legacy[1]
                        payments_total = int(legacy[2])

        return Transaction(
            id=self._uuid_str(row.id) or "",
            amount=self._to_decimal(row.amount),
            currency=row.currency,
            transaction_type=tx_type,
            date=row.date,
            description=description,
            notes=row.notes,
            ledger_id=self._uuid_str(row.ledger_id),
            category=category_path or category_name,
            category_id=self._uuid_str(row.category_id),
            category_name=category_name,
            category_path=category_path,
            category_icon_key=category_icon_key,
            source_account=source_account_name,
            destination_account=destination_account_name,
            source_account_id=self._uuid_str(row.account_id),
            destination_account_id=self._uuid_str(row.counter_account_id),
            source_account_type=source.type if source is not None else None,
            destination_account_type=destination.type
            if row.counter_account_id and destination_account_name
            else None,
            tags=row.tags or [],
            external_id=row.external_ref,
            installment_kind=installment_kind,
            installment_plan_id=str(row.source_id)
            if installment_kind is not None
            else None,
            installment_source_plan_ids=source_plan_ids,
            installment_payment_number=payment_number,
            installment_payments_total=payments_total,
            journal_entry_id=str(row.journal_entry_id),
            entry_kind=row.entry_kind,
            subscription_id=self._uuid_str(subscription_row.id)
            if subscription_row is not None
            else None,
            subscription_name=subscription_row.name
            if subscription_row is not None
            else None,
            subscription_source_url=subscription_row.source_url
            if subscription_row is not None
            else None,
            subscription_icon_key=subscription_row.icon_key
            if subscription_row is not None
            else None,
            subscription_icon_url=subscription_row.icon_url
            if subscription_row is not None
            else None,
            original_amount=self._to_decimal(fx_row.original_amount)
            if fx_row is not None
            else None,
            original_currency=fx_row.original_currency if fx_row is not None else None,
            settled_amount=self._to_decimal(fx_row.settled_amount)
            if fx_row is not None
            else self._to_decimal(row.amount),
            settled_currency=fx_row.settled_currency
            if fx_row is not None
            else row.currency,
            executed_fx_rate=self._to_decimal(fx_row.executed_rate)
            if fx_row is not None
            else None,
            fx_fee_amount=self._to_decimal(fx_row.fee_amount)
            if fx_row is not None and fx_row.fee_amount is not None
            else None,
            fx_fee_currency=fx_row.fee_currency if fx_row is not None else None,
            fx_rate_source=fx_row.source if fx_row is not None else None,
            reference_fx_rate=self._to_decimal(fx_row.reference_rate)
            if fx_row is not None and fx_row.reference_rate is not None
            else None,
            reference_fx_rate_source=(
                fx_row.reference_rate_source if fx_row is not None else None
            ),
            fx_gain_loss_amount=self._to_decimal(fx_row.gain_loss_amount)
            if fx_row is not None and fx_row.gain_loss_amount is not None
            else None,
            fx_gain_loss_currency=(
                fx_row.gain_loss_currency if fx_row is not None else None
            ),
            exclude_from_budget=bool(row.exclude_from_budget),
            exclude_from_ei=bool(row.exclude_from_ei),
            created_at=row.created_at,
        )

    def _category_path_from_map(
        self,
        category: CategoryModel,
        row_by_id: dict[Any, CategoryModel],
    ) -> str:
        names = [category.name]
        cursor = category.parent_id
        visited = {category.id}

        while cursor is not None and cursor not in visited:
            parent = row_by_id.get(cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))
