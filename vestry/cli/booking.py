"""A transaction draft and the selected ledger's choices for both terminals."""

from dataclasses import dataclass
from datetime import date

from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
from vestry.application.services.transaction_parse import (
    TransactionParseService,
    load_transaction_parse_context,
    require_bookable_parse,
)
from vestry.application.services.transaction_parse_contract import (
    ParseCategory,
    TransactionParseContext,
    TransactionParseResponse,
)
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS
from vestry.market.tools import MarketDataProvider


@dataclass
class BookingDraft:
    ledger_id: str
    ledger_name: str
    entry: TransactionParseResponse
    context: TransactionParseContext
    budget_tag: str | None

    @property
    def categories(self) -> list[ParseCategory]:
        return [row for row in self.context.categories if row.type == self.entry.type]

    def payload(self) -> dict:
        return {
            "type": self.entry.type,
            "amount": self.entry.amount_decimal,
            "description": self.entry.description,
            "date": self.entry.date,
            "currency": self.entry.currency,
            "source_account_id": self.entry.source_account_id,
            "destination_account_id": self.entry.destination_account_id,
            "category_id": self.entry.category_id,
            "tags": [self.budget_tag] if self.budget_tag else [],
        }


async def prepare_booking(
    text: str, ledger: dict, provider: MarketDataProvider
) -> BookingDraft:
    context = await load_transaction_parse_context(
        market_data_provider=provider, ledger=ledger
    )
    parsed = await TransactionParseService(market_data_provider=provider).parse(
        text, context=context
    )
    entry = TransactionParseResponse.model_validate(parsed)
    require_bookable_parse(entry)
    draft = BookingDraft(str(ledger["id"]), ledger["name"], entry, context, None)
    if entry.type == "transfer":
        return draft
    if entry.type == "expense" or not (entry.source_account_id and entry.category_id):
        suggestions = await BookkeepingDefaultsService(
            market_data_provider=provider
        ).suggest(
            query=entry.description,
            amount=entry.amount_decimal,
            currency=entry.currency,
            ledger_id=draft.ledger_id,
            transaction_type=entry.type,
            as_of=date.fromisoformat(entry.date),
        )
        if not entry.source_account_id:
            suggestion = next(iter(suggestions["top_accounts"]), {})
            entry.source_account_id = next(
                (a.id for a in context.accounts if a.id == suggestion.get("id")), None
            )
        if not entry.category_id:
            suggestion = next(iter(suggestions["top_categories"]), {})
            entry.category_id = next(
                (c.id for c in draft.categories if c.id == suggestion.get("id")), None
            )
        if entry.type == "expense":
            draft.budget_tag = next(
                (
                    t
                    for t in suggestions["suggested_tags"]
                    if t in CANONICAL_LEDGER_TAGS
                ),
                None,
            )
    return draft
