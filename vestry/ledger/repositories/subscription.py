"""
Subscription repository for recurring app subscriptions.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.application.services.recurring_journal import (
    build_subscription_charge_payload,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, SubscriptionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService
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
                        stmt.order_by(SubscriptionModel.next_billing_date.asc())
                    )
                )
                .scalars()
                .all()
            )
            return [self._to_dict(row) for row in rows]

    async def get_by_id(self, subscription_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(
                SubscriptionModel, self._coerce_uuid(subscription_id)
            )
            if row is None or row.ledger_id != ledger_id:
                return None
            return self._to_dict(row)

    async def create(
        self,
        *,
        name: str,
        amount: Decimal,
        currency: str,
        frequency: str,
        next_billing_date: date,
        category_id: str | None,
        account_id: str,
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
                next_billing_date=next_billing_date,
                category_id=category_uuid,
                account_id=self._coerce_uuid(account_id),
                tags=normalize_transaction_tags_for_write(tags or []),
                auto_post=auto_post,
                active=active,
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row)

    async def update(
        self,
        subscription_id: str,
        **changes: Any,
    ) -> dict[str, Any] | None:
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
                elif key in {"next_billing_date"} and value is not None:
                    row.next_billing_date = value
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
            return self._to_dict(row)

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
                            SubscriptionModel.next_billing_date <= run_date,
                        )
                        .order_by(SubscriptionModel.next_billing_date.asc())
                    )
                )
                .scalars()
                .all()
            )

            for row in due_rows:
                posted_date = row.next_billing_date
                account = await session.get(AccountModel, row.account_id)
                if account is None:
                    continue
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
                            subscription_id=self._uuid_str(row.id) or "",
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

                        next_date = posted_date
                        while next_date <= run_date:
                            next_date = self._advance_billing_date(
                                next_date, row.frequency
                            )
                        row.next_billing_date = next_date

                        posted.append(
                            {
                                "subscription_id": self._uuid_str(row.id),
                                "transaction_id": result["transaction"]["id"],
                                "name": row.name,
                                "amount": float(row.amount),
                                "currency": row.currency,
                                "posted_date": posted_date.isoformat(),
                                "next_billing_date": next_date.isoformat(),
                            }
                        )
                except Exception as exc:
                    logger.warning(
                        "subscription_auto_post_item_failed",
                        subscription_id=self._uuid_str(row.id),
                        name=row.name,
                        error=str(exc),
                    )

        return {
            "as_of": run_date.isoformat(),
            "posted_count": len(posted),
            "posted": posted,
        }

    def _to_dict(self, row: SubscriptionModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "amount": float(row.amount),
            "currency": row.currency,
            "frequency": row.frequency,
            "next_billing_date": row.next_billing_date.isoformat(),
            "category_id": self._uuid_str(row.category_id),
            "account_id": self._uuid_str(row.account_id),
            "tags": normalize_tags_for_api(row.tags),
            "auto_post": row.auto_post,
            "active": row.active,
        }

    def _advance_billing_date(self, current: date, frequency: str) -> date:
        normalized = (frequency or "monthly").lower().strip()
        if normalized == "weekly":
            return date.fromordinal(current.toordinal() + 7)
        if normalized == "quarterly":
            return self._add_months(current, 3)
        if normalized == "yearly":
            return self._add_months(current, 12)
        # monthly by default
        return self._add_months(current, 1)

    def _add_months(self, current: date, months: int) -> date:
        month_index = current.month - 1 + months
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        day = min(current.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
