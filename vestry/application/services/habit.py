"""CLI/TUI Adapter over the canonical bookkeeping-defaults matcher."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from vestry.application.services.bookkeeping_defaults import (
    BookkeepingDefaultsService,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.market.tools import MarketDataProvider


@dataclass(slots=True)
class HabitDefaults:
    """Presentation-friendly defaults projected from one canonical ranking."""

    ledger_id: str | None = None
    ledger_name: str | None = None
    account_name: str | None = None
    category_name: str | None = None
    tags: list[str] = field(default_factory=list)


class HabitService:
    """Adapt canonical bookkeeping suggestions for legacy-free CLI presentation."""

    def __init__(self, *, market_data_provider: MarketDataProvider) -> None:
        self._market_data_provider = market_data_provider

    async def get_defaults(
        self,
        description: str,
        ledger_id: str | None = None,
        *,
        amount: Decimal | str | float | int | None = None,
        tags: list[str] | None = None,
        as_of: date | None = None,
    ) -> HabitDefaults:
        result = await BookkeepingDefaultsService(
            market_data_provider=self._market_data_provider
        ).suggest(
            query=description,
            amount=amount,
            tags=tags,
            ledger_id=ledger_id,
            as_of=as_of or ledger_business_date(),
        )
        resolved_ledger_id = str(result["ledger_id"])
        top_account = result.get("top_account")
        top_category = result.get("top_category")

        ledger = await LedgerRepository(ledger_id=resolved_ledger_id).get_ledger(
            resolved_ledger_id
        )
        ledger_name = None
        if ledger is not None:
            ledger_name = str(ledger.get("name") or "").strip() or None

        return HabitDefaults(
            ledger_id=resolved_ledger_id,
            ledger_name=ledger_name,
            account_name=(
                str(top_account.get("name") or "").strip() or None
                if isinstance(top_account, dict)
                else None
            ),
            category_name=(
                str(top_category.get("path") or top_category.get("name") or "").strip()
                or None
                if isinstance(top_category, dict)
                else None
            ),
            tags=[str(value) for value in result.get("suggested_tags") or []],
        )


__all__ = ["HabitDefaults", "HabitService"]
