"""Actor-scoped financial identity shared by application read services."""

from dataclasses import dataclass
from datetime import date

from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.market.tools import MarketDataProvider
from vestry.orchestrator.runtime_context import get_runtime_user_id


@dataclass(frozen=True, slots=True)
class FinancialReadContext:
    """Actor-owned financial identity for a dated read."""

    ledger_id: str
    as_of: str
    timezone: str
    reporting_currency: str



async def resolve_repository_financial_context(
    repository: LedgerAnalyticsRepository,
    *,
    as_of: object | None,
    require_as_of: bool = False,
) -> FinancialReadContext:
    """Resolve immutable ledger identity from one actor-scoped repository."""

    ledger_id = str(await repository.resolved_ledger_id()).strip()
    if not ledger_id:
        raise RuntimeError("financial reads require a ledger identity")
    reporting_currency = str(await repository.get_reporting_currency()).strip().upper()
    if len(reporting_currency) != 3 or not reporting_currency.isalpha():
        raise RuntimeError(
            "financial reads require a three-letter reporting currency"
        )
    if require_as_of and not str(as_of or "").strip():
        raise ValueError("as_of is required for a replayable financial read scope")
    resolved_as_of = str(as_of or ledger_business_date().isoformat()).strip()
    date.fromisoformat(resolved_as_of)
    return FinancialReadContext(
        ledger_id=ledger_id,
        as_of=resolved_as_of,
        timezone=normalize_timezone_name(get_actor_timezone()),
        reporting_currency=reporting_currency,
    )



def make_actor_financial_repository(
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerAnalyticsRepository:
    """Construct the actor-scoped canonical financial read repository."""

    return LedgerAnalyticsRepository(
        market_data_provider=market_data_provider,
        owner_user_id=get_runtime_user_id() or get_ledger_owner_user_id(),
    )



async def resolve_actor_financial_context(
    *,
    market_data_provider: MarketDataProvider,
    as_of: object | None,
    require_as_of: bool = False,
) -> FinancialReadContext:
    """Resolve immutable ledger identity for an application read."""

    repository = make_actor_financial_repository(
        market_data_provider=market_data_provider,
    )
    return await resolve_repository_financial_context(
        repository,
        as_of=as_of,
        require_as_of=require_as_of,
    )

