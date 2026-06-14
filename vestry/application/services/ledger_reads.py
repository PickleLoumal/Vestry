"""Read-only ledger snapshots for chat tools and API endpoints."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from sqlalchemy import select

from vestry.application.services.bookkeeping_defaults import rank_matching_transactions
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.db import session_scope
from vestry.ledger.models import CreditCardStatementModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.credit_card_statements import compute_due_date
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
        today_provider: Callable[[], date] | None = None,
    ) -> None:
        self._transaction_repo = transaction_repo or LedgerTransactionRepository()
        self._account_repo = account_repo or LedgerAccountRepository()
        self._subscription_repo = subscription_repo or LedgerSubscriptionRepository()
        self._installment_repo = installment_repo or LedgerInstallmentRepository()
        self._today_provider = today_provider or self._hong_kong_today

    @staticmethod
    def _hong_kong_today() -> date:
        return datetime.now(ZoneInfo("Asia/Hong_Kong")).date()

    def _today(self) -> date:
        return self._today_provider()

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
                "timezone": "Asia/Hong_Kong",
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
        pending_by_account = await self._pending_card_statement_by_account(
            [
                str(a.get("id") or "")
                for a in accounts
                if a.get("subtype") == "credit_card"
            ]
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
            [str(account.get("id") or "") for account in accounts]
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
            [str(account.get("id") or "") for account in accounts]
        )
        name_by_id = {
            str(account.get("id") or ""): str(account.get("name") or "Credit card")
            for account in accounts
        }
        currency_by_id = {
            str(account.get("id") or ""): str(account.get("currency_code") or "HKD")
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
                        currency=currency_by_id.get(account_id, "HKD"),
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

    async def _all_accounts(self) -> list[dict[str, Any]]:
        accounts: list[dict[str, Any]] = []
        for account_type in ("asset", "liability", "expense", "income"):
            accounts.extend(await self._account_repo.list_accounts(account_type))
        return accounts

    @staticmethod
    def _json_safe_account(account: dict[str, Any]) -> dict[str, Any]:
        payload = dict(account)
        last_activity = payload.get("last_activity_date")
        if isinstance(last_activity, date):
            payload["last_activity_date"] = last_activity.isoformat()
        return payload

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value))
        except ValueError:
            return None

    @staticmethod
    def _normalize_amount(value: Any) -> float:
        return float(Decimal(str(value or 0)).quantize(Decimal("0.01")))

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
                "account_id": str(account.get("id") or ""),
                "account_name": str(account.get("name") or "Credit card"),
                "currency": str(account.get("currency_code") or "HKD"),
                "due_date": pending_statement.get("due_date"),
                "amount_due": pending_statement.get("remaining_due"),
                "minimum_payment_due": pending_statement.get("minimum_payment_due"),
                "status": pending_statement.get("status"),
                "source": "pending_statement",
            }
        due_date = self._forecast_due_date(credit_card)
        return {
            "account_id": str(account.get("id") or ""),
            "account_name": str(account.get("name") or "Credit card"),
            "currency": str(account.get("currency_code") or "HKD"),
            "due_date": due_date,
            "amount_due": credit_card.get("next_statement_amount"),
            "minimum_payment_due": None,
            "status": "forecast",
            "source": "profile_forecast",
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
            "currency": str(account.get("currency_code") or "HKD"),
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
    ) -> dict[str, dict[str, Any]]:
        ids = [
            self._account_repo._coerce_uuid(account_id)
            for account_id in account_ids
            if account_id
        ]
        ids = [account_id for account_id in ids if account_id is not None]
        if not ids:
            return {}
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        select(CreditCardStatementModel)
                        .where(CreditCardStatementModel.account_id.in_(ids))
                        .order_by(CreditCardStatementModel.due_date.asc())
                    )
                )
                .scalars()
                .all()
            )
        pending: dict[str, dict[str, Any]] = {}
        today = self._today()
        for row in rows:
            remaining = Decimal(str(row.statement_balance or 0)) - Decimal(
                str(row.paid_amount or 0)
            )
            if remaining <= Decimal("0.00"):
                continue
            account_id = str(row.account_id)
            status = "overdue" if row.due_date < today else "pending"
            payload = {
                "id": str(row.id),
                "account_id": account_id,
                "due_date": row.due_date.isoformat(),
                "closing_date": row.closing_date.isoformat(),
                "statement_balance": self._normalize_amount(row.statement_balance),
                "remaining_due": self._normalize_amount(remaining),
                "minimum_payment_due": self._normalize_amount(row.minimum_payment_due),
                "paid_amount": self._normalize_amount(row.paid_amount),
                "status": status,
                "source": row.source,
                "is_confirmed": row.is_confirmed,
            }
            pending.setdefault(account_id, payload)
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
        if str(left.get("currency") or "").upper() != str(
            right.get("currency") or ""
        ).upper():
            return None
        if str(left.get("frequency") or "").lower() != str(
            right.get("frequency") or ""
        ).lower():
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
            "amount": LedgerReadService._normalize_amount(amount),
            "currency": str(currency or "HKD").upper(),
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
