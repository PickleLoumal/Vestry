"""
Scout Agent Cost Control Tests.

Critical tests to ensure external API calls (Tavily, Market Data) are only made when necessary.
Every unnecessary API call = wasted money.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from vestry.agents.scout.agent import ScoutAgent
from vestry.orchestrator.models import ScoutDirectives


class TestScoutCostControl:
    """
    Test that Scout Agent respects cost control flags.
    
    CRITICAL: These tests prevent unnecessary API charges.
    """
    
    @pytest.mark.asyncio
    async def test_scout_skips_search_when_flag_is_false(self):
        """
        Test that should_search=False prevents Tavily API call.
        
        Cost Impact: Each Tavily search costs ~$0.01
        """
        agent = ScoutAgent()
        
        # Mock the web search client
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,  # CRITICAL: This should prevent API call
            search_topic="",
            target_tickers=[],
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Search should NOT have been called
        agent.web_search.search.assert_not_called()
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_calls_search_when_flag_is_true(self):
        """
        Test that should_search=True DOES call Tavily API.
        
        This ensures the flag works both ways.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=True,
            search_topic="test query",
            target_tickers=[],
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Search SHOULD have been called exactly once
        agent.web_search.search.assert_called_once()
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_skips_market_when_tickers_empty(self):
        """
        Test that empty ticker list prevents market data API call.
        
        Cost Impact: Market data calls may have rate limits.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,
            search_topic="",
            target_tickers=[],  # CRITICAL: Empty list should prevent call
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Market snapshot should NOT have been called
        # Scout skips the call entirely when tickers list is empty
        agent.market.snapshot.assert_not_called()
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_calls_market_when_tickers_provided(self):
        """
        Test that providing tickers DOES call market data API.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,
            search_topic="",
            target_tickers=["AAPL", "TSLA"],
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Market snapshot SHOULD have been called with tickers
        agent.market.snapshot.assert_called_once_with(["AAPL", "TSLA"])
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_skips_macro_when_flag_is_false(self):
        """
        Test that fetch_macro=False prevents macro data API call.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,
            search_topic="",
            target_tickers=[],
            fetch_macro=False  # CRITICAL: Should prevent macro call
        )
        
        await agent.execute(directives)
        
        # ASSERT: Macro data should NOT have been called
        agent.market.fetch_macro_data.assert_not_called()
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_returns_empty_payload_when_nothing_requested(self):
        """
        Test that Scout returns empty payload when no external data is needed.
        
        This is the most cost-efficient path.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        agent.market.fetch_macro_data = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,
            search_topic="",
            target_tickers=[],
            fetch_macro=False
        )
        
        payload = await agent.execute(directives)
        
        # ASSERT: Payload should be empty/minimal
        assert payload.source == "scout:directive:empty"
        assert len(payload.signals) == 0
        assert len(payload.market_data) == 0
        assert len(payload.source_urls) == 0
        
        await agent.close()


class TestScoutAPICallCounting:
    """
    Advanced tests to count exact number of API calls.
    
    Ensures no duplicate or unnecessary calls.
    """
    
    @pytest.mark.asyncio
    async def test_scout_makes_exactly_one_search_call(self):
        """
        Test that search is called exactly once, not multiple times.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=True,
            search_topic="test",
            target_tickers=[],
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Exactly 1 call
        assert agent.web_search.search.call_count == 1
        
        await agent.close()
    
    @pytest.mark.asyncio
    async def test_scout_makes_exactly_one_market_call(self):
        """
        Test that market snapshot is called exactly once.
        """
        agent = ScoutAgent()
        
        agent.web_search.search = AsyncMock(return_value=[])
        agent.market.snapshot = AsyncMock(return_value={})
        
        directives = ScoutDirectives(
            should_search=False,
            search_topic="",
            target_tickers=["AAPL"],
            fetch_macro=False
        )
        
        await agent.execute(directives)
        
        # ASSERT: Exactly 1 call
        assert agent.market.snapshot.call_count == 1
        
        await agent.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

