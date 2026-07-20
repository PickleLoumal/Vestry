"""
Subscription repository for recurring app subscriptions.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select

from vestry.application.services.recurring_journal import (
    build_subscription_charge_payload,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    FxExecutionContextModel,
    JournalEntryModel,
    SubscriptionModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.subscription_recurrence import (
    compute_next_due_date,
    due_unposted_occurrences,
    effective_schedule_start_date,
)
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)
from vestry.logging import get_logger
from vestry.ledger.business_date import ledger_business_date

logger = get_logger(__name__)

SUBSCRIPTION_CHARGE_ENTRY_KIND = "subscription_charge"


class LedgerSubscriptionRepository(LedgerRepositoryBase):
    """CRUD operations for recurring subscriptions."""

    def _get_write_service(self) -> TransactionWriteService:
        return TransactionWriteService(
            self._ledger_id,
            owner_user_id=self._owner_user_id,
        )

    def _get_fx_service(self) -> LedgerFxService:
        return LedgerFxService(self._ledger_id)

    async def list(self, active_only: bool = True) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(SubscriptionModel).where(
                SubscriptionModel.ledger_id == ledger_id
            )
            if active_only:
                stmt = stmt.where(SubscriptionModel.active.is_(True))
            rows = (
                (
                    await session.execute(
                        stmt.order_by(SubscriptionModel.billing_anchor_date.asc())
                    )
                )
                .scalars()
                .all()
            )
            results = []
            for row in rows:
                paid_dates = await self._load_subscription_paid_occurrence_dates(
                    session=session,
                    ledger_id=ledger_id,
                    row=row,
                )
                results.append(self._to_dict(row, paid_occurrence_dates=paid_dates))
            return sorted(results, key=lambda item: item["next_due_date"])

    async def get_by_id(self, subscription_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            paid_dates = await self._load_subscription_paid_occurrence_dates(
                session=session,
                ledger_id=ledger_id,
                row=row,
            )
            return self._to_dict(
                row,
                paid_occurrence_dates=paid_dates,
            )

    async def create(
        self,
        *,
        name: str,
        amount: Decimal,
        currency: str,
        frequency: str,
        category_id: str | None,
        account_id: str,
        billing_anchor_date: date,
        tags: list[str] | None = None,
        auto_post: bool = False,
        active: bool = True,
        source_url: str | None = None,
        icon_source: str | None = None,
        icon_key: str | None = None,
        icon_url: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            category_uuid = self._coerce_uuid(category_id)
            if category_uuid is not None:
                write = self._get_write_service()
                await write.resolve_expense_category_id(
                    session=session,
                    ledger_id=ledger_id,
                    category_id=self._uuid_str(category_uuid),
                )
            account_uuid = await self._resolve_account_id_for_ledger(
                session=session,
                ledger_id=ledger_id,
                account_id=account_id,
            )
            row = SubscriptionModel(
                ledger_id=ledger_id,
                name=name,
                source_url=source_url,
                icon_source=icon_source,
                icon_key=icon_key,
                icon_url=icon_url,
                amount=amount,
                currency=currency.upper(),
                frequency=frequency,
                billing_anchor_date=billing_anchor_date,
                category_id=category_uuid,
                account_id=account_uuid,
                tags=normalize_transaction_tags_for_write(tags or []),
                auto_post=auto_post,
                active=active,
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row, paid_occurrence_dates=set())

    async def update(
        self,
        subscription_id: str,
        **changes: Any,
    ) -> dict[str, Any] | None:
        if "next_billing_date" in changes:
            raise TypeError(
                "next_billing_date is no longer accepted; use billing_anchor_date"
            )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return None

            for key, value in changes.items():
                if key in {"name", "frequency"} and value is not None:
                    setattr(row, key, value)
                elif key == "source_url":
                    row.source_url = str(value).strip() if value else None
                elif key == "icon_source":
                    row.icon_source = str(value).strip() if value else None
                elif key == "icon_key":
                    row.icon_key = str(value).strip() if value else None
                elif key == "icon_url":
                    row.icon_url = str(value).strip() if value else None
                elif key in {"amount"} and value is not None:
                    row.amount = Decimal(str(value))
                elif key in {"currency"} and value is not None:
                    row.currency = str(value).upper()
                elif key == "billing_anchor_date" and value is not None:
                    row.billing_anchor_date = value
                elif key in {"category_id"}:
                    new_cat = self._coerce_uuid(value)
                    if new_cat is not None:
                        write = self._get_write_service()
                        await write.resolve_expense_category_id(
                            session=session,
                            ledger_id=ledger_id,
                            category_id=self._uuid_str(new_cat),
                        )
                    row.category_id = new_cat
                elif key in {"account_id"} and value is not None:
                    row.account_id = await self._resolve_account_id_for_ledger(
                        session=session,
                        ledger_id=ledger_id,
                        account_id=value,
                    )
                elif key == "tags":
                    raw_tags = value if isinstance(value, list) else []
                    row.tags = normalize_transaction_tags_for_write(raw_tags)
                elif key in {"auto_post", "active"} and value is not None:
                    setattr(row, key, bool(value))

            await session.flush()
            paid_dates = await self._load_subscription_paid_occurrence_dates(
                session=session,
                ledger_id=ledger_id,
                row=row,
            )
            return self._to_dict(
                row,
                paid_occurrence_dates=paid_dates,
            )

    async def delete(self, subscription_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def run_auto_post(self, as_of: date | None = None) -> dict[str, Any]:
        run_date = as_of or ledger_business_date()
        posted: list[dict[str, Any]] = []

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            write_service = self._get_write_service()
            fx_service = self._get_fx_service()
            due_rows = (
                (
                    await session.execute(
                        select(SubscriptionModel)
                        .where(
                            SubscriptionModel.ledger_id == ledger_id,
                            SubscriptionModel.active.is_(True),
                            SubscriptionModel.auto_post.is_(True),
                        )
                        .order_by(SubscriptionModel.billing_anchor_date.asc())
                    )
                )
                .scalars()
                .all()
            )

            for row in due_rows:
                account = await session.get(AccountModel, row.account_id)
                if account is None or account.ledger_id != ledger_id:
                    continue
                subscription_id = self._uuid_str(row.id) or ""
                paid_occurrence_dates = (
                    await self._load_subscription_paid_occurrence_dates(
                        session=session,
                        ledger_id=ledger_id,
                        row=row,
                    )
                )
                existing_external_refs = self._external_refs_from_paid_dates(
                    subscription_id, paid_occurrence_dates
                )
                due_dates = due_unposted_occurrences(
                    subscription_id=subscription_id,
                    billing_anchor_date=row.billing_anchor_date,
                    frequency=row.frequency,
                    created_at=row.created_at,
                    existing_external_refs=existing_external_refs,
                    as_of=run_date,
                )

                for posted_date in due_dates:
                    try:
                        async with session.begin_nested():
                            settled_amount = None
                            executed_fx_rate = None
                            if row.currency.upper() != account.currency.upper():
                                executed_fx_rate = await fx_service.get_rate(
                                    row.currency,
                                    account.currency,
                                    as_of=posted_date,
                                    session=session,
                                    ledger_id=ledger_id,
                                )
                                settled_amount = await fx_service.convert_amount(
                                    row.amount,
                                    row.currency,
                                    account.currency,
                                    as_of=posted_date,
                                    session=session,
                                    ledger_id=ledger_id,
                                )

                            payload = build_subscription_charge_payload(
                                subscription_id=subscription_id,
                                name=row.name,
                                amount=row.amount,
                                billing_currency=row.currency,
                                settlement_account_id=self._uuid_str(account.id) or "",
                                settlement_currency=account.currency,
                                category_id=self._uuid_str(row.category_id),
                                posted_date=posted_date,
                                settled_amount=settled_amount,
                                executed_fx_rate=executed_fx_rate,
                                fx_rate_source="fx_rates",
                                tags=normalize_tags_for_api(row.tags),
                            )
                            result = await write_service.create_transaction(
                                payload,
                                session=session,
                                ledger_id=ledger_id,
                            )
                            paid_occurrence_dates.add(posted_date)
                            existing_external_refs = (
                                self._external_refs_from_paid_dates(
                                    subscription_id, paid_occurrence_dates
                                )
                            )
                            next_due_date = compute_next_due_date(
                                subscription_id=subscription_id,
                                billing_anchor_date=row.billing_anchor_date,
                                frequency=row.frequency,
                                created_at=row.created_at,
                                existing_external_refs=existing_external_refs,
                                as_of=run_date,
                            )

                            posted.append(
                                {
                                    "subscription_id": subscription_id,
                                    "transaction_id": result["transaction"]["id"],
                                    "name": row.name,
                                    "amount": float(row.amount),
                                    "currency": row.currency,
                                    "posted_date": posted_date.isoformat(),
                                    "next_due_date": next_due_date.isoformat(),
                                }
                            )
                    except Exception as exc:
                        logger.warning(
                            "subscription_auto_post_item_failed",
                            subscription_id=subscription_id,
                            name=row.name,
                            posted_date=posted_date.isoformat(),
                            error=str(exc),
                        )

        return {
            "as_of": run_date.isoformat(),
            "posted_count": len(posted),
            "posted": posted,
        }

    def _to_dict(
        self,
        row: SubscriptionModel,
        *,
        paid_occurrence_dates: set[date],
        as_of: date | None = None,
    ) -> dict[str, Any]:
        subscription_id = self._uuid_str(row.id) or ""
        run_date = as_of or ledger_business_date()
        existing_external_refs = self._external_refs_from_paid_dates(
            subscription_id, paid_occurrence_dates
        )
        next_due_date = compute_next_due_date(
            subscription_id=subscription_id,
            billing_anchor_date=row.billing_anchor_date,
            frequency=row.frequency,
            created_at=row.created_at,
            existing_external_refs=existing_external_refs,
            as_of=run_date,
        )
        return {
            "id": subscription_id,
            "name": row.name,
            "source_url": getattr(row, "source_url", None),
            "icon_source": getattr(row, "icon_source", None),
            "icon_key": getattr(row, "icon_key", None),
            "icon_url": getattr(row, "icon_url", None),
            "amount": float(row.amount),
            "currency": row.currency,
            "frequency": row.frequency,
            "billing_anchor_date": row.billing_anchor_date.isoformat(),
            "next_due_date": next_due_date.isoformat(),
            "created_at": row.created_at.isoformat(),
            "paid_occurrence_dates": [
                occurrence.isoformat() for occurrence in sorted(paid_occurrence_dates)
            ],
            "category_id": self._uuid_str(row.category_id),
            "account_id": self._uuid_str(row.account_id),
            "tags": normalize_tags_for_api(row.tags),
            "auto_post": row.auto_post,
            "active": row.active,
        }

    async def _load_subscription_external_refs(
        self,
        *,
        session: Any,
        ledger_id: Any,
        subscription_id: str,
    ) -> set[str]:
        prefix = f"subscription:{subscription_id}:%"
        refs: set[str] = set()
        for model in (TransactionModel, JournalEntryModel):
            result = await session.execute(
                select(model.external_ref).where(
                    model.ledger_id == ledger_id,
                    model.external_ref.like(prefix),
                )
            )
            refs.update(str(ref) for ref in result.scalars().all() if ref)
        return refs

    async def _load_subscription_paid_occurrence_dates(
        self,
        *,
        session: Any,
        ledger_id: Any,
        row: SubscriptionModel,
    ) -> set[date]:
        subscription_id = self._uuid_str(row.id) or ""
        refs = await self._load_subscription_external_refs(
            session=session,
            ledger_id=ledger_id,
            subscription_id=subscription_id,
        )
        paid_dates = self._paid_dates_from_external_refs(subscription_id, refs)
        history_start_date = effective_schedule_start_date(
            billing_anchor_date=row.billing_anchor_date,
            frequency=row.frequency,
            created_at=row.created_at,
        )

        result = await session.execute(
            select(
                TransactionModel.date,
                TransactionModel.description,
                TransactionModel.amount,
                TransactionModel.currency,
                TransactionModel.external_ref,
                JournalEntryModel.entry_kind,
                FxExecutionContextModel.original_amount,
                FxExecutionContextModel.original_currency,
            )
            .outerjoin(
                JournalEntryModel,
                TransactionModel.journal_entry_id == JournalEntryModel.id,
            )
            .outerjoin(
                FxExecutionContextModel,
                JournalEntryModel.id == FxExecutionContextModel.journal_entry_id,
            )
            .where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.account_id == row.account_id,
                TransactionModel.date >= history_start_date,
                or_(
                    TransactionModel.currency == row.currency,
                    FxExecutionContextModel.original_currency == row.currency,
                ),
            )
        )
        for (
            tx_date,
            description,
            amount,
            currency,
            external_ref,
            entry_kind,
            original_amount,
            original_currency,
        ) in result.all():
            parsed = self._paid_date_from_external_ref(subscription_id, external_ref)
            if parsed is not None:
                paid_dates.add(parsed)
                continue

            if not self._transaction_matches_subscription(
                row=row,
                description=str(description or ""),
                amount=Decimal(str(amount)),
                currency=str(currency or ""),
                entry_kind=str(entry_kind or ""),
                original_amount=(
                    Decimal(str(original_amount))
                    if original_amount is not None
                    else None
                ),
                original_currency=str(original_currency or ""),
            ):
                continue
            paid_dates.add(tx_date)

        return paid_dates

    async def _resolve_account_id_for_ledger(
        self,
        *,
        session,
        ledger_id,
        account_id: str,
    ):
        account_uuid = self._coerce_uuid(account_id)
        if account_uuid is None:
            raise ValueError("account_id is required")
        account = await session.get(AccountModel, account_uuid)
        if account is None or account.ledger_id != ledger_id:
            raise ValueError("Account not found in ledger")
        return account_uuid

    def _transaction_matches_subscription(
        self,
        *,
        row: SubscriptionModel,
        description: str,
        amount: Decimal,
        currency: str,
        entry_kind: str,
        original_amount: Decimal | None,
        original_currency: str,
    ) -> bool:
        normalized_description = description.strip().lower()
        expected_name = str(row.name).strip().lower()
        legacy_expected = f"subscription: {row.name}".strip().lower()
        description_matches = (
            normalized_description == expected_name
            or normalized_description.startswith(legacy_expected)
        )
        if not description_matches:
            return False

        if entry_kind == SUBSCRIPTION_CHARGE_ENTRY_KIND:
            return True

        expected_currency = str(row.currency).upper()
        projected_matches = (
            currency.upper() == expected_currency and abs(amount) == row.amount
        )
        original_matches = (
            original_amount is not None
            and original_currency.upper() == expected_currency
            and abs(original_amount) == row.amount
        )
        return projected_matches or original_matches

    def _paid_dates_from_external_refs(
        self, subscription_id: str, refs: set[str]
    ) -> set[date]:
        paid_dates: set[date] = set()
        for ref in refs:
            parsed = self._paid_date_from_external_ref(subscription_id, ref)
            if parsed is not None:
                paid_dates.add(parsed)
        return paid_dates

    def _paid_date_from_external_ref(
        self, subscription_id: str, ref: object | None
    ) -> date | None:
        prefix = f"subscription:{subscription_id}:"
        value = str(ref or "")
        if not value.startswith(prefix):
            return None
        try:
            return date.fromisoformat(value.removeprefix(prefix))
        except ValueError:
            return None

    def _external_refs_from_paid_dates(
        self, subscription_id: str, paid_dates: set[date]
    ) -> set[str]:
        return {
            f"subscription:{subscription_id}:{occurrence.isoformat()}"
            for occurrence in paid_dates
        }
