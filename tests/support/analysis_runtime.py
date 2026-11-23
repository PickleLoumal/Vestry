"""Construction-only dependencies for registry contract tests."""

from __future__ import annotations

from vestry.analysis_runtime import (
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisExecutionResult,
    AnalysisWriteRequest,
)


class ConstructionOnlyAnalysisExecutor:
    """Fail clearly if a registry-shape test accidentally executes analysis."""

    execution_policy = AnalysisExecutionPolicy()

    async def analysis_exec(
        self,
        request: AnalysisExecRequest,
    ) -> AnalysisExecutionResult:
        del request
        raise AssertionError("construction-only analysis executor was invoked")

    async def analysis_write(
        self,
        request: AnalysisWriteRequest,
    ) -> AnalysisExecutionResult:
        del request
        raise AssertionError("construction-only analysis executor was invoked")

    async def cancel_session(self, *, owner_id: str, session_id: str) -> None:
        del owner_id, session_id
        raise AssertionError("construction-only analysis executor was invoked")

    async def prepare_session_deletion(
        self, *, owner_id: str, session_id: str
    ) -> tuple[str, ...]:
        del owner_id, session_id
        raise AssertionError("construction-only analysis executor was invoked")

    async def commit_session_deletion(
        self, *, workspace_ids: tuple[str, ...]
    ) -> tuple[str, ...]:
        del workspace_ids
        raise AssertionError("construction-only analysis executor was invoked")

    async def aclose(self) -> None:
        return None


CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR = ConstructionOnlyAnalysisExecutor()


class ConstructionOnlyMarketDataProvider:
    """Fail clearly if a registry-shape test executes a market provider."""

    async def get_fx_pair_rate(
        self,
        base_currency: str,
        quote_currency: str,
    ):
        del base_currency, quote_currency
        raise AssertionError("construction-only market data provider was invoked")

    async def get_historical_fx_pair_rates(
        self,
        base_currency: str,
        quote_currency: str,
        *,
        as_of_dates,
        max_lookback_days: int = 7,
    ):
        del base_currency, quote_currency, as_of_dates, max_lookback_days
        raise AssertionError("construction-only market data provider was invoked")

    async def get_macro_indicators(self):
        raise AssertionError("construction-only market data provider was invoked")

    async def get_quote_history(self, *, tickers: list[str], period: str):
        del tickers, period
        raise AssertionError("construction-only market data provider was invoked")


CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER = ConstructionOnlyMarketDataProvider()


class ConstructionOnlyWebSearchClient:
    """Fail clearly if a registry-shape test executes a web search."""

    async def search(self, query: str, *, max_results: int = 10):
        del query, max_results
        raise AssertionError("construction-only web-search client was invoked")

    async def fetch(self, url: str):
        raise AssertionError("construction-only page reader was invoked")


CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT = ConstructionOnlyWebSearchClient()


def construction_only_proposal_service():
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    return ProposalService(store=InMemoryProposalStore(), executors={})


__all__ = [
    "CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR",
    "CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER",
    "CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT",
    "ConstructionOnlyAnalysisExecutor",
    "ConstructionOnlyMarketDataProvider",
    "ConstructionOnlyWebSearchClient",
    "construction_only_proposal_service",
]
