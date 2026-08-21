"""Canonical account-balance read model for writes and user-facing reads."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.models import AccountModel
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.installment_exposure import (
    compute_credit_card_current_balance,
    load_active_installment_exposures,
)


class FxRateResolver(Protocol):
    async def get_rate(
        self,
        from_currency: str,
        to_currency: str,
        *,
        as_of: date,
        session,
        ledger_id,
    ) -> Decimal: ...


@dataclass(frozen=True, slots=True)
class AccountBalanceView:
    ledger_balance: Decimal
    installment_outstanding_amount: Decimal
    current_balance: Decimal


async def compute_account_balance_views(
    *,
    session,
    accounts: list[AccountModel],
    fx_rate_resolver: FxRateResolver,
    as_of: date | None = None,
) -> dict[UUID, AccountBalanceView]:
    """Resolve one canonical balance view, including installment FX exposure."""

    if not accounts:
        return {}
    effective_date = as_of or ledger_business_date()
    accounts_by_ledger: dict[UUID, list[AccountModel]] = defaultdict(list)
    for account in accounts:
        accounts_by_ledger[account.ledger_id].append(account)

    views: dict[UUID, AccountBalanceView] = {}
    rate_cache: dict[tuple[UUID, str, str, date], Decimal] = {}
    for ledger_id, ledger_accounts in accounts_by_ledger.items():
        ledger_balances = await compute_account_balances(
            session=session,
            ledger_id=ledger_id,
            accounts=ledger_accounts,
            as_of=as_of,
        )
        credit_cards = {
            account.id: account
            for account in ledger_accounts
            if account.type == "credit_card"
        }
        exposure_totals = {
            account_id: Decimal("0") for account_id in credit_cards
        }
        exposures = await load_active_installment_exposures(
            session=session,
            ledger_id=ledger_id,
            account_ids=set(credit_cards),
            as_of=as_of,
        )
        for exposure in exposures:
            account = credit_cards.get(exposure.account_id)
            if account is None:
                continue
            amount = exposure.contractual_remaining_amount
            from_currency = str(exposure.currency or account.currency).upper()
            to_currency = str(account.currency).upper()
            if from_currency != to_currency:
                cache_key = (
                    ledger_id,
                    from_currency,
                    to_currency,
                    effective_date,
                )
                rate = rate_cache.get(cache_key)
                if rate is None:
                    rate = await fx_rate_resolver.get_rate(
                        from_currency,
                        to_currency,
                        as_of=effective_date,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    rate_cache[cache_key] = rate
                amount *= rate
            exposure_totals[account.id] = quantize_currency_amount(
                exposure_totals[account.id] + amount,
                to_currency,
            )

        for account in ledger_accounts:
            currency = str(account.currency).upper()
            ledger_balance = quantize_currency_amount(
                ledger_balances.get(account.id, Decimal("0")),
                currency,
            )
            installment_outstanding = exposure_totals.get(
                account.id,
                quantize_currency_amount(Decimal("0"), currency),
            )
            current_balance = ledger_balance
            if account.type == "credit_card":
                current_balance = compute_credit_card_current_balance(
                    ledger_balance=ledger_balance,
                    installment_outstanding_amount=installment_outstanding,
                    currency=currency,
                )
            views[account.id] = AccountBalanceView(
                ledger_balance=ledger_balance,
                installment_outstanding_amount=installment_outstanding,
                current_balance=current_balance,
            )
    return views


__all__ = ["AccountBalanceView", "FxRateResolver", "compute_account_balance_views"]
