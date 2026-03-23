"""
Unit tests for x.ai Agent Client.

Tests the XAIAgentClient, XAISearchClient, and integration with ScoutAgent.
Uses mocking to avoid actual API calls.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from vestry.agents.scout.models import SearchResult


class TestXAIAgentClient:
    """Tests for XAIAgentClient class."""

    @pytest.fixture
    def mock_xai_sdk(self):
        """Mock the xai-sdk module."""
        with patch.dict("sys.modules", {"xai_sdk": MagicMock()}):
            yield

    @pytest.fixture
    def agent_client(self, mock_xai_sdk):
        """Create XAIAgentClient with mocked SDK."""
        from vestry.infrastructure.clients.xai_agent import XAIAgentClient

        with patch.object(
            XAIAgentClient, "client", new_callable=lambda: property(lambda self: MagicMock())
        ):
            client = XAIAgentClient(api_key="test-key", model="grok-4.20-0309-non-reasoning")
            return client

    @pytest.mark.asyncio
    async def test_search_with_agent_returns_result(self):
        """Test search_with_agent returns XAISearchResult."""
        from vestry.infrastructure.clients.xai_agent import (
            XAIAgentClient,
            XAISearchResult,
        )

        # Create mock response
        mock_response = MagicMock()
        mock_response.citations = ["https://example.com/1", "https://example.com/2"]
        mock_response.usage = MagicMock(
            prompt_tokens=100,
            completion_tokens=200,
            reasoning_tokens=50,
            cached_prompt_text_tokens=10,
        )

        mock_chunk = MagicMock()
        mock_chunk.content = "Test search result content"
        mock_chunk.tool_calls = []

        # Mock the stream method to return iterable
        mock_chat = MagicMock()
        mock_chat.stream.return_value = [(mock_response, mock_chunk)]
        mock_chat.append = MagicMock()

        # Mock client.chat.create
        mock_client = MagicMock()
        mock_client.chat.create.return_value = mock_chat

        with patch(
            "vestry.infrastructure.clients.xai_agent.XAIAgentClient.client",
            new_callable=lambda: property(lambda self: mock_client),
        ):
            # Mock the xai_sdk imports
            with patch.dict(
                "sys.modules",
                {
                    "xai_sdk": MagicMock(),
                    "xai_sdk.chat": MagicMock(user=MagicMock(return_value="user_msg")),
                    "xai_sdk.tools": MagicMock(
                        web_search=MagicMock(return_value="web_search_tool")
                    ),
                },
            ):
                client = XAIAgentClient(api_key="test-key")
                client._client = mock_client

                result = await client.search_with_agent(
                    query="test query",
                    max_turns=3,
                    enable_citations=True,
                )

                assert isinstance(result, XAISearchResult)
                assert result.content == "Test search result content"
                assert len(result.citations) == 2
                assert result.usage["prompt_tokens"] == 100

    @pytest.mark.asyncio
    async def test_search_with_agent_no_api_key(self):
        """Test search_with_agent handles missing API key gracefully."""
        from vestry.infrastructure.clients.xai_agent import XAIAgentClient

        # Create client with explicit None API key (bypasses env var lookup)
        with patch.dict(
            "sys.modules",
            {
                "xai_sdk": MagicMock(),
            },
        ):
            with patch.dict("os.environ", {"XAI_API_KEY": ""}, clear=False):
                with patch("vestry.infrastructure.clients.xai_agent.settings") as mock_settings:
                    mock_settings.xai_api_key = None
                    # Pass explicit empty string to override env var fallback
                    client = XAIAgentClient(api_key="")

                    # Client should have empty string (which is falsy like None)
                    assert not client.api_key


class TestXAISearchClient:
    """Tests for XAISearchClient class."""

    @pytest.mark.asyncio
    async def test_search_maps_to_search_result(self):
        """Test that XAISearchClient maps x.ai results to SearchResult format."""
        from vestry.agents.scout.sources import XAISearchClient
        from vestry.infrastructure.clients.xai_agent import XAISearchResult

        # Mock the agent
        mock_agent = AsyncMock()
        mock_agent.search_with_agent.return_value = XAISearchResult(
            content="Bitcoin price is $50,000",
            citations=["https://crypto.com/btc", "https://coinbase.com/btc"],
            tool_calls=[],
            usage={"completion_tokens": 100},
        )

        with patch("vestry.config.settings") as mock_settings:
            mock_settings.xai_api_key = "test-key"
            mock_settings.xai_inline_citations_enabled = True

            client = XAISearchClient()
            client._agent = mock_agent

            results = await client.search(
                queries=["Bitcoin price"],
                depth="basic",
            )

            assert len(results) == 2
            assert all(isinstance(r, SearchResult) for r in results)
            assert results[0].url == "https://crypto.com/btc"
            assert results[0].source == "xai_web_search"
            assert results[0].score == 1.0
            assert results[1].score == 0.9  # Decreasing by 0.1

    @pytest.mark.asyncio
    async def test_search_returns_empty_when_no_api_key(self):
        """Test that search returns empty list when API key is not configured."""
        from vestry.agents.scout.sources import XAISearchClient

        with patch("vestry.config.settings") as mock_settings:
            mock_settings.xai_api_key = None

            client = XAISearchClient()
            results = await client.search(queries=["test"])

            assert results == []

    @pytest.mark.asyncio
    async def test_search_creates_single_result_when_no_citations(self):
        """Test that search creates a single result when no citations are returned."""
        from vestry.agents.scout.sources import XAISearchClient
        from vestry.infrastructure.clients.xai_agent import XAISearchResult

        mock_agent = AsyncMock()
        mock_agent.search_with_agent.return_value = XAISearchResult(
            content="Analysis without citations",
            citations=[],
            tool_calls=[],
            usage={},
        )

        with patch("vestry.config.settings") as mock_settings:
            mock_settings.xai_api_key = "test-key"
            mock_settings.xai_inline_citations_enabled = True

            client = XAISearchClient()
            client._agent = mock_agent

            results = await client.search(queries=["test"])

            assert len(results) == 1
            assert results[0].title == "x.ai Agent Summary"
            assert results[0].content == "Analysis without citations"


class TestScoutAgentWithXAI:
    """Tests for ScoutAgent x.ai integration."""

    @pytest.mark.asyncio
    async def test_scout_uses_xai_when_enabled(self):
        """Test that ScoutAgent uses x.ai client when xai_search_enabled is True."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.sources import XAISearchClient

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.xai_search_enabled = True
            mock_settings.xai_api_key = "test-key"

            agent = ScoutAgent()

            # web_search should be XAISearchClient
            assert isinstance(agent.web_search, XAISearchClient)

    @pytest.mark.asyncio
    async def test_scout_uses_ddg_when_xai_not_configured(self):
        """Test that ScoutAgent uses DuckDuckGo client when x.ai is not configured."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.sources import DuckDuckGoSearchClient

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.xai_api_key = None

            agent = ScoutAgent()

            # web_search should be DuckDuckGoSearchClient
            assert isinstance(agent.web_search, DuckDuckGoSearchClient)

    @pytest.mark.asyncio
    async def test_scout_accepts_injected_search_client(self):
        """Test that ScoutAgent uses injected search client."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.models import SearchResult

        # Create mock search client
        mock_client = AsyncMock()
        mock_client.search.return_value = [
            SearchResult(
                title="Test",
                url="https://test.com",
                content="Test content",
                source="mock",
            )
        ]

        agent = ScoutAgent(search_client=mock_client)

        # web_search should be the injected mock
        assert agent.web_search == mock_client


class TestAgentResult:
    """Tests for AgentResult data class."""

    def test_agent_result_creation(self):
        """Test AgentResult can be created with all fields."""
        from vestry.infrastructure.clients.xai_agent import AgentResult, XAIToolCall

        result = AgentResult(
            content="Test content",
            citations=["https://example.com"],
            inline_citations=[{"id": "1", "url": "https://example.com"}],
            tool_calls=[
                XAIToolCall(id="1", function_name="web_search", arguments="{}")
            ],
            usage={"prompt_tokens": 100, "completion_tokens": 200},
            turns_used=2,
            metadata={"web_search_calls": 1},
        )

        assert result.content == "Test content"
        assert len(result.citations) == 1
        assert result.turns_used == 2
        assert result.metadata["web_search_calls"] == 1


class TestAgentProgress:
    """Tests for AgentProgress data class."""

    def test_agent_progress_creation(self):
        """Test AgentProgress can be created for progress tracking."""
        from vestry.infrastructure.clients.xai_agent import AgentProgress, XAIToolCall

        progress = AgentProgress(
            turn=2,
            tool_calls=[XAIToolCall(id="1", function_name="web_search", arguments="{}")],
            reasoning_tokens=50,
            is_final=False,
            content="",
        )

        assert progress.turn == 2
        assert len(progress.tool_calls) == 1
        assert progress.reasoning_tokens == 50
        assert not progress.is_final


class TestFallbackChain:
    """Tests for search fallback chain."""

    @pytest.mark.asyncio
    async def test_fallback_to_ddg_on_xai_failure(self):
        """Test that ScoutAgent falls back to DuckDuckGo when x.ai fails."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.models import SearchResult
        from vestry.agents.scout.sources import DuckDuckGoSearchClient, XAISearchClient

        # Mock x.ai to fail
        mock_xai = AsyncMock()
        mock_xai.search.side_effect = Exception("x.ai API error")
        mock_xai.close = AsyncMock()

        # Mock DuckDuckGo to succeed
        mock_ddg = AsyncMock()
        mock_ddg.search.return_value = [
            SearchResult(
                title="DuckDuckGo Result",
                url="https://duckduckgo.com/result",
                content="Fallback content",
                source="duckduckgo",
            )
        ]
        mock_ddg.close = AsyncMock()

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.xai_api_key = "test-key"

            agent = ScoutAgent()
            agent._xai_client = mock_xai
            agent._ddg_client = mock_ddg

            # Call _timed_search directly
            results = await agent._timed_search("test query")

            # Should have fallen back to DuckDuckGo
            assert len(results) == 1
            assert results[0].source == "duckduckgo"

    @pytest.mark.asyncio
    async def test_xai_empty_triggers_fallback(self):
        """Test that empty x.ai results trigger DuckDuckGo fallback."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.models import SearchResult
        from vestry.agents.scout.sources import DuckDuckGoSearchClient, XAISearchClient

        # Mock x.ai to return empty
        mock_xai = AsyncMock()
        mock_xai.search.return_value = []
        mock_xai.close = AsyncMock()

        # Mock DuckDuckGo to succeed
        mock_ddg = AsyncMock()
        mock_ddg.search.return_value = [
            SearchResult(
                title="DuckDuckGo Result",
                url="https://duckduckgo.com/result",
                content="Fallback content",
                source="duckduckgo",
            )
        ]
        mock_ddg.close = AsyncMock()

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.xai_api_key = "test-key"

            agent = ScoutAgent()
            agent._xai_client = mock_xai
            agent._ddg_client = mock_ddg

            # Call _timed_search directly
            results = await agent._timed_search("test query")

            # Should have fallen back to DuckDuckGo
            assert len(results) == 1
            assert results[0].source == "duckduckgo"

