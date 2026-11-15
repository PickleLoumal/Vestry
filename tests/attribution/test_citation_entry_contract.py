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
        "numeric": cells[0]["value_marker"],
        "literal": cells[2]["value_marker"],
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
        raw_markdown=f"{cells[2]['value_marker']} costs {cells[0]['value_marker']}.",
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
            f"A: {cells[0]['value_marker']}. B: {cells[1]['value_marker']}. "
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
