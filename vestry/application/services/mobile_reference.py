"""A revision-bound projection of the canonical bookkeeping reference data."""

from __future__ import annotations

from sqlalchemy import select

from vestry.ledger.currencies import currency_minor_units, supported_currency_codes
from vestry.ledger.db import ledger_read_snapshot_scope
from vestry.ledger.models import CurrentTransactionModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.revision import LedgerRevisionService
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS, normalize_tags_for_api
from vestry.market.tools import MarketDataProvider


class MobileReferenceService:
    def __init__(
        self, *, actor: str, timezone: str, market_data_provider: MarketDataProvider
    ) -> None:
        self._market_data_provider = market_data_provider
        self.actor = actor
        self.timezone = timezone

    async def snapshot(self, *, known_revision: int | None = None) -> dict:
        async with ledger_read_snapshot_scope() as session:
            ledgers = await LedgerRepository(owner_user_id=self.actor).list_ledgers()
            if len(ledgers) != 1:
                raise ValueError("Computer must have exactly one existing ledger")
            ledger = ledgers[0]
            ledger_id = ledger["id"]
            revisions = LedgerRevisionService()
            accounts = LedgerAccountRepository(
                ledger_id,
                owner_user_id=self.actor,
                market_data_provider=self._market_data_provider,
            )
            categories = LedgerCategoryRepository(ledger_id, owner_user_id=self.actor)
            revision = await revisions.current(ledger_id=ledger_id)
            if revision == known_revision:
                return {
                    "ledger_id": ledger_id,
                    "revision": revision,
                    "unchanged": True,
                    "actor": self.actor,
                    "timezone": self.timezone,
                }
            active = await accounts.list_accounts(include_goal_virtual=False)
            archived = await accounts.list_accounts(
                include_goal_virtual=False, archived=True
            )
            category_rows = await categories.list_categories(include_archived=True)
            rows = await session.scalars(
                select(CurrentTransactionModel.tags).where(
                    CurrentTransactionModel.ledger_id
                    == accounts._coerce_uuid(ledger_id)
                )
            )
            labels = set(CANONICAL_LEDGER_TAGS)
            for tags in rows:
                labels.update(normalize_tags_for_api(tags))
            return {
                "ledger_id": ledger_id,
                "actor": self.actor,
                "revision": revision,
                "unchanged": False,
                "ledger": ledger,
                "timezone": self.timezone,
                "accounts": active + archived,
                "categories": category_rows,
                "tags": [
                    {
                        "id": tag,
                        "name": tag,
                        "is_business": tag in CANONICAL_LEDGER_TAGS,
                    }
                    for tag in sorted(labels)
                ],
                "currencies": [
                    {"code": code, "minor_units": currency_minor_units(code)}
                    for code in sorted(supported_currency_codes())
                ],
            }
