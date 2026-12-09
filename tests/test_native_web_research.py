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


@pytest.mark.parametrize(
    "lookup",
    [{"exact": "web_search"}, {"namespace": "web"}, {"query": "search current news"}],
)
async def test_discovery_reports_admitted_native_search_without_a_second_grant(lookup):
    from dataclasses import replace
    from vestry.orchestrator.tool_search import CapabilitySearchHandler

    request = ToolPoolRequest(provider="deepseek", model="deepseek-flash")
    handler = CapabilitySearchHandler(ToolRegistry((WEB_SEARCH_TOOL,)), request=request)
    result = await handler(lookup)
    assert [entry["name"] for entry in result["results"]] == ["web_search"]
    assert result["results"][0]["already_available"] is True
    assert result["discovery_grants"] == []
    disabled = handler.for_request(
        replace(request, disabled_tool_names=frozenset({"web_search"}))
    )
    assert (await disabled(lookup))["results"] == []


def test_provider_citations_anchor_the_selected_message_and_keep_shared_sources():
    from vestry.runtime.loop.source_evidence import bind_native_web_citations

    urls = ["https://example.org/one", "https://example.org/two"]
    text = "市场简报。"
    search = {
        "type": "web_search_call",
        "run_id": "r",
        "response_id": "resp",
        "item_id": "s",
        "status": "completed",
        "action": {"type": "search", "sources": [{"url": url} for url in urls]},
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
                    "text": text,
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url": url,
                            "start_index": 0,
                            "end_index": len(text),
                        }
                        for url in urls
                    ],
                }
            ]
        },
    }
    items = (search, message)
    sources = native_search_evidence_sources(items, run_id="r")
    run = AttributionRun.open(run_id="r", session_id="session")
    for source in sources:
        run.ingest_tool_result(
            call_id=source.call_id, tool_name="web_search", drafts=source.drafts
        )
    identity = {"item_id": "m", "response_id": "resp", "provider_item": dict(message["provider_item"], id="m")}
    args = dict(identity=identity, run_id="r", evidence=run.evidence_since(0))
    body = bind_native_web_citations(text, **args)
    assert body.count("[cite:") == 1
    compiled = AnswerAttributor.compile(raw_markdown=body, evidence=run.freeze())
    assert len(compiled.attribution.citation_groups) == 1
    (edge,) = compiled.attribution.edges
    assert {b.evidence_id for b in edge.bindings} == {item.evidence_id for item in run.evidence_since(0)}
    assert edge.support_mode == "joint"
    assert bind_native_web_citations("另一份正文。", **args) == "另一份正文。"
    assert (
        bind_native_web_citations(
            text, **(args | {"identity": dict(identity, item_id="other")})
        )
        == text
    )


def test_opening_search_result_preserves_excerpt_and_deduplicates_display():
    url = "https://example.org/report?utm_source=feed"
    run = AttributionRun.open(run_id="r", session_id="s")
    for event_id, extra in [("search", {"snippet": "Exports rose by 2.37%."}), ("open", {})]:
        (source,) = native_search_evidence_sources(({
            "type": "web_search_call", "run_id": "r", "response_id": event_id,
            "item_id": event_id, "status": "completed",
            "action": {"sources": [{"url": url, "title": "Trade report", **extra}]},
        },), run_id="r")
        run.ingest_tool_result(call_id=event_id, tool_name="web_search", drafts=source.drafts)
    from vestry.attribution.validation import validate_attribution
    compiled = AnswerAttributor.compile(
        raw_markdown="出口增长 2.37%（通讯社，[原文](https://example.org/report)）【0†L16-L17】。",
        evidence=run.freeze(),
    )
    assert len(compiled.attribution.citation_groups) == 1
    assert "†" not in compiled.document.plain_text
    assert "原文" not in compiled.document.plain_text
    assert {i.origin_call_id for i in compiled.attribution.evidence} == {"search"}
    report = validate_attribution(document=compiled.document, attribution=compiled.attribution)
    assert not {i.code for i in report.issues} & {"BARE_QUANTITY", "UNSUPPORTED_WEB_QUANTITY"}


def test_web_proof_preserves_resource_identity_and_rejects_unbacked_quantities():
    from vestry.attribution.verification import check_citation_draft

    run = AttributionRun.open(run_id="r", session_id="s")
    url = "https://example.org/trade?id=1"
    (source,) = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "r", "response_id": "resp",
        "item_id": "search", "status": "completed",
        "action": {"sources": [{"url": url, "snippet": "Exports rose by 2.37%."}]},
    },), run_id="r")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=source.drafts)
    snapshot = run.freeze()
    wrong_number = check_citation_draft("Exports rose by 7.1%. [Source](" + url + ")", snapshot)
    assert wrong_number["issue_counts"].get("UNSUPPORTED_WEB_QUANTITY") == 1
    wrong_url = check_citation_draft(
        "Exports rose by 2.37%（机构，[原文](https://example.org/trade?id=2)）【1†L1-L2】。",
        snapshot,
    )
    assert wrong_url["status"] == "needs_revision"
    assert wrong_url["checked_citation_groups"] == 0
    assert "UNRESOLVED_WEB_CITATION" in wrong_url["issue_counts"]
    assert "UNBOUND_WEB_RESEARCH" in wrong_url["issue_counts"]

    from vestry.runtime.loop_state import CitationRevision

    valid = "Exports rose by 2.37%. [Source](" + url + ")【0†L2-L3】"
    initial = valid + "\n\nExports rose by 9%. 【1†L1-L2】"
    report = check_citation_draft(initial, snapshot)
    revision = CitationRevision(
        draft=initial, ranges=report["edit_ranges"],
        suggested_actions=({"kind": "question", "label": "Trade", "prompt": "More on trade?"},),
    )
    restored = CitationRevision.model_validate_json(revision.model_dump_json())
    assert restored.claims == {"claim_1": "Exports rose by 9%. 【1†L1-L2】"}
    assert restored.suggested_actions == revision.suggested_actions
    assert restored.apply({"claim_1": "Exports rose. [Source](" + url + ")"}) == (
        valid + "\n\nExports rose. [Source](" + url + ")"
    )
    assert restored.apply({"claim_1": "rewrite", "markdown": "new answer"}) == initial


@pytest.mark.asyncio
async def test_evidence_review_loads_citation_contract_once():
    from unittest.mock import AsyncMock

    from vestry.runtime.loop.source_evidence import TurnEvidenceReview

    run = AttributionRun.open(run_id="r", session_id="s")
    url = "https://example.org/trade"
    (source,) = native_search_evidence_sources(
        (
            {
                "run_id": "r",
                "type": "web_search_call",
                "item_id": "search",
                "status": "completed",
                "action": {"sources": [{"url": url, "snippet": "Exports rose."}]},
            },
        ),
        run_id="r",
    )
    run.ingest_tool_result(
        call_id="search", tool_name="web_search", drafts=source.drafts
    )
    reload_skill = AsyncMock(return_value="Cite the source.")
    review = TurnEvidenceReview(run, "owner", None, AsyncMock(), reload_skill)
    draft = f"Exports rose. [Source]({url})"
    for allow_revision in (True, False):
        decision = await review.review(draft, {}, allow_revision=allow_revision)
        assert (decision.action, decision.markdown) == ("finalize", draft)
    reload_skill.assert_awaited_once()


@pytest.mark.parametrize("literal_newlines", [False, True])
def test_structured_native_reference_uses_message_offsets_and_only_admitted_turn_sources(
    literal_newlines,
):
    import json

    from vestry.runtime.loop.source_evidence import bind_native_web_citations

    run = AttributionRun.open(run_id="r", session_id="s")
    url = "https://example.org/trade"
    (source,) = native_search_evidence_sources(
        (
            {
                "type": "web_search_call",
                "run_id": "r",
                "response_id": "resp",
                "item_id": "search",
                "status": "completed",
                "action": {"sources": [{"url": url, "snippet": "Exports rose."}]},
            },
        ),
        run_id="r",
    )
    run.ingest_tool_result(
        call_id="search", tool_name="web_search", drafts=source.drafts
    )
    marker = "[来源：ref_1]"
    markdown = '中文 "标题"\n\nExports rose. ' + marker
    raw = json.dumps(
        {"markdown": markdown, "suggested_actions": []}, ensure_ascii=False
    )
    if literal_newlines:
        raw = raw.replace(r"\n", "\n")
    start = raw.index(marker)
    annotation = {
        "type": "url_citation",
        "url": url,
        "start_index": start,
        "end_index": start + len(marker),
    }
    identity = {
        "item_id": "m",
        "response_id": "resp",
        "provider_item": {
            "id": "m",
            "content": [
                {"type": "output_text", "text": raw, "annotations": [annotation]}
            ],
        },
    }
    args = {"evidence": run.evidence_since(0), "run_id": "r"}
    bound = bind_native_web_citations(markdown, identity=identity, **args)
    assert bound.startswith(markdown[: -len(marker)])
    assert marker not in bound
    assert (
        len(
            AnswerAttributor.compile(
                raw_markdown=bound, evidence=run.freeze()
            ).attribution.citation_groups
        )
        == 1
    )
    assert (
        bind_native_web_citations(
            markdown, identity=dict(identity, response_id="continuation"), **args
        )
        == bound
    )
    assert bind_native_web_citations(markdown, identity=identity, **(args | {"run_id": "different-run"})) == markdown


@pytest.mark.parametrize(("source", "draft", "mismatch"), [
    ("Exports rose by 2.37%.", "Exports fell by 2.37%.", True),
    ("Exports rose by 2.37%.", "Exports **fell by** 2.37%.", True),
    ("Exports rose.", "Exports fell.", True),
    ("出口增长。", "出口下跌。", True),
    ("Exports rose.", "Imports fell.", False),
    ("AAPL -2.37%", "AAPL rose by 2.37%.", True),
    ("AAPL -2.37%", "AAPL fell by 2.37%.", False),
    ("Exports rose by 2.37%, imports fell by 2.37%.", "Exports fell by 2.37%.", True),
    ("出口增长2.37%。", "Exports fell by 2.37%.", True),
    ("Exports rose by 2.37%.", "出口上涨2.37%。", False),
    ("出口增长2.37%，进口下降4.8%。", "出口下降2.37%。", True),
    ("Exports rose by 2.37%.", "Exports rose by 2.37%.", False),
    ("Exports fell by 2.37%.", "Exports dropped by 2.37%.", False),
    ("The unemployment rate fell to 2.37%.", "失业率升至2.37%。", True),
    ("Exports fell by 2.37%.", "Exports did not rise by 2.37%.", False),
])
def test_cited_web_quantity_direction(source, draft, mismatch):
    from vestry.attribution.verification import check_citation_draft
    url = "https://example.org/release"
    run = AttributionRun.open(run_id="r", session_id="s")
    receipt, = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "r", "response_id": "response",
        "item_id": "search", "status": "completed",
        "action": {"sources": [{"url": url, "snippet": source}]},
    },), run_id="r")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=receipt.drafts)
    report = check_citation_draft(f"{draft} [Source]({url})", run.freeze())
    assert ("WEB_DIRECTION_MISMATCH" in report["issue_counts"]) is mismatch


def test_ledger_binding_does_not_cover_retrieved_web_sources():
    from vestry.attribution.anchors import citation_anchor
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.attribution.verification import check_citation_draft

    run = AttributionRun.open(run_id="r", session_id="s")
    ledger, = run.ingest_tool_result(
        call_id="account", tool_name="vql", drafts=[EvidenceDraft(
            source="ledger", kind="observation", label="Account", display_value="Savings",
            source_revision="1", locator="/account",
        )],
    )
    url = "https://example.org/update"
    receipt, = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "r", "item_id": "search", "status": "completed",
        "action": {"sources": [{"url": url, "snippet": "The bank updated its terms."}]},
    },), run_id="r")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=receipt.drafts)
    ledger_sentence = f"The account is Savings{citation_anchor((ledger.model_reference,))}."
    report = check_citation_draft(ledger_sentence, run.freeze())
    assert report["checked_citation_groups"] == 1
    assert report["status"] == "flagged"
    assert report["issue_counts"]["UNBOUND_WEB_RESEARCH"] == 1
    grounded = check_citation_draft(
        ledger_sentence + f" The bank updated its terms. [Notice]({url})", run.freeze()
    )
    assert "UNBOUND_WEB_RESEARCH" not in grounded["issue_counts"]


@pytest.mark.asyncio
async def test_unused_search_does_not_block_a_supported_ledger_answer():
    from unittest.mock import AsyncMock
    from vestry.attribution.anchors import citation_anchor
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.runtime.loop.source_evidence import TurnEvidenceReview

    run = AttributionRun.open(run_id="r", session_id="s")
    handle, = run.ingest_tool_result(call_id="account", tool_name="vql", drafts=[EvidenceDraft(
        source="ledger", kind="observation", label="Account", display_value="Savings",
        source_revision="1", locator="/account",
    )])
    receipt, = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "r", "item_id": "search", "status": "completed",
        "action": {"sources": [{"url": "https://example.org/news", "snippet": "Bank news."}]},
    },), run_id="r")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=receipt.drafts)
    skill = AsyncMock()
    review = TurnEvidenceReview(run, "owner", None, AsyncMock(), skill)
    draft = f"The account is Savings{citation_anchor((handle.model_reference,))}."
    assert (await review.review(draft, {}, allow_revision=True)).action == "finalize"
    skill.assert_awaited_once()
