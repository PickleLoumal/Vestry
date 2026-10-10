from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest

from vestry.infrastructure.clients import deepseek_web_search as module
from vestry.infrastructure.clients.deepseek_web_search import (
    DeepSeekWebSearchClient,
    DeepSeekWebSearchError,
    parse_deepseek_web_search_response,
)
from vestry.orchestrator.tool_contract import NativeToolAdapter
from vestry.orchestrator.tools_web import make_web_search_tool_def


def _provider_payload() -> dict[str, object]:
    return {
        "id": "msg_1",
        "content": [
            {
                "type": "web_search_tool_result",
                "content": [
                    {
                        "type": "web_search_result",
                        "title": "Norway fare guide",
                        "url": "https://example.com/norway",
                        "page_age": "2026-08-20",
                    }
                ],
            },
            {
                "type": "text",
                "text": "Search complete.",
                "citations": [
                    {
                        "url": "https://example.com/norway",
                        "cited_text": "Return fares are shown for December.",
                    }
                ],
            },
        ],
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


def test_parse_official_web_search_result_blocks() -> None:
    result = parse_deepseek_web_search_response(_provider_payload(), max_results=10)

    assert result == {
        "sources": [
            {
                "title": "Norway fare guide",
                "url": "https://example.com/norway",
                "published_at": "2026-08-20",
                "source": "example.com",
                "snippet": "Return fares are shown for December.",
            }
        ],
        "truncated": False,
    }


def test_parse_rejects_prose_without_structured_results() -> None:
    with pytest.raises(DeepSeekWebSearchError, match="web_search_tool_result"):
        parse_deepseek_web_search_response(
            {"content": [{"type": "text", "text": "A result without evidence"}]},
            max_results=10,
        )


def test_empty_search_is_not_a_transport_failure() -> None:
    result = parse_deepseek_web_search_response(
        {"content": [{"type": "web_search_tool_result", "content": []}]},
        max_results=10,
    )
    tool = make_web_search_tool_def(SimpleNamespace())
    payload = tool.results.validate_output({"query": "no matching pages", **result})
    assert payload["sources"] == []
    assert tool.evidence.is_empty_result(payload)


def test_search_does_not_return_provider_authored_answer() -> None:
    result = parse_deepseek_web_search_response(_provider_payload(), max_results=10)
    assert "content" not in result
    assert result["sources"][0]["snippet"] == "Return fares are shown for December."


def test_malformed_search_is_not_an_empty_success() -> None:
    with pytest.raises(DeepSeekWebSearchError):
        parse_deepseek_web_search_response(
            {
                "content": [
                    {"type": "web_search_tool_result", "content": [{"type": "unknown"}]}
                ]
            },
            max_results=10,
        )


@pytest.mark.asyncio
async def test_client_uses_official_anthropic_web_search_contract(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def transport(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=_provider_payload(), request=request)

    async def start_attempt(**_kwargs):
        return SimpleNamespace(
            fallback_provider_request_id="vestry-attempt:test",
            request_started_at=datetime.now(UTC),
        )

    async def record_usage(**_kwargs):
        return None

    monkeypatch.setattr(module, "start_provider_usage_attempt", start_attempt)
    monkeypatch.setattr(module, "record_ai_usage", record_usage)
    http = httpx.AsyncClient(transport=httpx.MockTransport(transport))
    client = DeepSeekWebSearchClient(api_key="test", http=http)

    result = await client.search("Hong Kong to Norway flights")
    await http.aclose()

    assert captured["url"] == "https://api.deepseek.com/anthropic/v1/messages"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["tools"] == [
        {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}
    ]
    assert result["sources"][0]["title"] == "Norway fare guide"


def test_web_search_is_custom_and_native_registry_no_longer_owns_it() -> None:
    class FakeClient:
        async def search(self, query: str, *, max_results: int = 10):
            del max_results
            return {"query": query, "sources": [], "truncated": False}

    tool = make_web_search_tool_def(FakeClient())

    assert not isinstance(tool.handler, NativeToolAdapter)
    assert tool.catalog.namespace == "web"

    observations = tool.evidence.extractors[0](
        {
            "query": "Hong Kong to Norway flights",
            "sources": _provider_payload()["content"][0]["content"],
        }
    )
    assert observations[0].source == "web"
    assert observations[0].url == "https://example.com/norway"
    assert observations[0].locator == "sources.0.title"


def test_source_retains_each_distinct_cited_excerpt():
    payload = _provider_payload()
    payload["content"].append(
        {
            "type": "text",
            "text": "A second provider summary.",
            "citations": [
                {
                    "url": "https://example.com/norway",
                    "cited_text": "A second source excerpt.",
                },
                {
                    "url": "https://example.com/norway",
                    "cited_text": "A second source excerpt.",
                },
            ],
        }
    )
    result = parse_deepseek_web_search_response(payload, max_results=10)
    snippet = result["sources"][0]["snippet"]
    assert snippet.count("A second source excerpt.") == 1
    original = parse_deepseek_web_search_response(_provider_payload(), max_results=10)
    assert original["sources"][0]["snippet"] in snippet


def test_web_source_title_survives_attribution_materialization() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools_web import _web_search_evidence

    observations = _web_search_evidence(
        {
            "query": "Norway",
            "sources": [
                {
                    "title": "Norway fare guide",
                    "url": "https://example.com/norway",
                    "snippet": "Flight information",
                },
                {
                    "title": "Norway rail guide",
                    "url": "https://example.com/rail",
                    "snippet": "Train information",
                },
            ],
        }
    )
    run = AttributionRun(run_id="source-title", session_id="source-title")
    run.ingest_tool_result(
        call_id="search",
        tool_name="web_search",
        drafts=observations_to_evidence(observations, source_revision="search-result"),
    )
    assert [source.title for source in run.freeze().sources] == [
        "Norway fare guide",
        "Norway rail guide",
    ]


@pytest.mark.parametrize("source_count", [10, 11])
def test_search_truncation_survives_model_projection(source_count: int) -> None:
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    payload = _provider_payload()
    first_source = payload["content"][0]["content"][0]
    payload["content"][0]["content"] = [
        {**first_source, "url": f"https://example.com/source/{index}"}
        for index in range(source_count)
    ]
    parsed = {
        "query": "Travel options",
        **parse_deepseek_web_search_response(payload, max_results=10),
    }
    tool = make_web_search_tool_def(SimpleNamespace())
    validated = tool.results.validate_output(parsed)
    projected = project_tool_model_output(validated, tool)

    assert len(validated["sources"]) == 10
    assert projected["truncated"] is (source_count > 10)
    assert "sources" not in projected
    assert "content" not in projected
