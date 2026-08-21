"""
Unit tests for x.ai Agent Client.

Tests the XAIAgentClient, XAISearchClient, and integration with ScoutAgent.
Uses mocking to avoid actual API calls.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from vestry.agents.scout.models import IntelligencePayload, ScoutIntent, SearchResult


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
            client = XAIAgentClient(api_key="test-key", model="grok-4.3-latest")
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

        with patch("vestry.agents.scout.sources.settings") as mock_settings:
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
            assert results[1].score == 0.99

    @pytest.mark.asyncio
    async def test_search_returns_empty_when_no_api_key(self):
        """Test that search returns empty list when API key is not configured."""
        from vestry.agents.scout.sources import XAISearchClient

        with patch("vestry.agents.scout.sources.settings") as mock_settings:
            mock_settings.xai_api_key = None
            mock_settings.grok_api_key = None

            with patch(
                "vestry.agents.scout.sources.resolve_provider_api_key",
                return_value=None,
            ):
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

        with patch("vestry.agents.scout.sources.settings") as mock_settings:
            mock_settings.xai_api_key = "test-key"
            mock_settings.xai_inline_citations_enabled = True

            client = XAISearchClient()
            client._agent = mock_agent

            results = await client.search(queries=["test"])

            assert len(results) == 1
            assert results[0].title == "x.ai Agent Summary"
            assert results[0].content == "Analysis without citations"


class TestGeminiSearchClient:
    """Tests for Gemini-backed Scout search."""

    @pytest.mark.asyncio
    async def test_search_maps_grounding_sources_to_search_results(self):
        """Test that Gemini grounding sources map to Scout SearchResult rows."""
        from vestry.agents.scout.sources import GeminiSearchClient
        from vestry.infrastructure.clients.responses_types import (
            ResponseAssistantMessageDelta,
            ResponseCompleted,
            ResponseWebSearchActivity,
            ResponseWebSearchSource,
        )

        class FakeGeminiClient:
            async def create(self, **kwargs):
                async def stream():
                    yield ResponseAssistantMessageDelta(
                        item_id="gemini-message-resp-1",
                        phase=None,
                        text="Tokyo costs around HKD 900 daily.",
                        output_index=0,
                    )
                    yield ResponseWebSearchActivity(
                        item_id="gemini_web_search_resp_1",
                        status="completed",
                        sources=(
                            ResponseWebSearchSource(
                                url="https://example.com/tokyo",
                                title="Tokyo Travel Costs",
                            ),
                        ),
                    )
                    yield ResponseCompleted(
                        response_id="resp_1",
                        usage={
                            "input_tokens": 10,
                            "output_tokens": 12,
                            "reasoning_tokens": 0,
                        },
                    )

                return stream()

        client = GeminiSearchClient(client=FakeGeminiClient(), model="gemini-test")

        results = await client.search(["Tokyo travel cost daily budget"])

        assert len(results) == 1
        assert results[0].url == "https://example.com/tokyo"
        assert results[0].title == "Tokyo Travel Costs"
        assert results[0].content == "Tokyo costs around HKD 900 daily."
        assert results[0].source == "gemini_google_search"

    @pytest.mark.asyncio
    async def test_search_returns_empty_when_gemini_has_no_grounding_sources(self):
        """Test that ungrounded Gemini text does not suppress fallback search."""
        from vestry.agents.scout.sources import GeminiSearchClient
        from vestry.infrastructure.clients.responses_types import (
            ResponseCompleted,
            ResponseTextDelta,
        )

        class FakeGeminiClient:
            async def create(self, **kwargs):
                async def stream():
                    yield ResponseTextDelta(text="Ungrounded travel summary.")
                    yield ResponseCompleted(
                        response_id="resp_1",
                        usage={
                            "input_tokens": 10,
                            "output_tokens": 12,
                            "reasoning_tokens": 0,
                        },
                    )

                return stream()

        client = GeminiSearchClient(client=FakeGeminiClient(), model="gemini-test")

        assert await client.search(["Tokyo travel cost daily budget"]) == []


class TestScoutAgentWithXAI:
    """Tests for ScoutAgent x.ai integration."""

    @pytest.mark.asyncio
    async def test_scout_uses_xai_when_enabled(self):
        """Test that ScoutAgent uses x.ai client when xai_search_enabled is True."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.sources import XAISearchClient

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.llm_provider = "xai"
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

        with (
            patch("vestry.agents.scout.agent.settings") as mock_settings,
            patch(
                "vestry.agents.scout.agent.resolve_provider_api_key",
                return_value=None,
            ),
        ):
            mock_settings.llm_provider = "xai"
            mock_settings.xai_api_key = None
            mock_settings.grok_api_key = None
            mock_settings.xai_search_enabled = True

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

    @pytest.mark.asyncio
    async def test_scout_uses_gemini_when_provider_is_gemini_even_with_xai_key(self):
        """Test that LLM_PROVIDER=gemini selects Gemini search before x.ai."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.sources import GeminiSearchClient

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.llm_provider = "gemini"
            mock_settings.gemini_api_key = "gemini-key"
            mock_settings.xai_api_key = "xai-key"
            mock_settings.xai_search_enabled = True

            agent = ScoutAgent()

            assert isinstance(agent.web_search, GeminiSearchClient)

    @pytest.mark.asyncio
    async def test_scout_does_not_cross_fallback_from_gemini_to_xai(self):
        """Test that missing Gemini config falls back to DDG, not x.ai."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.scout.sources import DuckDuckGoSearchClient

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.llm_provider = "gemini"
            mock_settings.gemini_api_key = None
            mock_settings.xai_api_key = "xai-key"
            mock_settings.xai_search_enabled = True

            agent = ScoutAgent()

            assert isinstance(agent.web_search, DuckDuckGoSearchClient)

    @pytest.mark.asyncio
    async def test_scout_agentic_mode_does_not_cross_from_gemini_to_xai(self):
        """Test that x.ai agentic mode only activates for the xai provider."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.orchestrator.models import ScoutDirectives

        search_client = AsyncMock()
        search_client.search.return_value = [
            SearchResult(
                title="Grounded result",
                url="https://example.com",
                content="Grounded content",
                source="mock",
            )
        ]
        search_client.close = AsyncMock()

        with patch("vestry.agents.scout.agent.settings") as mock_settings:
            mock_settings.llm_provider = "gemini"
            mock_settings.xai_api_key = "xai-key"
            mock_settings.xai_x_search_enabled = False

            agent = ScoutAgent(search_client=search_client)
            agent.market.snapshot = AsyncMock(return_value={})
            agent.market.fetch_macro_data = AsyncMock(return_value={})
            agent.execute_agentic = AsyncMock()

            await agent.execute(
                ScoutDirectives(
                    should_search=True,
                    search_topic="Tokyo travel costs",
                    use_agentic_mode=True,
                )
            )

            agent.execute_agentic.assert_not_called()
            search_client.search.assert_called_once()

    @pytest.mark.asyncio
    async def test_agentic_failure_falls_back_without_reentry(self):
        """A failed agentic call must make exactly one regular-search fallback."""
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.orchestrator.models import ScoutDirectives

        search_client = AsyncMock()
        search_client.search.return_value = [
            SearchResult(
                title="Fallback result",
                url="https://example.com/fallback",
                content="Grounded fallback content",
                source="mock",
            )
        ]
        search_client.close = AsyncMock()

        xai_client = MagicMock()
        xai_client.execute_agentic = AsyncMock(side_effect=RuntimeError("x.ai failed"))
        xai_client.close = AsyncMock()
        on_event = MagicMock()

        with (
            patch("vestry.agents.scout.agent.settings") as mock_settings,
            patch(
                "vestry.agents.scout.agent.resolve_provider_api_key",
                return_value="test-key",
            ),
            patch(
                "vestry.infrastructure.clients.xai_agent.XAIAgentClient",
                return_value=xai_client,
            ),
        ):
            mock_settings.llm_provider = "xai"
            mock_settings.xai_api_key = "test-key"
            mock_settings.grok_api_key = None
            mock_settings.xai_x_search_enabled = False
            mock_settings.xai_inline_citations_enabled = True

            agent = ScoutAgent(search_client=search_client)
            agent.synthesizer.synthesize = AsyncMock(
                return_value=IntelligencePayload(
                    source="scout:test",
                    timestamp="",
                    query="Tokyo travel costs",
                    intent=ScoutIntent(),
                    summary="Fallback summary",
                    signals=[],
                    source_urls=["https://example.com/fallback"],
                )
            )
            payload = await agent.execute(
                ScoutDirectives(
                    should_search=True,
                    search_topic="Tokyo travel costs",
                    use_agentic_mode=True,
                ),
                on_event=on_event,
            )

        xai_client.execute_agentic.assert_awaited_once()
        xai_client.close.assert_awaited_once()
        search_client.search.assert_awaited_once()
        agent.synthesizer.synthesize.assert_awaited_once()
        assert payload.source == "scout:test"
        on_event.assert_any_call(
            "scout",
            "Searching the web",
            "tools",
            {"search_mode": "web_only"},
        )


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
            mock_settings.llm_provider = "xai"
            mock_settings.xai_api_key = "test-key"
            mock_settings.xai_search_enabled = True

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
            mock_settings.llm_provider = "xai"
            mock_settings.xai_api_key = "test-key"
            mock_settings.xai_search_enabled = True

            agent = ScoutAgent()
            agent._xai_client = mock_xai
            agent._ddg_client = mock_ddg

            # Call _timed_search directly
            results = await agent._timed_search("test query")

            # Should have fallen back to DuckDuckGo
            assert len(results) == 1
            assert results[0].source == "duckduckgo"
