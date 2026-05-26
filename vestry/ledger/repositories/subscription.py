"""
Subscription repository for recurring app subscriptions.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.application.services.recurring_journal import (
    build_subscription_charge_payload,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    SubscriptionModel,
    TransactionModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.subscription_recurrence import (
    compute_next_due_date,
    due_unposted_occurrences,
)
from vestry.ledger.tag_query import (
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
)
from vestry.logging import get_logger

logger = get_logger(__name__)


class LedgerSubscriptionRepository(LedgerRepositoryBase):
    """CRUD operations for recurring subscriptions."""

    def _get_write_service(self) -> TransactionWriteService:
        return TransactionWriteService(self._ledger_id)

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
            results = [
                self._to_dict(
                    row,
                    existing_external_refs=await self._load_subscription_external_refs(
                        session=session,
                        ledger_id=ledger_id,
                        subscription_id=self._uuid_str(row.id) or "",
                    ),
                )
                for row in rows
            ]
            return sorted(results, key=lambda item: item["next_due_date"])

    async def get_by_id(self, subscription_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            return self._to_dict(
                row,
                existing_external_refs=await self._load_subscription_external_refs(
                    session=session,
                    ledger_id=ledger_id,
                    subscription_id=self._uuid_str(row.id) or "",
                ),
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
            row = SubscriptionModel(
                ledger_id=ledger_id,
                name=name,
                amount=amount,
                currency=currency.upper(),
                frequency=frequency,
                billing_anchor_date=billing_anchor_date,
                category_id=category_uuid,
                account_id=self._coerce_uuid(account_id),
                tags=normalize_transaction_tags_for_write(tags or []),
                auto_post=auto_post,
                active=active,
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row, existing_external_refs=set())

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
                    row.account_id = self._coerce_uuid(value)
                elif key == "tags":
                    raw_tags = value if isinstance(value, list) else []
                    row.tags = normalize_transaction_tags_for_write(raw_tags)
                elif key in {"auto_post", "active"} and value is not None:
                    setattr(row, key, bool(value))

            await session.flush()
            return self._to_dict(
                row,
                existing_external_refs=await self._load_subscription_external_refs(
                    session=session,
                    ledger_id=ledger_id,
                    subscription_id=self._uuid_str(row.id) or "",
                ),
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
        run_date = as_of or date.today()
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
                if account is None:
                    continue
                subscription_id = self._uuid_str(row.id) or ""
                existing_external_refs = await self._load_subscription_external_refs(
                    session=session,
                    ledger_id=ledger_id,
                    subscription_id=subscription_id,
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
                            existing_external_refs.add(str(payload["external_ref"]))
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
        existing_external_refs: set[str],
        as_of: date | None = None,
    ) -> dict[str, Any]:
        subscription_id = self._uuid_str(row.id) or ""
        run_date = as_of or date.today()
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
            "amount": float(row.amount),
            "currency": row.currency,
            "frequency": row.frequency,
            "billing_anchor_date": row.billing_anchor_date.isoformat(),
            "next_due_date": next_due_date.isoformat(),
            "created_at": row.created_at.isoformat(),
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
