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
        "results": [
            {
                "title": "Norway fare guide",
                "url": "https://example.com/norway",
                "date": "2026-08-20",
                "snippet": "Return fares are shown for December.",
            }
        ]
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
                "summary": None,
                "content": None,
                "content_truncated": False,
            }
        ],
        "truncated": False,
    }


def test_partial_search_keeps_usable_sources_and_uses_url_for_missing_title():
    result = parse_deepseek_web_search_response(
        {
            "results": [
                {"url": "https://example.com/untitled", "snippet": "Source text"},
                {"title": "No URL"},
                {"url": "https://[invalid"},
                {"url": "javascript:alert(1)", "title": "Invalid"},
                {"url": "https://user:secret@example.com", "title": "Credentials"},
                None,
                _provider_payload()["results"][0],
            ]
        },
        max_results=10,
    )
    assert len(result["sources"]) == 2
    assert result["sources"][0]["title"] == "https://example.com/untitled"
    assert result["sources"][0]["snippet"] == "Source text"
    assert result["truncated"] is True


def test_all_invalid_sources_are_not_reported_as_a_genuine_empty_search():
    with pytest.raises(DeepSeekWebSearchError, match="no usable source URLs"):
        parse_deepseek_web_search_response(
            {"results": [{"title": "Missing URL"}]}, max_results=10
        )


def test_parse_rejects_prose_without_structured_results() -> None:
    with pytest.raises(DeepSeekWebSearchError, match="results array"):
        parse_deepseek_web_search_response(
            {"content": [{"type": "text", "text": "A result without evidence"}]},
            max_results=10,
        )


def test_empty_search_is_not_a_transport_failure() -> None:
    result = parse_deepseek_web_search_response(
        {"results": []},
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
async def test_client_uses_direct_search_contract(monkeypatch) -> None:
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

    assert captured["url"] == "https://api.deepseek.com/v1/tools/search"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body == {
        "query": "Hong Kong to Norway flights",
        "count": 10,
        "need_content": True,
    }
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
            "sources": _provider_payload()["results"],
        }
    )
    assert observations[0].source == "web"
    assert observations[0].url == "https://example.com/norway"
    assert observations[0].locator == "sources.0.snippet"


def test_search_preserves_page_content_and_summary():
    payload = _provider_payload()
    payload["results"][0].update(content="Original page", summary="Search summary")
    result = parse_deepseek_web_search_response(payload, max_results=10)
    assert result["sources"][0]["content"] == "Original page"
    assert result["sources"][0]["summary"] == "Search summary"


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
    first_source = payload["results"][0]
    payload["results"] = [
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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,nonempty", [("search", True), ("search", False), ("fetch", True)]
)
async def test_direct_tools_meter_requests_and_preserve_citations(
    monkeypatch, operation, nonempty
):
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import AttributedAnswer
    from vestry.attribution.run import AttributionRun
    from vestry.infrastructure.ai_usage import NormalizedAiUsage, _resolve_cost
    from vestry.infrastructure.clients import web_fetch
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools_web import make_web_fetch_tool_def

    recorded = []

    async def start(**kwargs):
        assert kwargs["model"] == f"deepseek-web-{operation}"
        return SimpleNamespace(fallback_provider_request_id="request-test")

    async def record(**kwargs):
        recorded.append(kwargs)

    async def public(_url):
        return ["93.184.216.34"]

    async def transport(request):
        assert request.headers["authorization"] == "Bearer test"
        assert str(request.url).endswith(f"/v1/tools/{operation}")
        if operation == "fetch":
            return httpx.Response(
                200, json={"title": "Norway guide", "content": "Original page evidence"}
            )
        payload = _provider_payload() if nonempty else {"results": []}
        if nonempty:
            payload["results"][0]["content"] = "Original page evidence"
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(module, "start_provider_usage_attempt", start)
    monkeypatch.setattr(module, "record_ai_usage", record)
    monkeypatch.setattr(web_fetch, "_public_addresses", public)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as http:
        client = DeepSeekWebSearchClient(api_key="test", http=http)
        tool = (
            make_web_search_tool_def(client)
            if operation == "search"
            else make_web_fetch_tool_def(client)
        )
        snapshot = compile_tool_execution_snapshot(ToolRegistry((tool,)))
        run = AttributionRun.open(run_id="web-citations", session_id="web-session")
        handler = build_runtime_tool_handlers(
            custom_tool_handlers=dict(snapshot.handlers),
            attribution_run=run,
            tool_defs=snapshot.tool_defs,
        )[f"web_{operation}"]
        arguments = (
            {"query": "Norway"}
            if operation == "search"
            else {"url": "https://example.com/norway"}
        )
        await handler(arguments, call_id="web-call")
    assert recorded[0]["usage"] == {"billable_requests": int(nonempty)}
    assert recorded[0]["strict_credit_receipt"] is True
    ticks, source = _resolve_cost(
        provider="deepseek",
        model=f"deepseek-web-{operation}",
        raw_usage=recorded[0]["usage"],
        normalized=NormalizedAiUsage(),
        explicit_cost_usd_ticks=None,
    )
    assert (ticks, source) == (7_500_000 if nonempty else 0, "estimated")
    if not nonempty:
        assert run.evidence_count == 0
        return
    frozen = run.freeze()
    evidence = frozen.evidence[0]
    assert evidence.display_value == "Original page evidence"
    assert evidence.locator == (
        "sources.0.content" if operation == "search" else "content"
    )
    restored = AttributionRun.from_snapshot(frozen)
    # Alias resolution follows the same evidence snapshot used by live/history answers.
    answer = AnswerAttributor.compile(
        raw_markdown=f"Original page evidence[cite:{frozen.handles[0].alias}]",
        evidence=restored.freeze(),
    )
    replay = AttributedAnswer.model_validate_json(answer.model_dump_json())
    assert replay.attribution.sources[0].uri == "https://example.com/norway"
    assert replay.attribution.evidence[0].display_value == "Original page evidence"
    assert replay.document == answer.document
    assert len(replay.attribution.citation_groups) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [402, 429, 500])
async def test_http_failures_are_not_empty_successes(monkeypatch, status):
    uncertain = []

    async def start(**_kwargs):
        return SimpleNamespace(fallback_provider_request_id="failed-request")

    async def mark(*_args, **kwargs):
        uncertain.append(kwargs)

    async def record(**_kwargs):
        pytest.fail("Failed requests must not create a successful receipt")

    monkeypatch.setattr(module, "start_provider_usage_attempt", start)
    monkeypatch.setattr(module, "mark_provider_usage_attempt_uncertain", mark)
    monkeypatch.setattr(module, "record_ai_usage", record)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                status, json={"error": {"message": "failed"}}
            )
        )
    ) as http:
        with pytest.raises(httpx.HTTPStatusError):
            await DeepSeekWebSearchClient(api_key="test", http=http).search("query")
    assert len(uncertain) == 1


def test_request_pricing_has_durable_version_and_historical_cost():
    from vestry.infrastructure.ai_pricing import (
        historical_cost_join_sql,
        provider_pricing_version,
    )

    for model in ("deepseek-web-search", "deepseek-web-fetch"):
        assert (
            provider_pricing_version(provider="deepseek", model=model)
            == "deepseek-web-request-2026-10-19"
        )
    assert "'deepseek-web-search', 'deepseek-web-fetch'" in historical_cost_join_sql()


def test_search_page_truncation_keeps_the_exact_locator():
    payload = _provider_payload()
    payload["results"][0]["content"] = "a" * 60_001
    parsed = {
        "query": "source",
        **parse_deepseek_web_search_response(payload, max_results=10),
    }
    tool = make_web_search_tool_def(SimpleNamespace())
    validated = tool.results.validate_output(parsed)
    observation = tool.evidence.extractors[0](validated)[0]
    assert validated["truncated"] is True
    assert observation.locator == "sources.0.content"
    assert observation.display_value == "a" * 60_000
    assert observation.metadata["truncated"] is True
