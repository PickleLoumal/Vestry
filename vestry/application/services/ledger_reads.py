"""Read-only ledger snapshots for chat tools and API endpoints."""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, Literal
from urllib.parse import urlparse

from vestry.application.services.bookkeeping_defaults import rank_matching_transactions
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
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.credit_card_statements import compute_due_date
from vestry.ledger.subscription_recurrence import effective_schedule_start_date
from vestry.ledger.tag_query import normalize_tags_for_api

SpendingPeriod = Literal["this_week", "recent"]


class LedgerReadService:
    """Deterministic read facade for finance questions in chat and REST."""

    def __init__(
        self,
        *,
        transaction_repo: LedgerTransactionRepository | None = None,
        account_repo: LedgerAccountRepository | None = None,
        subscription_repo: LedgerSubscriptionRepository | None = None,
        installment_repo: LedgerInstallmentRepository | None = None,
        statement_repo: CreditCardStatementRepository | None = None,
        today_provider: Callable[[], date] | None = None,
    ) -> None:
        self._transaction_repo = transaction_repo or LedgerTransactionRepository()
        self._account_repo = account_repo or LedgerAccountRepository()
        self._subscription_repo = subscription_repo or LedgerSubscriptionRepository()
        self._installment_repo = installment_repo or LedgerInstallmentRepository()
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

        if effective_start is not None or effective_end is not None:
            start = effective_start or date.min
            end = effective_end or today
            rows = await self._transaction_repo.get_by_date_range(
                start_date=start,
                end_date=end,
                category_id=category_id,
                include_descendants=True,
            )
        else:
            rows = await self._transaction_repo.get_all(
                limit=max(safe_limit, 50),
                max_pages=20,
            )

        candidate_spending = [
            tx
            for tx in rows
            if tx.transaction_type == TransactionType.EXPENSE
            and self._matches_account(tx, account_id)
            and (category_id is None or str(tx.category_id or "") == str(category_id))
            and self._matches_category_names(tx, category_names)
        ]
        match_meta = None
        if match_query and str(match_query).strip():
            matched = rank_matching_transactions(
                candidate_spending,
                query=str(match_query),
            )
            candidate_spending = [item.tx for item in matched]
            match_meta = {
                "query": str(match_query).strip(),
                "strategy": "bookkeeping_defaults_text_similarity",
                "matched_count": len(matched),
                "matched_terms": sorted(
                    {term for item in matched for term in item.matched_terms}
                )[:12],
                "candidate_source": "ledger_recent_spending_rows",
            }
        spending = candidate_spending[:safe_limit]

        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[str, int] = defaultdict(int)
        for tx in spending:
            currency = tx.currency.upper()
            totals[currency] += Decimal(str(tx.amount))
            counts[currency] += 1

        return {
            "items": [self._transaction_payload(tx) for tx in spending],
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
                "start_date": effective_start.isoformat() if effective_start else None,
                "end_date": effective_end.isoformat() if effective_end else None,
                "timezone": get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
            },
        }

    @staticmethod
    def _matches_account(tx: Transaction, account_id: str | None) -> bool:
        if not account_id:
            return True
        needle = str(account_id)
        return needle in {
            str(tx.source_account_id or ""),
            str(tx.destination_account_id or ""),
        }

    @staticmethod
    def _matches_category_names(
        tx: Transaction,
        category_names: list[str] | None,
    ) -> bool:
        needles = [
            str(name or "").strip().casefold()
            for name in category_names or []
            if str(name or "").strip()
        ]
        if not needles:
            return True
        haystacks = [
            str(value or "").casefold()
            for value in (tx.category_path, tx.category_name, tx.category)
            if str(value or "").strip()
        ]
        return any(
            needle == haystack
            or needle in haystack
            or any(part.strip() == needle for part in haystack.split("/"))
            for needle in needles
            for haystack in haystacks
        )

    @staticmethod
    def _transaction_payload(tx: Transaction) -> dict[str, Any]:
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
        }

    async def accounts_summary(self) -> dict[str, Any]:
        accounts = await self._all_accounts()
        card_accounts = [
            account for account in accounts if account.get("subtype") == "credit_card"
        ]
        pending_by_account = await self._pending_card_statement_by_account(
            [str(account.get("id") or "") for account in card_accounts],
            currencies_by_account={
                str(account.get("id") or ""): self._required_currency(
                    account.get("currency_code"), source="account"
                )
                for account in card_accounts
            },
        )
        items = []
        credit_cards = []
        for account in accounts:
            payload = self._json_safe_account(account)
            repayment = self._repayment_summary(
                payload,
                pending_by_account.get(str(payload.get("id") or "")),
            )
            if repayment is not None:
                payload["repayment_summary"] = repayment
                credit_cards.append(repayment)
            items.append(payload)
        return {
            "accounts": items,
            "count": len(items),
            "credit_card_repayment_summaries": credit_cards,
        }

    async def subscriptions_summary(
        self,
        *,
        active_only: bool = True,
    ) -> dict[str, Any]:
        rows = await self._subscription_repo.list(active_only=active_only)
        if active_only:
            rows = [row for row in rows if row.get("active", True) is not False]
        return {
            "subscriptions": rows,
            "count": len(rows),
            "active_only": active_only,
            "duplicate_groups": self._subscription_duplicate_groups(rows),
        }

    async def card_statement_preview(
        self,
        *,
        account_id: str | None = None,
    ) -> dict[str, Any]:
        accounts = [
            account
            for account in await self._all_accounts()
            if account.get("subtype") == "credit_card"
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
        return {"cards": previews, "count": len(previews)}

    async def upcoming_payments(
        self,
        *,
        horizon_days: int = 7,
        include_overdue: bool = True,
    ) -> dict[str, Any]:
        today = self._today()
        horizon = today + timedelta(days=max(0, min(int(horizon_days), 365)))
        start = date.min if include_overdue else today
        obligations: list[dict[str, Any]] = []

        for row in await self._installment_repo.list(active_only=True):
            due = self._parse_date(row.get("next_due_date"))
            if due and start <= due <= horizon:
                obligations.append(
                    self._obligation_payload(
                        source_type="installment",
                        source_id=str(row.get("id") or ""),
                        name=str(row.get("name") or "Installment"),
                        amount=row.get("installment_amount"),
                        currency=row.get("currency"),
                        due_date=due,
                        account_id=row.get("account_id"),
                        status=str(row.get("status") or "active"),
                    )
                )

        for row in await self._subscription_repo.list(active_only=True):
            due = self._parse_date(row.get("next_due_date"))
            if due and start <= due <= horizon:
                obligations.append(
                    self._obligation_payload(
                        source_type="subscription",
                        source_id=str(row.get("id") or ""),
                        name=str(row.get("name") or "Subscription"),
                        amount=row.get("amount"),
                        currency=row.get("currency"),
                        due_date=due,
                        account_id=row.get("account_id"),
                        status="active",
                    )
                )

        accounts = [
            account
            for account in await self._all_accounts()
            if account.get("subtype") == "credit_card"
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
        name_by_id = {
            str(account.get("id") or ""): str(account.get("name") or "Credit card")
            for account in accounts
        }
        currency_by_id = {
            str(account.get("id") or ""): self._required_currency(
                account.get("currency_code"), source="account"
            )
            for account in accounts
        }
        for account_id, statement in pending_by_account.items():
            due = self._parse_date(statement.get("due_date"))
            if due and start <= due <= horizon:
                obligations.append(
                    self._obligation_payload(
                        source_type="card_statement",
                        source_id=str(statement.get("id") or account_id),
                        name=f"{name_by_id.get(account_id, 'Credit card')} statement",
                        amount=statement.get("remaining_due"),
                        currency=self._required_currency(
                            currency_by_id.get(account_id), source="account"
                        ),
                        due_date=due,
                        account_id=account_id,
                        status=str(statement.get("status") or "pending"),
                    )
                )

        obligations.sort(
            key=lambda item: (item["due_date"], item["source_type"], item["name"])
        )
        return {
            "obligations": obligations,
            "count": len(obligations),
            "horizon_days": max(0, min(int(horizon_days), 365)),
            "include_overdue": include_overdue,
            "as_of": today.isoformat(),
            "horizon_date": horizon.isoformat(),
            "summary": self._obligation_summary(obligations),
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

        for row in await self._subscription_repo.list(active_only=False):
            items.extend(
                self._subscription_payment_occurrences(
                    row=row,
                    start_date=start,
                    end_date=end,
                    today=today,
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

    async def _all_accounts(self) -> list[dict[str, Any]]:
        accounts: list[dict[str, Any]] = []
        for account_type in ("asset", "liability", "expense", "income"):
            accounts.extend(await self._account_repo.list_accounts(account_type))
        return accounts

    @staticmethod
    def _json_safe_account(account: dict[str, Any]) -> dict[str, Any]:
        payload = dict(account)
        for field_name in ("opening_balance_as_of", "last_activity_date"):
            field_value = payload.get(field_name)
            if isinstance(field_value, date):
                payload[field_name] = field_value.isoformat()
        return payload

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
    def _normalize_amount(value: Any, currency: Any) -> float:
        code = LedgerReadService._required_currency(currency, source="money")
        amount = Decimal(str(value or 0))
        validate_currency_amount_precision(amount, code)
        return float(quantize_currency_amount(amount, code))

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

    def _subscription_payment_occurrences(
        self,
        *,
        row: dict[str, Any],
        start_date: date,
        end_date: date,
        today: date,
    ) -> list[dict[str, Any]]:
        billing_anchor_date = self._parse_date(row.get("billing_anchor_date"))
        if billing_anchor_date is None:
            return []

        frequency = str(row.get("frequency") or "monthly")
        created_date = self._parse_iso_dateish(row.get("created_at"))
        paid_dates = {
            parsed
            for value in row.get("paid_occurrence_dates") or []
            if (parsed := self._parse_date(value)) is not None
        }
        schedule_floor = effective_schedule_start_date(
            billing_anchor_date=billing_anchor_date,
            frequency=frequency,
            created_at=created_date or billing_anchor_date,
        )
        paid_slots = self._subscription_paid_occurrence_slots(
            paid_dates=paid_dates,
            billing_anchor_date=billing_anchor_date,
            frequency=frequency,
            created_date=schedule_floor,
            end_date=end_date,
        )
        occurrences: list[dict[str, Any]] = []

        schedule_start = max(
            start_date,
            schedule_floor,
        )
        current = self._first_occurrence_on_or_after(
            anchor_date=billing_anchor_date,
            frequency=frequency,
            start=schedule_start,
        )
        while current <= end_date:
            is_paid = current in paid_slots
            if is_paid or row.get("active", True) is not False:
                occurrences.append(
                    self._payment_occurrence_payload(
                        source_type="subscription",
                        source_id=str(row.get("id") or ""),
                        occurrence_date=current,
                        status="posted"
                        if is_paid
                        else self._open_status(
                            occurrence_date=current,
                            today=today,
                        ),
                        name=str(row.get("name") or "Subscription"),
                        amount=row.get("amount"),
                        currency=row.get("currency"),
                        account_id=row.get("account_id"),
                        category_id=row.get("category_id"),
                        tags=row.get("tags"),
                        transaction_id=None,
                    )
                )
            current = self._advance_schedule_date(
                current,
                frequency=frequency,
                anchor_day=billing_anchor_date.day,
                allow_quarterly=True,
            )

        return occurrences

    def _subscription_paid_occurrence_slots(
        self,
        *,
        paid_dates: set[date],
        billing_anchor_date: date,
        frequency: str,
        created_date: date,
        end_date: date,
    ) -> set[date]:
        if not paid_dates:
            return set()

        schedule_end = max(end_date, max(paid_dates))
        current = self._first_occurrence_on_or_after(
            anchor_date=billing_anchor_date,
            frequency=frequency,
            start=created_date,
        )
        schedule: list[date] = []
        while current <= schedule_end:
            schedule.append(current)
            current = self._advance_schedule_date(
                current,
                frequency=frequency,
                anchor_day=billing_anchor_date.day,
                allow_quarterly=True,
            )

        tolerance_days = self._paid_slot_match_tolerance_days(frequency)
        paid_slots: set[date] = set()
        for paid_date in paid_dates:
            if not schedule:
                continue
            slot = min(schedule, key=lambda item: (abs((item - paid_date).days), item))
            if abs((slot - paid_date).days) <= tolerance_days:
                paid_slots.add(slot)
        return paid_slots

    @staticmethod
    def _paid_slot_match_tolerance_days(frequency: str) -> int:
        return 3 if (frequency or "monthly").lower().strip() == "weekly" else 7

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
        paid_due_date = first_due_date

        for payment_number in range(1, installments_paid + 1):
            if start_date <= paid_due_date <= end_date:
                occurrences.append(
                    self._payment_occurrence_payload(
                        source_type="installment",
                        source_id=str(row.get("id") or ""),
                        occurrence_date=paid_due_date,
                        status="posted",
                        name=str(row.get("name") or "Installment"),
                        amount=row.get("installment_amount"),
                        currency=row.get("currency"),
                        account_id=row.get("account_id"),
                        category_id=row.get("category_id"),
                        tags=row.get("tags"),
                        payment_number=payment_number,
                        installments_total=installments_total,
                        transaction_id=None,
                    )
                )
            paid_due_date = self._advance_schedule_date(
                paid_due_date,
                frequency=frequency,
                anchor_day=None,
                allow_quarterly=False,
            )

        remaining = installments_total - installments_paid
        if str(row.get("status") or "active") != "active" or remaining <= 0:
            return occurrences

        due_date = self._parse_date(row.get("next_due_date"))
        if due_date is None:
            return occurrences

        for offset in range(remaining):
            payment_number = installments_paid + offset + 1
            if due_date > end_date:
                break
            if start_date <= due_date <= end_date:
                occurrences.append(
                    self._payment_occurrence_payload(
                        source_type="installment",
                        source_id=str(row.get("id") or ""),
                        occurrence_date=due_date,
                        status=self._open_status(
                            occurrence_date=due_date,
                            today=today,
                        ),
                        name=str(row.get("name") or "Installment"),
                        amount=row.get("installment_amount"),
                        currency=row.get("currency"),
                        account_id=row.get("account_id"),
                        category_id=row.get("category_id"),
                        tags=row.get("tags"),
                        payment_number=payment_number,
                        installments_total=installments_total,
                        transaction_id=None,
                    )
                )
            due_date = self._advance_schedule_date(
                due_date,
                frequency=frequency,
                anchor_day=None,
                allow_quarterly=False,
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

    @staticmethod
    def _first_occurrence_on_or_after(
        *,
        anchor_date: date,
        frequency: str,
        start: date,
    ) -> date:
        normalized = (frequency or "monthly").lower().strip()
        if normalized == "weekly":
            days_until_anchor = (anchor_date.weekday() - start.weekday()) % 7
            return start + timedelta(days=days_until_anchor)
        if normalized == "yearly":
            candidate = LedgerReadService._clamped_date(
                start.year,
                anchor_date.month,
                anchor_date.day,
            )
            if candidate < start:
                candidate = LedgerReadService._clamped_date(
                    start.year + 1,
                    anchor_date.month,
                    anchor_date.day,
                )
            return candidate

        month_step = 3 if normalized == "quarterly" else 1
        for month_offset in range(0, month_step + 12):
            month_index = start.month - 1 + month_offset
            year = start.year + month_index // 12
            month = month_index % 12 + 1
            if normalized == "quarterly" and (month - anchor_date.month) % 3 != 0:
                continue
            candidate = LedgerReadService._clamped_date(
                year,
                month,
                anchor_date.day,
            )
            if candidate >= start:
                return candidate
        raise RuntimeError("Unable to compute payment occurrence")

    @staticmethod
    def _advance_schedule_date(
        current: date,
        *,
        frequency: str,
        anchor_day: int | None,
        allow_quarterly: bool,
    ) -> date:
        normalized = (frequency or "monthly").lower().strip()
        if normalized == "weekly":
            return current + timedelta(days=7)
        if normalized == "yearly":
            return LedgerReadService._add_months(
                current,
                12,
                anchor_day=anchor_day,
            )
        if normalized == "quarterly" and allow_quarterly:
            return LedgerReadService._add_months(
                current,
                3,
                anchor_day=anchor_day,
            )
        return LedgerReadService._add_months(
            current,
            1,
            anchor_day=anchor_day,
        )

    @staticmethod
    def _add_months(
        current: date,
        months: int,
        *,
        anchor_day: int | None,
    ) -> date:
        month_index = current.month - 1 + months
        year = current.year + month_index // 12
        month = month_index % 12 + 1
        day = anchor_day or current.day
        return LedgerReadService._clamped_date(year, month, day)

    @staticmethod
    def _clamped_date(year: int, month: int, day: int) -> date:
        return date(year, month, min(day, calendar.monthrange(year, month)[1]))

    def _repayment_summary(
        self,
        account: dict[str, Any],
        pending_statement: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if account.get("subtype") != "credit_card":
            return None
        credit_card = account.get("credit_card")
        if not isinstance(credit_card, dict):
            return None
        if pending_statement is not None:
            return {
                "statement_id": str(pending_statement.get("id") or ""),
                "account_id": str(account.get("id") or ""),
                "account_name": str(account.get("name") or "Credit card"),
                "currency": self._required_currency(
                    account.get("currency_code"), source="account"
                ),
                "due_date": pending_statement.get("due_date"),
                "amount_due": pending_statement.get("remaining_due"),
                "minimum_payment_due": pending_statement.get("minimum_payment_due"),
                "status": pending_statement.get("status"),
                "source": "pending_statement",
                "amount_kind": "settlement_remaining_due",
                "recommendation_allowed": True,
            }
        due_date = self._forecast_due_date(credit_card)
        return {
            "statement_id": None,
            "account_id": str(account.get("id") or ""),
            "account_name": str(account.get("name") or "Credit card"),
            "currency": self._required_currency(
                account.get("currency_code"), source="account"
            ),
            "due_date": due_date,
            "amount_due": credit_card.get("next_statement_amount"),
            "minimum_payment_due": None,
            "status": "forecast",
            "source": "profile_forecast",
            "amount_kind": "open_cycle_forecast",
            "recommendation_allowed": False,
        }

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
            "account_id": str(account.get("id") or ""),
            "statement_amount": credit_card.get("next_statement_amount"),
            "new_charges": credit_card.get("next_statement_new_charges"),
            "cycle_start": credit_card.get("next_statement_cycle_start"),
            "cycle_end": credit_card.get("next_statement_cycle_end"),
            "due_date": self._forecast_due_date(credit_card),
            "source": "open_cycle_forecast",
        }
        return {
            "account_id": str(account.get("id") or ""),
            "account_name": str(account.get("name") or "Credit card"),
            "currency": self._required_currency(
                account.get("currency_code"), source="account"
            ),
            "forecast": forecast,
            "pending_statement": pending_statement,
        }

    @staticmethod
    def _forecast_due_date(credit_card: dict[str, Any]) -> str | None:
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
            remaining = Decimal(str(row.get("settlement_remaining_due") or 0))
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
                "paid_amount": self._normalize_amount(
                    row.get("effective_paid_amount"), currency
                ),
                "status": str(row.get("reminder_state") or "upcoming"),
                "source": row.get("source"),
                "is_confirmed": bool(row.get("is_confirmed")),
                "cycle_state": row.get("cycle_state"),
                "obligation_state": row.get("obligation_state"),
                "payment_attribution_basis": row.get("payment_attribution_basis"),
                "reminder_reason": row.get("reminder_reason"),
                "recommendation_allowed": True,
            }
            pending[account_id] = payload
        return pending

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
                    match = dict(right)
                    match["duplicate_reason"] = reason
                    matches.append(match)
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
    def _obligation_payload(
        *,
        source_type: str,
        source_id: str,
        name: str,
        amount: Any,
        currency: Any,
        due_date: date,
        account_id: Any,
        status: str,
    ) -> dict[str, Any]:
        return {
            "source_type": source_type,
            "source_id": source_id,
            "name": name,
            "amount": LedgerReadService._normalize_amount(amount, currency),
            "currency": LedgerReadService._required_currency(
                currency, source=source_type
            ),
            "due_date": due_date.isoformat(),
            "account_id": str(account_id or ""),
            "status": status,
        }

    @staticmethod
    def _obligation_summary(obligations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        totals: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[tuple[str, str], int] = defaultdict(int)
        for item in obligations:
            key = (str(item["source_type"]), str(item["currency"]))
            totals[key] += Decimal(str(item["amount"]))
            counts[key] += 1
        return [
            {
                "source_type": source_type,
                "currency": currency,
                "amount": float(amount),
                "count": counts[(source_type, currency)],
            }
            for (source_type, currency), amount in sorted(totals.items())
        ]
