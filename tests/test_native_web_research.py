import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools_web import WEB_SEARCH_TOOL
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import (
    _request_tool_pool_for_turn,
    compile_tool_snapshot_for_turn,
)
from vestry.runtime.loop.source_evidence import (
    native_search_evidence_sources,
    persist_and_ingest_current_turn_evidence,
)
from vestry.runtime.providers.base import ProviderDefaults, ProviderRegistry


@pytest.mark.asyncio
async def test_default_model_selects_the_same_native_search_on_admission_and_resume():
    registry = ProviderRegistry(
        defaults=ProviderDefaults(deepseek_model="deepseek-flash")
    )
    try:
        provider = registry.resolve(provider="deepseek")
        turn = TurnContextSnapshot(
            run_id="r", query="search", provider="deepseek", business_date="2026-12-01"
        )
        request = _request_tool_pool_for_turn(
            provider=provider, turn_context=turn, persisted=None
        )
        assert request.model == "deepseek-flash"
        assert WEB_SEARCH_TOOL.semantics.is_enabled(request)
        assert (
            _request_tool_pool_for_turn(
                provider=provider, turn_context=turn, persisted=request
            )
            == request
        )
    finally:
        await registry.close()


@pytest.mark.parametrize(
    ("provider", "model", "wire"),
    [
        ("openai", "gpt-6.1-sol", [{"type": "web_search"}]),
        ("chatgpt", "gpt-6.1-terra", [{"type": "web_search"}]),
        ("xai", "grok-4.3", [{"type": "web_search"}]),
        ("deepseek", "deepseek-v4-pro", [{"type": "web_search"}]),
        (
            "deepseek",
            "deepseek-flash",
            [{"type": "deepseek_web_search"}, {"type": "deepseek_read_url"}],
        ),
        ("gemini", "gemini-3.5-flash", [{"google_search": {}}]),
        (
            "glm",
            "glm-5.2",
            [
                {
                    "type": "web_search",
                    "web_search": {"enable": True, "search_result": True},
                }
            ],
        ),
        ("qwen", "Qwen3.6-27B", []),
        ("openai", "private-model", []),
    ],
)
def test_search_follows_the_selected_deployment(provider, model, wire):
    base = compile_tool_execution_snapshot(ToolRegistry((WEB_SEARCH_TOOL,)))
    for enabled in (False, True):
        scoped = compile_tool_snapshot_for_turn(
            base,
            request_ctx=ToolPoolRequest(provider=provider, model=model),
            request_metadata={"web_search_enabled": enabled},
        )
        assert scoped.prepared_provider_tools().projection.mutable_declarations() == (
            wire if enabled else []
        )
        assert not scoped.handlers


@pytest.mark.asyncio
async def test_only_committed_searches_from_this_run_can_authorize_a_citation():
    url = "https://www.ird.gov.hk/eng/tax/drd.htm"
    search = {
        "type": "web_search_call",
        "run_id": "rent",
        "response_id": "response-1",
        "item_id": "search-1",
        "status": "completed",
        "action": {
            "type": "search",
            "sources": [
                {
                    "url": url,
                    "title": "Domestic rents",
                    "snippet": "Rent paid under a qualifying tenancy.",
                }
            ],
        },
    }
    sources = native_search_evidence_sources(
        (dict(search, run_id="earlier"), dict(search, status="failed"), search),
        run_id="rent",
    )
    assert len(sources) == 1
    persisted = []

    async def save(snapshot):
        persisted.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    run = AttributionRun.open(run_id="rent", session_id="session")
    await persist_and_ingest_current_turn_evidence(
        attribution_run=run,
        user_id="owner",
        ledger_id=None,
        sources=sources,
        snapshot_sink=save,
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"合租影响扣除。 [租金规则]({url})", evidence=run.freeze()
    )
    assert persisted[0].call_id == "search-1"
    assert answer.attribution.citation_groups
    assert any(
        node.type == "terminal_citation" for node in answer.document.blocks[0].inlines
    )


def test_output_text_annotations_bind_only_to_the_response_that_searched():
    url = "https://example.org/terms"
    search = {
        "type": "web_search_call",
        "run_id": "r",
        "response_id": "resp",
        "item_id": "s",
        "status": "completed",
        "action": {"type": "search"},
    }
    message = {
        "type": "message",
        "role": "assistant",
        "run_id": "r",
        "response_id": "resp",
        "item_id": "m",
        "provider_item": {
            "content": [
                {
                    "type": "output_text",
                    "annotations": [
                        {"type": "url_citation", "url": url, "title": "Terms"}
                    ],
                }
            ]
        },
    }
    assert not native_search_evidence_sources((message,), run_id="r")
    assert not native_search_evidence_sources(
        (search, dict(message, response_id="unrelated")), run_id="r"
    )
    (source,) = native_search_evidence_sources((search, message), run_id="r")
    assert source.drafts[0].metadata["url"] == url
