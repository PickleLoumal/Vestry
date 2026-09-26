"""Read-only ledger context for CSV matching and duplicate detection."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.fx_preflight import HistoricalFxRateKey
from vestry.imports.matching import (
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
)
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CurrentTransactionModel,
    LedgerModel,
)
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market.tools import MarketDataProvider


async def load_csv_import_analysis_context(
    owner_user_id: str,
    ledger_id: UUID,
) -> CsvImportAnalysisContext:
    """Load the current owner-scoped ledger identities without mutating them."""

    async with session_scope() as session:
        ledger = (
            await session.execute(
                select(
                    LedgerModel.owner_user_id,
                    LedgerModel.reporting_currency,
                ).where(LedgerModel.id == ledger_id)
            )
        ).one_or_none()
        if ledger is None or (
            ledger.owner_user_id is not None
            and str(ledger.owner_user_id) != owner_user_id
        ):
            raise KeyError(ledger_id)

        account_rows = (
            await session.execute(
                select(
                    AccountModel.id,
                    AccountModel.name,
                    AccountModel.currency,
                    AccountModel.type,
                    AccountModel.card_last4,
                ).where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.is_system.is_(False),
                )
            )
        ).all()
        category_rows = (
            await session.execute(
                select(
                    CategoryModel.id,
                    CategoryModel.name,
                    CategoryModel.type,
                    CategoryModel.parent_id,
                ).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.archived_at.is_(None),
                )
            )
        ).all()
        transaction_rows = (
            await session.execute(
                select(
                    CurrentTransactionModel.id,
                    CurrentTransactionModel.account_id,
                    CurrentTransactionModel.date,
                    CurrentTransactionModel.amount,
                    CurrentTransactionModel.currency,
                    CurrentTransactionModel.description,
                    CurrentTransactionModel.external_ref,
                    CurrentTransactionModel.category_id,
                    CurrentTransactionModel.type,
                ).where(CurrentTransactionModel.ledger_id == ledger_id)
            )
        ).all()

    return CsvImportAnalysisContext(
        accounts=tuple(
            ExistingAccount(
                account_id=str(row.id),
                name=str(row.name),
                currency=str(row.currency),
                account_type=str(row.type),
                card_last4=str(row.card_last4) if row.card_last4 else None,
            )
            for row in account_rows
        ),
        categories=tuple(
            ExistingCategory(
                category_id=str(row.id),
                name=str(row.name),
                category_type=str(row.type),
                parent_id=str(row.parent_id) if row.parent_id else None,
            )
            for row in category_rows
            if not is_internal_category_name(str(row.name))
        ),
        transactions=tuple(
            ExistingTransaction(
                transaction_id=str(row.id),
                account_id=str(row.account_id),
                booked_on=row.date,
                amount=row.amount,
                currency=str(row.currency),
                description=str(row.description or ""),
                external_id=str(row.external_ref) if row.external_ref else None,
                category_id=str(row.category_id) if row.category_id else None,
                transaction_type=str(row.type) if row.type else None,
            )
            for row in transaction_rows
        ),
        default_currency=str(ledger.reporting_currency).upper(),
    )


async def load_csv_import_historical_fx_rates(
    _owner_user_id: str,
    ledger_id: UUID,
    requests: tuple[HistoricalFxRateKey, ...],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[HistoricalFxRateKey, Decimal]:
    """Resolve/persist only dated FX closes required by CSV preflight."""

    return await LedgerFxService(
        market_data_provider=market_data_provider,
        ledger_id=ledger_id,
    ).ensure_historical_rates(
        requests,
        ledger_id=ledger_id,
    )


__all__ = [
    "load_csv_import_analysis_context",
    "load_csv_import_historical_fx_rates",
]
