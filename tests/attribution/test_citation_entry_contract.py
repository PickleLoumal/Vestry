"""One provenance entry per authored operation, independent of layout."""

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    CanonicalLiteral,
    CanonicalQuantity,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.references import model_evidence_cell
from vestry.attribution.run import AttributionRun


@pytest.fixture
def sources():
    run = AttributionRun.open(run_id="entry-contract", session_id="synthetic-session")
    run.ingest_tool_result(
        call_id="source-call",
        tool_name="mixed_source",
        drafts=(
            *(
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label=scope,
                    display_value="100 HKD",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("100"),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                        entity_scope=scope,
                    ),
                    source_revision="revision-1",
                    locator=scope,
                )
                for scope in ("account-a", "account-b")
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Merchant",
                display_value="Railway",
                literal=CanonicalLiteral(
                    datatype="string",
                    lexical_value="Railway",
                    semantic_key=LiteralSemanticKey(
                        field_id="merchant", entity_id="transaction-a"
                    ),
                ),
                source_revision="revision-1",
                locator="merchant",
            ),
            EvidenceDraft(
                source="web",
                kind="quote",
                label="Service announcement",
                display_value="The service is available.",
                source_revision="revision-1",
                locator="announcement",
                metadata={"url": "https://example.com/announcement"},
            ),
        ),
    )
    snapshot = run.freeze()
    return snapshot, [
        model_evidence_cell(f"v{index}", item.model_dump(mode="json"))
        for index, item in enumerate(snapshot.evidence, 1)
    ]


def _nodes(value):
    if isinstance(value, dict):
        if "node_id" in value:
            yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


@pytest.mark.parametrize(
    "layout", ["{}", "## {}", "- {}", "> {}", "| Source |\n| --- |\n| {} |"]
)
@pytest.mark.parametrize("operation", ["numeric", "literal", "citation"])
def test_provenance_entry_policy_is_shared_by_layout_and_visibility(
    sources, layout, operation
):
    snapshot, cells = sources
    content = {
        "numeric": cells[0]["answer_token"],
        "literal": cells[2]["answer_token"],
        "citation": "Available." + cells[3]["citation_marker"],
    }[operation]
    documents = []
    for visibility in ("transient", "user"):
        answer = AnswerAttributor.compile(
            raw_markdown=layout.format(content),
            evidence=snapshot,
            visibility=visibility,
        )
        nodes = list(_nodes(answer.document.model_dump(mode="json")))
        assert sum(node["type"] == "terminal_citation" for node in nodes) == (
            operation != "numeric"
        )
        assert sum(node["type"] == "evidence_value" for node in nodes) == (
            operation == "numeric"
        )
        assert len(answer.attribution.edges) == 1
        assert GuardianAgent().validate(answer).is_valid
        assert AttributedAnswer.model_validate_json(answer.model_dump_json()) == answer
        documents.append(answer.document.model_dump(exclude={"visibility", "digest"}))
    assert documents[0] == documents[1]


def test_mixed_numeric_and_literal_has_one_terminal_entry_without_duplicate_values(
    sources,
):
    snapshot, cells = sources
    answer = AnswerAttributor.compile(
        raw_markdown=f"{cells[2]['answer_token']} costs {cells[0]['answer_token']}.",
        evidence=snapshot,
    )
    nodes = list(_nodes(answer.document.model_dump(mode="json")))
    assert answer.document.plain_text == "Railway costs 100 HKD."
    assert sum(node["type"] == "terminal_citation" for node in nodes) == 1
    assert sum(node["type"] == "evidence_value" for node in nodes) == 1
    assert {
        binding.evidence_id
        for edge in answer.attribution.edges
        for binding in edge.bindings
    } == {snapshot.evidence[0].evidence_id, snapshot.evidence[2].evidence_id}


def test_equal_numbers_keep_distinct_scopes_and_explicit_claims_keep_separate_entries(
    sources,
):
    snapshot, cells = sources
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"A: {cells[0]['answer_token']}. B: {cells[1]['answer_token']}. "
            "Available.[cite:v4,v4] Available again.[cite:v4] "
            "[Visit source](https://example.com/announcement)"
        ),
        evidence=snapshot,
    )
    nodes = list(_nodes(answer.document.model_dump(mode="json")))
    values = [node for node in nodes if node["type"] == "evidence_value"]
    assert {node["evidence_id"] for node in values} == {
        snapshot.evidence[0].evidence_id,
        snapshot.evidence[1].evidence_id,
    }
    assert answer.document.plain_text.count("100 HKD") == 2
    assert len(answer.attribution.citation_groups) == 2
    edge_index = {edge.edge_id: edge for edge in answer.attribution.edges}
    for group in answer.attribution.citation_groups:
        assert len(group.claim_ids) == len(group.edge_ids) == 1
        assert len(edge_index[group.edge_ids[0]].bindings) == 1
    links = [node for node in nodes if node["type"] == "link"]
    assert len(links) == 1
    assert links[0]["href"] == "https://example.com/announcement"


def test_table_citations_cannot_cross_cell_boundaries(sources):
    snapshot, _ = sources
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| First | Second |\n| --- | --- |\n"
            "| Available.[cite:v4] | Available again.[cite:v4] |"
        ),
        evidence=snapshot,
    )
    first, second = answer.attribution.sentence_spans
    graph = answer.attribution.model_copy(
        update={
            "sentence_spans": (
                first.model_copy(update={"end": second.end}),
                second,
            )
        }
    )
    malformed = answer.model_copy(update={"attribution": graph})
    report = GuardianAgent().validate(malformed)
    assert not report.is_valid
    assert "SENTENCE_CONTAINER_MISMATCH" in {issue.code for issue in report.issues}


@pytest.mark.parametrize("suffix", ["{link}", "[cite:v1]", "{link}[cite:v1]"])
def test_web_source_suffix_binds_the_supported_sentence(suffix):
    sentence = "合租和租期都会影响可扣除金额。"
    url = "https://www.ird.gov.hk/eng/tax/drd.htm"
    link = f"[住宅租金扣除规则]({url})"
    run = AttributionRun.open(run_id="rent", session_id="session")
    run.ingest_tool_result(
        call_id="read",
        tool_name="web_search",
        drafts=[
            EvidenceDraft(
                source="web",
                kind="observation",
                label="Domestic rents",
                display_value="Eligibility depends on the tenancy.",
                source_revision="1",
                locator="sources.0.content",
                metadata={"url": url},
            )
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown=sentence + " " + suffix.format(link=link), evidence=run.freeze()
    )
    assert [s.quote for s in answer.attribution.sentence_spans] == [sentence]
    assert [n.type for n in answer.document.blocks[0].inlines if n.type != "text"] == [
        "terminal_citation"
    ]
    assert GuardianAgent().validate(answer).is_valid


@pytest.mark.parametrize(
    "markdown",
    [
        "下载[表格](https://example.com/announcement)",
        "先核对资格。\n\n[打开网页](https://example.com/announcement)",
        "合租影响扣除。 [另一个网页](https://example.com/other)",
    ],
)
def test_navigation_links_remain_navigable(sources, markdown):
    snapshot, _ = sources
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=snapshot)
    assert not answer.attribution.citation_groups
    assert any(
        n["type"] == "link" for n in _nodes(answer.document.model_dump(mode="json"))
    )


def test_ambiguous_web_page_requires_a_passage_reference():
    url = "https://example.com/guidance"
    run = AttributionRun.open(run_id="two-passages", session_id="session")
    run.ingest_tool_result(
        call_id="read",
        tool_name="web_search",
        drafts=[
            EvidenceDraft(
                source="web",
                kind="observation",
                label="Guidance",
                display_value=passage,
                source_revision="1",
                locator=str(index),
                metadata={"url": url},
            )
            for index, passage in enumerate(["Rent rules", "Property rates"])
        ],
    )
    snapshot = run.freeze()
    claim = "核对租期。"
    for marker, count in [("", 0), ("[cite:v1]", 1)]:
        answer = AnswerAttributor.compile(
            raw_markdown=f"{claim} [规则]({url}){marker}", evidence=snapshot
        )
        assert len(answer.attribution.edges) == count
        if marker:
            assert answer.attribution.sentence_spans[0].quote == claim
            assert [b.evidence_id for b in answer.attribution.edges[0].bindings] == [
                snapshot.evidence[0].evidence_id
            ]


@pytest.mark.parametrize(
    "source", ["gmail", "messages", "spreadsheet", "mcp", "web", "image"]
)
async def test_passage_reference_survives_draft_review_and_history(source):
    """A readable source has the same authoring contract across tool families."""
    import json
    from unittest.mock import AsyncMock

    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.attribution.tool_evidence import observations_to_evidence
    from vestry.orchestrator.tools.gmail import gmail_evidence
    from vestry.orchestrator.tools.messages import messages_evidence
    from vestry.orchestrator.tools.spreadsheets import spreadsheet_evidence
    from vestry.plugins.platform.adapter import mcp_evidence
    from vestry.runtime.loop.evidence_catalog import format_evidence_catalog
    from vestry.runtime.loop.source_evidence import (
        TurnEvidenceReview,
        capture_image_citation,
        native_search_evidence_sources,
    )
    from vestry.runtime.transcript_items import model_visible_answer_text

    run = AttributionRun.open(run_id="capture", session_id="session")
    passage = "Meeting at the north gate."
    if source == "image":
        await capture_image_citation(
            {
                "sourceId": "attachment:gate",
                "sha256": "a" * 64,
                "name": "gate.png",
                "byteLength": 32,
                "mediaType": "image/png",
            },
            run=run,
            user_id="reader",
            ledger_id=None,
            snapshot_sink=AsyncMock(
                return_value=ToolResultProofPersistenceResult(
                    status="available", attempts=1
                )
            ),
            publish=lambda *_: None,
        )
    else:
        if source == "web":
            (receipt,) = native_search_evidence_sources(
                (
                    {
                        "type": "web_search_call",
                        "run_id": "capture",
                        "item_id": "search",
                        "status": "completed",
                        "action": {
                            "sources": [
                                {
                                    "url": "https://example.org/gate",
                                    "title": "Gate",
                                    "snippet": passage,
                                }
                            ]
                        },
                    },
                ),
                run_id="capture",
            )
            drafts = receipt.drafts
        else:
            extract, payload = {
                "gmail": (gmail_evidence, {"messages": [{"snippet": passage}]}),
                "messages": (messages_evidence, {"messages": [{"body": passage}]}),
                "mcp": (
                    mcp_evidence,
                    {
                        "content": [{"type": "text", "text": passage}],
                        "package_id": "notes",
                        "capability_id": "read",
                        "source_revision": "revision",
                        "source_label": "Note",
                    },
                ),
                "spreadsheet": (
                    spreadsheet_evidence,
                    {
                        "name": "plan.xlsx",
                        "source_id": "sheet",
                        "source_sha256": "a" * 64,
                        "cells": [
                            {
                                "value": passage,
                                "sheet": "Plan",
                                "address": "A1",
                                "formula": None,
                                "number_format": "General",
                                "value_origin": "stored",
                            }
                        ],
                    },
                ),
            }[source]
            drafts = observations_to_evidence(
                extract(payload), source_revision="revision"
            )
        run.ingest_tool_result(call_id="read", tool_name=source, drafts=drafts)

    (item,) = run.freeze().evidence
    model_cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    marker = model_cell["citation_marker"]
    assert marker in format_evidence_catalog(run.freeze())
    review = TurnEvidenceReview(run, "reader", None, AsyncMock())
    review_result = await review.review(
        "The meeting location is recorded. 【v1†L22-L26】", {}, allow_revision=True
    )
    assert review_result.action == "revise"
    feedback = json.loads(review_result.feedback)
    assert "MALFORMED_ATTRIBUTION_MARKER" in {
        issue["code"] for issue in feedback["issues"]
    }
    assert [cell["citation_marker"] for cell in feedback["evidence"]] == [marker]
    corrected = "The meeting location is recorded. " + marker
    decision = await review.review(corrected, {}, allow_revision=True)
    assert decision.action == "finalize"
    answer = AnswerAttributor.compile(raw_markdown=corrected, evidence=run.freeze())
    assert {b.evidence_id for e in answer.attribution.edges for b in e.bindings} == {
        item.evidence_id
    }
    replay = model_visible_answer_text(
        answer.document,
        answer.attribution,
        evidence_references={item.evidence_id: "v7"},
    )
    assert "[cite:v7]" in replay
