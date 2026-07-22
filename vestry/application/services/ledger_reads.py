"""Read-only ledger snapshots for chat tools and API endpoints."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any, Literal
from urllib.parse import urlparse

from vestry.application.services.bookkeeping_defaults import rank_matching_transactions
from vestry.application.services.installment_policy import scheduled_due_date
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
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.credit_card_statements import compute_due_date
from vestry.ledger.subscription_recurrence import (
    effective_schedule_start_date,
    occurrences_between,
    paid_occurrence_slots,
)
from vestry.ledger.tag_query import normalize_tags_for_api

SpendingPeriod = Literal["this_week", "recent"]


class LedgerReadService:
    """Deterministic read facade for finance questions in chat and REST."""

    def __init__(
        self,
        *,
        transaction_repo: LedgerTransactionRepository | None = None,
        account_repo: LedgerAccountRepository | None = None,
        category_repo: LedgerCategoryRepository | None = None,
        subscription_repo: LedgerSubscriptionRepository | None = None,
        installment_repo: LedgerInstallmentRepository | None = None,
        statement_repo: CreditCardStatementRepository | None = None,
        today_provider: Callable[[], date] | None = None,
    ) -> None:
        self._transaction_repo = transaction_repo or LedgerTransactionRepository()
        self._account_repo = account_repo or LedgerAccountRepository()
        self._category_repo = category_repo or LedgerCategoryRepository()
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

        account_by_id = (
            {
                str(account.get("id") or ""): account
                for account in await self._all_accounts()
            }
            if spending
            else {}
        )

        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
        counts: dict[str, int] = defaultdict(int)
        for tx in spending:
            currency = tx.currency.upper()
            totals[currency] += Decimal(str(tx.amount))
            counts[currency] += 1

        return {
            "items": [
                self._transaction_payload(tx, account_by_id=account_by_id)
                for tx in spending
            ],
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
        account_name = str(
            tx.source_account or tx.destination_account or ""
        ).strip()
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

    async def accounts_summary(self) -> dict[str, Any]:
        accounts = await self._all_accounts()
        card_accounts = [
            account for account in accounts if account.get("type") == "credit_card"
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
        account_by_id = {
            str(account.get("id") or ""): account
            for account in await self._all_accounts()
        }
        rows = [
            {
                **row,
                **self._account_identity(
                    account_by_id.get(str(row.get("account_id") or "")),
                    account_id=str(row.get("account_id") or ""),
                    account_name=str(row.get("account_name") or ""),
                ),
            }
            for row in rows
        ]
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
        return {"cards": previews, "count": len(previews)}

    async def upcoming_payments(
        self,
        *,
        horizon_days: int = 7,
        include_overdue: bool = True,
        source_types: list[str] | tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        today = self._today()
        ledger_id = await self._account_repo.resolved_ledger_id()
        scope = ObligationQueryScope.create(
            entity_scope=f"ledger:{ledger_id}",
            as_of=today,
            horizon_days=horizon_days,
            timezone=get_actor_timezone() or DEFAULT_LEDGER_TIMEZONE,
            include_overdue=include_overdue,
            source_types=source_types,
        )
        obligations: list[PaymentObligation] = []
        issues: list[ObligationProjectionIssue] = []

        all_accounts = await self._all_accounts()
        account_by_id = {
            str(account.get("id") or ""): account
            for account in all_accounts
        }
        categories = await self._category_repo.list_categories()
        category_by_id = {
            str(category.get("id") or ""): category for category in categories
        }

        if scope.includes(ObligationSourceType.INSTALLMENT):
            for row in await self._installment_repo.list(active_only=True):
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
            for row in await self._subscription_repo.list(active_only=True):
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
                    [str(account.get("id") or "") for account in accounts]
                )
            )
            for account in accounts:
                account_id = str(account.get("id") or "")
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
                    if not scope.contains(due):
                        continue
                    try:
                        obligations.append(
                            project_card_statement_obligation(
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
                            )
                        )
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
            serialized_obligations.append(payload)
        query_scope = scope.metadata()
        availability = availability_payload(obligations=obligations, issues=issues)
        summaries = (
            self._obligation_summary(serialized_obligations)
            if availability["state"] == "available"
            else []
        )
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
            "summary": summaries,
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
        for account_type in ("asset", "liability"):
            accounts.extend(await self._account_repo.list_accounts(account_type))
        return accounts

    @staticmethod
    def _json_safe_account(account: dict[str, Any]) -> dict[str, Any]:
        payload = dict(account)
        payload["card_network"] = str(payload.get("card_network") or "generic")
        payload["card_last4"] = str(payload.get("card_last4") or "").strip() or None
        for field_name in ("opening_balance_as_of", "last_activity_date"):
            field_value = payload.get(field_name)
            if isinstance(field_value, date):
                payload[field_name] = field_value.isoformat()
        return payload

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
        paid_slots = paid_occurrence_slots(
            paid_dates=paid_dates,
            billing_anchor_date=billing_anchor_date,
            frequency=frequency,
            schedule_start=schedule_floor,
            schedule_end=end_date,
        )
        occurrences: list[dict[str, Any]] = []

        schedule_start = max(
            start_date,
            schedule_floor,
        )
        for current in occurrences_between(
            billing_anchor_date=billing_anchor_date,
            frequency=frequency,
            start=schedule_start,
            end=end_date,
        ):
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
        return occurrences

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
        for payment_number in range(1, installments_total + 1):
            due_date = scheduled_due_date(
                anchor_date=first_due_date,
                frequency=frequency,
                payment_number=payment_number,
            )
            is_paid = payment_number <= installments_paid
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

    def _repayment_summary(
        self,
        account: dict[str, Any],
        pending_statement: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if account.get("type") != "credit_card":
            return None
        credit_card = account.get("credit_card")
        if not isinstance(credit_card, dict):
            return None
        if pending_statement is not None:
            return {
                "statement_id": str(pending_statement.get("id") or ""),
                **self._account_identity(account),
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
            **self._account_identity(account),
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
            **self._account_identity(account),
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

    async def _actionable_card_statement_rows_by_account(
        self,
        account_ids: list[str],
    ) -> dict[str, list[dict[str, Any]]]:
        """Return every source-owned actionable finalized statement."""

        ids = [str(account_id) for account_id in account_ids if str(account_id)]
        actionable_by_account: dict[str, list[dict[str, Any]]] = {}
        today = self._today()
        for account_id in ids:
            statements = await self._statement_repo.list_statements(
                account_id,
                as_of=today,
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
                        "remaining_due": statement.get(
                            "settlement_remaining_due"
                        ),
                        "paid_amount": statement.get("effective_paid_amount"),
                        "status": statement.get("reminder_state"),
                    }
                )
            if rows:
                rows.sort(
                    key=lambda item: self._parse_date(item.get("due_date"))
                    or date.max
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
