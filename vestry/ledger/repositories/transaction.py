"""
Transaction repository backed by self-hosted ledger tables.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import String, and_, cast, func, or_, select

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.domain.entities import Transaction
from vestry.domain.entities.transaction import TransactionType
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    FxExecutionContextModel,
    JournalEntryModel,
    LedgerModel,
    SubscriptionModel,
    TransactionModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    TAG_QUERY_UNTAGGED,
    business_tag_literals_for_filter,
    extract_business_tag_from_stored,
    short_business_tag_label,
)
from vestry.ledger.transaction_query import (
    LedgerTransactionQueryPage,
    LedgerTransactionQueryRequest,
    select_transaction_query_page,
    validate_selected_transaction_snapshot,
)


@dataclass(frozen=True, slots=True)
class MerchantExpenseRow:
    id: str
    amount: Decimal
    currency: str
    date: date
    description: str


class LedgerTransactionRepository(LedgerRepositoryBase):
    """Transaction CRUD + list operations."""

    async def list_business_tag_counts(self) -> dict[str, Any]:
        """Distinct 长标签 with row counts (system/import tags ignored)."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(TransactionModel.tags).where(
                TransactionModel.ledger_id == ledger_id
            )
            rows = (await session.execute(stmt)).all()
        counter: Counter[str] = Counter()
        total_tagged = 0
        for (tags,) in rows:
            raw = extract_business_tag_from_stored(tags)
            if raw is None:
                continue
            key = short_business_tag_label(raw)
            counter[key] += 1
            total_tagged += 1
        items = [
            {"tag": tag, "count": count}
            for tag, count in sorted(
                counter.items(), key=lambda item: (-item[1], item[0])
            )
        ]
        return {
            "tags": items,
            "total_transactions_with_business_tag": total_tagged,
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
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
    ) -> list[Any]:
        conditions: list[Any] = [TransactionModel.ledger_id == ledger_id]
        if start_date is not None:
            conditions.append(TransactionModel.date >= start_date)
        if end_date is not None:
            conditions.append(TransactionModel.date <= end_date)
        if category_ids is not None:
            category_predicate = TransactionModel.category_id.in_(category_ids)
            conditions.append(
                category_predicate
                if category_operator == "any"
                else or_(TransactionModel.category_id.is_(None), ~category_predicate)
            )
        tag_predicates: list[Any] = []
        for normalized_tag in self._normalize_filter_values(tag):
            if normalized_tag.casefold() == TAG_QUERY_UNTAGGED.casefold():
                has_canonical = or_(
                    *[
                        TransactionModel.tags.contains([label])
                        for label in CANONICAL_LEDGER_TAGS
                    ]
                )
                tag_predicates.append(~has_canonical)
            else:
                literals = business_tag_literals_for_filter(normalized_tag)
                if literals:
                    tag_predicates.append(
                        or_(
                            *[TransactionModel.tags.contains([lit]) for lit in literals]
                        )
                    )
        if tag_predicates:
            tag_predicate = or_(*tag_predicates)
            conditions.append(
                tag_predicate if tag_operator == "any" else ~tag_predicate
            )
        return conditions

    async def get_all(self, limit: int = 500, max_pages: int = 20) -> list[Transaction]:
        total_limit = max(1, limit) * max(1, max_pages)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = (
                select(TransactionModel)
                .order_by(
                    TransactionModel.date.desc(), TransactionModel.created_at.desc()
                )
                .where(TransactionModel.ledger_id == ledger_id)
                .limit(total_limit)
            )
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows)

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
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.type == TransactionType.EXPENSE.value,
                TransactionModel.date >= start_date,
                TransactionModel.date <= end_date,
            ]
            if account_ids:
                conditions.append(
                    or_(
                        cast(TransactionModel.account_id, String).in_(account_ids),
                        cast(TransactionModel.counter_account_id, String).in_(
                            account_ids
                        ),
                    )
                )
            if category_ids:
                conditions.append(
                    cast(TransactionModel.category_id, String).in_(category_ids)
                )
            if currencies:
                conditions.append(func.upper(TransactionModel.currency).in_(currencies))
            result = await session.stream(
                select(
                    TransactionModel.id,
                    TransactionModel.amount,
                    TransactionModel.currency,
                    TransactionModel.date,
                    TransactionModel.description,
                )
                .where(and_(*conditions))
                .order_by(TransactionModel.date.asc(), TransactionModel.id.asc())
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
                select(TransactionModel).where(
                    TransactionModel.ledger_id == ledger_id,
                    TransactionModel.id == resolved_id,
                )
            )
            if row is None:
                return None
            return await self._map_one(session, row)

    async def query_transactions(
        self,
        request: LedgerTransactionQueryRequest,
    ) -> LedgerTransactionQueryPage:
        """Return one source-revision-bound page plus the complete match frontier."""

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            conditions: list[Any] = [
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.date <= request.end_date,
                TransactionModel.type.in_(request.transaction_types),
            ]
            if request.start_date is not None:
                conditions.append(TransactionModel.date >= request.start_date)
            if request.account_ids_any:
                conditions.append(
                    or_(
                        cast(TransactionModel.account_id, String).in_(
                            request.account_ids_any
                        ),
                        cast(TransactionModel.counter_account_id, String).in_(
                            request.account_ids_any
                        ),
                    )
                )
            if request.category_ids_any:
                conditions.append(
                    cast(TransactionModel.category_id, String).in_(
                        request.category_ids_any
                    )
                )
            if request.tags_any:
                tag_predicates: list[Any] = []
                for requested_tag in request.tags_any:
                    literals = business_tag_literals_for_filter(requested_tag)
                    tag_predicates.extend(
                        TransactionModel.tags.contains([literal])
                        for literal in literals
                    )
                conditions.append(or_(*tag_predicates))
            if request.currencies_any:
                conditions.append(
                    func.upper(TransactionModel.currency).in_(request.currencies_any)
                )
            if request.amount_min is not None:
                conditions.append(TransactionModel.amount >= request.amount_min)
            if request.amount_max is not None:
                conditions.append(TransactionModel.amount <= request.amount_max)

            frontier_rows = (
                await session.execute(
                    select(
                        TransactionModel.id,
                        TransactionModel.amount,
                        TransactionModel.currency,
                        TransactionModel.type,
                        TransactionModel.date,
                        TransactionModel.description,
                        TransactionModel.account_id,
                        TransactionModel.counter_account_id,
                        TransactionModel.category_id,
                        TransactionModel.tags,
                    ).where(and_(*conditions))
                )
            ).all()
            candidates = [
                Transaction(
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
                    source_account_id=self._uuid_str(row.account_id),
                    destination_account_id=self._uuid_str(row.counter_account_id),
                    category_id=self._uuid_str(row.category_id),
                    tags=list(row.tags or []),
                )
                for row in frontier_rows
            ]
            selection = select_transaction_query_page(candidates, request)
            selected_ids = [
                self._coerce_uuid(record_key)
                for record_key in selection.selected_record_keys
            ]
            selected_ids = [value for value in selected_ids if value is not None]
            if selected_ids:
                models = (
                    await session.execute(
                        select(TransactionModel).where(
                            TransactionModel.ledger_id == ledger_id,
                            TransactionModel.id.in_(selected_ids),
                        )
                    )
                ).scalars().all()
                model_by_id = {str(row.id): row for row in models}
                ordered_models = [
                    model_by_id[record_key]
                    for record_key in selection.selected_record_keys
                    if record_key in model_by_id
                ]
                if len(ordered_models) != len(selection.selected_record_keys):
                    raise ValueError(
                        "transaction query source snapshot changed; "
                        "restart pagination"
                    )
                mapped_rows = await self._map_many(session, ordered_models)
                validate_selected_transaction_snapshot(
                    candidates=candidates,
                    selected_rows=mapped_rows,
                    selected_record_keys=selection.selected_record_keys,
                )
            else:
                mapped_rows = []
            return LedgerTransactionQueryPage(
                ledger_id=str(ledger_id),
                rows=tuple(mapped_rows),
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
            stmt = select(TransactionModel).where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.id.in_(ids),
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

    async def _resolve_category_filter_ids(
        self,
        *,
        session,
        ledger_id,
        category_id: str | None,
        include_descendants: bool,
    ) -> set[Any] | None:
        """Resolve a category filter to the set of matching category ids.

        Returns ``None`` when no category filter is requested. When
        ``include_descendants`` is true, the whole subtree (adjacency-list walk)
        rooted at ``category_id`` is included so a parent row drills down into all
        of its leaves.
        """
        if not category_id:
            return None
        root_uuid = self._coerce_uuid(category_id)
        if root_uuid is None:
            return None
        ids: set[Any] = {root_uuid}
        if not include_descendants:
            return ids
        rows = (
            await session.execute(
                select(CategoryModel.id, CategoryModel.parent_id).where(
                    CategoryModel.ledger_id == ledger_id
                )
            )
        ).all()
        children_by_parent: dict[Any, list[Any]] = {}
        for child_id, parent_id in rows:
            if parent_id is not None:
                children_by_parent.setdefault(parent_id, []).append(child_id)
        stack = [root_uuid]
        while stack:
            current = stack.pop()
            for child in children_by_parent.get(current, []):
                if child not in ids:
                    ids.add(child)
                    stack.append(child)
        return ids

    async def _resolve_category_filters_ids(
        self,
        *,
        session,
        ledger_id,
        category_id: str | list[str] | None,
        include_descendants: bool,
    ) -> set[Any] | None:
        """Resolve every selected category root and union the matching subtrees."""
        roots = self._normalize_filter_values(category_id)
        if not roots:
            return None
        resolved: set[Any] = set()
        for root in roots:
            root_ids = await self._resolve_category_filter_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=root,
                include_descendants=include_descendants,
            )
            if root_ids:
                resolved.update(root_ids)
        return resolved

    async def get_by_date_range(
        self,
        start_date: date,
        end_date: date,
        tag: str | list[str] | None = None,
        category_id: str | list[str] | None = None,
        include_descendants: bool = True,
        tag_operator: Literal["any", "not"] = "any",
        category_operator: Literal["any", "not"] = "any",
    ) -> list[Transaction]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            category_ids = await self._resolve_category_filters_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=category_id,
                include_descendants=include_descendants,
            )
            conditions = self._build_conditions(
                ledger_id=ledger_id,
                start_date=start_date,
                end_date=end_date,
                tag=tag,
                category_ids=category_ids,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )
            stmt = (
                select(TransactionModel)
                .where(and_(*conditions))
                .order_by(
                    TransactionModel.date.desc(), TransactionModel.created_at.desc()
                )
            )
            rows = (await session.execute(stmt)).scalars().all()
            return await self._map_many(session, rows)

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
    ) -> tuple[list[Transaction], int]:
        if user_id and user_id != self._owner_user_id:
            scoped = type(self)(ledger_id=self._ledger_id, owner_user_id=user_id)
            return await scoped.get_page(
                page=page,
                limit=limit,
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
            category_ids = await self._resolve_category_filters_ids(
                session=session,
                ledger_id=ledger_id,
                category_id=category_id,
                include_descendants=include_descendants,
            )
            conditions = self._build_conditions(
                ledger_id=ledger_id,
                tag=tag,
                category_ids=category_ids,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )
            count_stmt = select(func.count(TransactionModel.id))
            list_stmt = (
                select(TransactionModel)
                .order_by(
                    TransactionModel.date.desc(), TransactionModel.created_at.desc()
                )
                .offset(offset)
                .limit(safe_limit)
            )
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
        analytics = LedgerAnalyticsRepository(ledger_id=self._ledger_id)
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
        analytics = LedgerAnalyticsRepository(ledger_id=self._ledger_id)
        result = await analytics.get_transaction_category_breakdown(
            start_date=start_date,
            end_date=end_date,
            tag=tag,
        )
        return list(result["items"])

    async def create_transaction(
        self,
        transaction_type: str,
        amount: Decimal,
        description: str,
        tx_date: date,
        source_id: str | int | None,
        destination_id: str | int | None,
        category_id: str | None = None,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> Transaction | None:
        normalized_type = self._normalize_type(transaction_type)
        service = TransactionWriteService(self._ledger_id)
        result = await service.create_transaction(
            {
                "type": normalized_type,
                "amount": self._to_decimal(amount),
                "description": description or notes or "",
                "date": self._to_date(tx_date).isoformat(),
                "transaction_date": self._to_date(tx_date).isoformat(),
                "source_account_id": self._uuid_str(self._coerce_uuid(source_id)),
                "destination_account_id": self._uuid_str(
                    self._coerce_uuid(destination_id)
                ),
                "category_id": category_id,
                "tags": tags or [],
            }
        )
        tx_payload = result.get("transaction")
        if not result.get("success") or tx_payload is None:
            return None
        return self._payload_to_domain_transaction(tx_payload)

    async def update_transaction(
        self,
        transaction_id: str,
        transaction_type: str | None = None,
        amount: Decimal | None = None,
        description: str | None = None,
        tx_date: date | None = None,
        source_id: str | int | None = None,
        destination_id: str | int | None = None,
        category_id: str | None = None,
        tags: list[str] | None = None,
    ) -> Transaction | None:
        service = TransactionWriteService(self._ledger_id)
        payload: dict[str, Any] = {}
        if transaction_type is not None:
            payload["type"] = self._normalize_type(transaction_type)
        if amount is not None:
            payload["amount"] = self._to_decimal(amount)
        if description is not None:
            payload["description"] = description
        if tx_date is not None:
            payload["date"] = self._to_date(tx_date).isoformat()
            payload["transaction_date"] = self._to_date(tx_date).isoformat()
        if source_id is not None:
            payload["source_account_id"] = self._uuid_str(self._coerce_uuid(source_id))
        if destination_id is not None:
            payload["destination_account_id"] = self._uuid_str(
                self._coerce_uuid(destination_id)
            )
        if category_id is not None:
            payload["category_id"] = category_id
        if tags is not None:
            payload["tags"] = tags

        result = await service.update_transaction(transaction_id, payload)
        tx_payload = result.get("transaction")
        if not result.get("success") or tx_payload is None:
            return None
        return self._payload_to_domain_transaction(tx_payload)

    async def delete_transaction(self, transaction_id: str) -> bool:
        return await TransactionWriteService(self._ledger_id).delete_transaction(
            transaction_id
        )

    async def get_accounts_for_type(
        self, transaction_type: str
    ) -> dict[str, list[dict[str, Any]]]:
        repo = LedgerAccountRepository(ledger_id=self._ledger_id)
        return await repo.get_accounts_for_type(transaction_type)

    async def get_all_ledgers(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(LedgerModel).order_by(LedgerModel.name.asc())
                    )
                )
                .scalars()
                .all()
            )
            return [
                {
                    "id": self._uuid_str(ledger.id),
                    "name": ledger.name,
                    "reporting_currency": ledger.reporting_currency,
                }
                for ledger in rows
            ]

    async def get_reporting_currency(self) -> str:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            currency = await session.scalar(
                select(LedgerModel.reporting_currency).where(
                    LedgerModel.id == ledger_id
                )
            )
            if not currency:
                raise RuntimeError("canonical ledger reporting currency is missing")
            return currency.upper()

    async def get_all_accounts(self) -> list[dict[str, Any]]:
        repo = LedgerAccountRepository(ledger_id=self._ledger_id)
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
            rows = [row for row in rows if not is_internal_category_name(row.name)]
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

    def _normalize_type(self, transaction_type: str) -> str:
        t = (transaction_type or "expense").lower()
        mapping = {
            "withdrawal": "expense",
            "deposit": "income",
            "transfer": "transfer",
            "expense": "expense",
            "income": "income",
        }
        return mapping.get(t, "expense")

    def _resolve_accounts_for_create(
        self,
        *,
        normalized_type: str,
        source_id: str | int | Any,
        destination_id: str | int | Any,
    ):
        source_uuid = self._coerce_uuid(source_id)
        destination_uuid = self._coerce_uuid(destination_id)
        if normalized_type == "transfer" and destination_uuid is not None:
            return source_uuid, destination_uuid
        # expense/income: only source required, no counter account
        if normalized_type == "income":
            return destination_uuid or source_uuid, None
        return source_uuid or destination_uuid, None

    async def _resolve_category_id(
        self,
        *,
        session,
        ledger_id,
        normalized_type: str,
        category_id: str | None,
    ):
        if not category_id:
            return None
        category_uuid = self._coerce_uuid(category_id)
        if category_uuid is None:
            raise ValueError("category_id must be a valid UUID")

        row = await session.get(CategoryModel, category_uuid)
        if row is None or row.ledger_id != ledger_id:
            raise ValueError("Category not found in ledger")

        desired_type = "income" if normalized_type == "income" else "expense"
        if row.type != desired_type:
            raise ValueError("Category type does not match transaction type")

        return row.id

    async def _map_many(
        self, session, rows: list[TransactionModel]
    ) -> list[Transaction]:
        out: list[Transaction] = []
        for row in rows:
            mapped = await self._map_one(session, row)
            out.append(mapped)
        return out

    def _subscription_source_id(
        self,
        *,
        journal_row: JournalEntryModel | None,
        transaction_row: TransactionModel,
    ):
        if (
            journal_row is not None
            and journal_row.source_type == "subscription"
            and journal_row.source_id
        ):
            return self._coerce_uuid(journal_row.source_id)

        external_ref = (
            journal_row.external_ref
            if journal_row is not None and journal_row.external_ref
            else transaction_row.external_ref
        )
        if not external_ref:
            return None

        parts = str(external_ref).split(":", 2)
        if len(parts) < 2 or parts[0] != "subscription":
            return None
        return self._coerce_uuid(parts[1])

    async def _map_one(self, session, row: TransactionModel) -> Transaction:
        source_account_name = None
        destination_account_name = None
        category_name = None
        category_path = None
        category_icon_key = None
        destination = None

        source = await session.get(AccountModel, row.account_id)
        if source is not None:
            source_account_name = source.name
        if row.counter_account_id is not None:
            destination = await session.get(AccountModel, row.counter_account_id)
            if destination is not None:
                destination_account_name = destination.name
        if row.category_id is not None:
            category = await session.get(CategoryModel, row.category_id)
            if category is not None:
                category_name = category.name
                category_path = await self._category_path(session, category)

        tx_type = {
            "income": TransactionType.INCOME,
            "expense": TransactionType.EXPENSE,
            "transfer": TransactionType.TRANSFER,
            "investment": TransactionType.INVESTMENT,
        }.get(row.type, TransactionType.EXPENSE)
        journal_row = (
            await session.get(JournalEntryModel, row.journal_entry_id)
            if row.journal_entry_id is not None
            else None
        )
        subscription_row = None
        subscription_id = self._subscription_source_id(
            journal_row=journal_row,
            transaction_row=row,
        )
        if subscription_id is not None:
            candidate = await session.get(SubscriptionModel, subscription_id)
            if candidate is not None and candidate.ledger_id == row.ledger_id:
                subscription_row = candidate
        fx_row = (
            await session.scalar(
                select(FxExecutionContextModel).where(
                    FxExecutionContextModel.journal_entry_id == row.journal_entry_id
                )
            )
            if row.journal_entry_id is not None
            else None
        )

        return Transaction(
            id=self._uuid_str(row.id) or "",
            amount=self._to_decimal(row.amount),
            currency=row.currency,
            transaction_type=tx_type,
            date=row.date,
            description=row.description,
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
            source_type=source.type if source is not None else None,
            destination_type=destination.type
            if row.counter_account_id and destination_account_name
            else None,
            tags=row.tags or [],
            external_id=row.external_ref,
            journal_entry_id=self._uuid_str(row.journal_entry_id),
            entry_kind=journal_row.entry_kind if journal_row is not None else row.type,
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

    def _payload_to_domain_transaction(self, payload: dict[str, Any]) -> Transaction:
        tx_type = {
            "income": TransactionType.INCOME,
            "expense": TransactionType.EXPENSE,
            "transfer": TransactionType.TRANSFER,
            "investment": TransactionType.INVESTMENT,
        }.get(str(payload.get("type") or "expense"), TransactionType.EXPENSE)
        return Transaction(
            id=str(payload.get("id") or ""),
            amount=self._to_decimal(payload.get("amount")),
            currency=str(payload["currency"]),
            transaction_type=tx_type,
            date=self._to_date(payload.get("date")),
            description=str(payload.get("description") or ""),
            ledger_id=self._ledger_id,
            category=payload.get("category"),
            category_id=payload.get("category_id"),
            category_name=payload.get("category_name"),
            category_path=payload.get("category_path"),
            category_icon_key=payload.get("category_icon_key"),
            source_account=payload.get("source_account"),
            destination_account=payload.get("destination_account"),
            source_account_id=payload.get("source_account_id"),
            destination_account_id=payload.get("destination_account_id"),
            tags=list(payload.get("tags") or []),
            journal_entry_id=payload.get("journal_entry_id"),
            entry_kind=payload.get("entry_kind"),
            subscription_id=payload.get("subscription_id"),
            subscription_name=payload.get("subscription_name"),
            subscription_source_url=payload.get("subscription_source_url"),
            subscription_icon_key=payload.get("subscription_icon_key"),
            subscription_icon_url=payload.get("subscription_icon_url"),
            original_amount=self._to_decimal(payload.get("original_amount"))
            if payload.get("original_amount") is not None
            else None,
            original_currency=payload.get("original_currency"),
            settled_amount=self._to_decimal(payload.get("settled_amount"))
            if payload.get("settled_amount") is not None
            else None,
            settled_currency=payload.get("settled_currency"),
            executed_fx_rate=self._to_decimal(payload.get("executed_fx_rate"))
            if payload.get("executed_fx_rate") is not None
            else None,
            fx_fee_amount=self._to_decimal(payload.get("fx_fee_amount"))
            if payload.get("fx_fee_amount") is not None
            else None,
            fx_fee_currency=payload.get("fx_fee_currency"),
            fx_rate_source=payload.get("fx_rate_source"),
            reference_fx_rate=self._to_decimal(payload.get("reference_fx_rate"))
            if payload.get("reference_fx_rate") is not None
            else None,
            reference_fx_rate_source=payload.get("reference_fx_rate_source"),
            fx_gain_loss_amount=self._to_decimal(payload.get("fx_gain_loss_amount"))
            if payload.get("fx_gain_loss_amount") is not None
            else None,
            fx_gain_loss_currency=payload.get("fx_gain_loss_currency"),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            external_id=None,
        )

    async def _category_path(self, session, category: CategoryModel) -> str:
        names = [category.name]
        cursor = category.parent_id
        visited = {category.id}

        while cursor is not None and cursor not in visited:
            parent = await session.get(CategoryModel, cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))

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
