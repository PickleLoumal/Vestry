"""Typed field markers select exact source text without inventing source proof."""

import json

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    AttributedAnswer,
    CanonicalLiteral,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.posthoc_verification import (
    required_tool_result_proof_refs,
    verify_answer_snapshot,
)
from vestry.attribution.references import (
    model_evidence_cell,
    model_references_in,
    rebind_model_references,
)
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.runtime.loop.evidence_catalog import project_evidence_catalog
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.transcript_items import model_visible_answer_text


def _snapshot(value, datatype="string", *, alternate=None, kind="fact", record=False):
    run = AttributionRun.open(
        run_id="literal-cell-run", session_id="literal-cell-session"
    )
    values = [value] if alternate is None else [value, alternate]
    run.ingest_tool_result(
        call_id="literal-field-call",
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind=kind,
                label="Exact source field",
                display_value=text,
                literal=CanonicalLiteral(
                    lexical_value=text,
                    datatype=datatype,
                    semantic_key=LiteralSemanticKey(
                        field_id="description",
                        entity_id=f"transaction:synthetic-{index}",
                    ),
                ),
                source_revision="synthetic-record-revision",
                locator=f"items.{index}.description",
                metadata={
                    AUTHORING_RECORD_METADATA_KEY: {
                        "schema_id": "test_exact_field_v1",
                        "record_id": f"synthetic-{index}",
                        "field_id": "description",
                        "field_label": "Description",
                        "field_order": 0,
                        "required_field_ids": ["description"],
                    }
                }
                if record
                else {},
            )
            for index, text in enumerate(values)
        ),
    )
    return run.freeze()


def _compile(markdown, snapshot):
    return _compile_answer_for_delivery(
        draft=markdown, snapshot=snapshot, visibility="user"
    )[0]


def _bindings(answer):
    return tuple(
        binding for edge in answer.attribution.edges for binding in edge.bindings
    )


@pytest.mark.parametrize(
    ("datatype", "value"),
    [
        ("string", "Phone 18"),
        ("date", "2026-10-13"),
        ("datetime", "2026-10-13T09:30:00+08:00"),
        ("boolean", "true"),
        ("boolean", "false"),
        ("identifier", "transaction-018"),
    ],
)
def test_typed_literal_cell_selects_one_canonical_field_value(datatype, value):
    snapshot = _snapshot(value, datatype)
    (item,) = snapshot.evidence
    original = item.model_dump(mode="json")
    cell = model_evidence_cell("v1", original)

    assert cell["value_marker"] == value_anchor("v1", value)
    assert cell["citation_marker"] == "[cite:v1]"
    assert cell["ref"] == "v1"
    assert item.model_dump(mode="json") == original
    answer = _compile(cell["value_marker"], snapshot)
    assert answer.document.plain_text == value
    assert answer.attribution.evidence == (item,)
    (binding,) = _bindings(answer)
    assert binding.evidence_id == item.evidence_id
    assert binding.evidence_span_ids == item.source_span_ids
    assert binding.role == "premise"
    assert len(binding.value_mention_ids) == 1


@pytest.mark.parametrize("kind", ["quote", "fact"])
def test_untyped_quote_and_narrative_cells_still_select_source_citations(kind):
    run = AttributionRun.open(
        run_id="narrative-cell", session_id="literal-cell-session"
    )
    text = "The source describes durable consumer demand."
    run.ingest_tool_result(
        call_id="narrative-call",
        tool_name="web",
        drafts=(
            EvidenceDraft(
                source="web",
                kind=kind,
                label="Narrative source",
                display_value=text,
                source_revision="narrative-revision",
                locator="paragraphs.0",
                metadata={"source_quote": text},
            ),
        ),
    )
    snapshot = run.freeze()
    cell = model_evidence_cell("v1", snapshot.evidence[0].model_dump(mode="json"))
    assert cell["value"] == text
    assert cell["citation_marker"] == "[cite:v1]"
    assert "value_marker" not in cell
    answer = _compile(text + cell["citation_marker"], snapshot)
    assert len(_bindings(answer)) == 1
    assert all(binding.role == "context" for binding in _bindings(answer))
    assert all(not binding.value_mention_ids for binding in _bindings(answer))


def test_quote_with_typed_literal_still_uses_a_source_citation():
    snapshot = _snapshot("Phone 18", kind="quote")
    item = snapshot.evidence[0]
    cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    assert cell["value"] == "Phone 18"
    assert cell["citation_marker"] == "[cite:v1]"
    assert "value_marker" not in cell


@pytest.mark.parametrize("layout", ["paragraph", "table"])
@pytest.mark.parametrize(
    "value",
    [
        "Phone [18]",
        r"Phone\Archive\18",
        "Phone | Charger",
        r"📱 [Phone 18] | C:\Archive",
        "Phone *18* **Pro** _model_ `edition`",
        "Phone &amp; &#49; &copy;",
        "Phone [18]\nCharger | spare\\unit",
        "Phone [18]\rCharger | spare\\unit",
        "Phone [18]\r\nCharger | spare\\unit",
    ],
    ids=[
        "brackets",
        "backslashes",
        "pipe",
        "combined-unicode",
        "markdown-label",
        "html-entities",
        "multiline",
        "carriage-return",
        "crlf",
    ],
)
def test_literal_value_roundtrip_preserves_text_and_exact_binding(value, layout):
    snapshot = _snapshot(value)
    (item,) = snapshot.evidence
    original_snapshot = snapshot.model_dump_json()
    cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    marker = cell["value_marker"]
    assert (
        marker == value_anchor("v1", value)
        if "\n" not in value and "\r" not in value
        else marker == value_anchor("v1")
    )
    if "\n" in value or "\r" in value:
        assert cell["value"] == value
    else:
        assert cell["citation_marker"] == "[cite:v1]"
    draft = marker if layout == "paragraph" else f"| Field |\n| --- |\n| {marker} |"
    before = _compile(draft, snapshot)
    expected_plain = value if layout == "paragraph" else "Field\n" + value
    assert before.document.plain_text == expected_plain
    assert not before.attribution.issues
    rendered = model_visible_answer_text(
        before.document,
        before.attribution,
        evidence_references={item.evidence_id: "v1"},
    )
    after = _compile(rendered, snapshot)
    assert after.document.plain_text == expected_plain
    assert after.attribution.evidence == before.attribution.evidence == (item,)
    assert not after.attribution.issues
    for answer in (before, after):
        (binding,) = _bindings(answer)
        assert binding.evidence_id == item.evidence_id
        assert binding.evidence_span_ids == item.source_span_ids
        assert binding.role == "premise"
        assert len(binding.value_mention_ids) == 1
        replay = AttributedAnswer.model_validate_json(answer.model_dump_json())
        assert replay == answer
    assert snapshot.model_dump_json() == original_snapshot


@pytest.mark.parametrize(
    ("authored", "reference", "issue"),
    [
        ("Phone 19", "v1", "VALUE_LABEL_MISMATCH"),
        ("phone 18", "v1", "VALUE_LABEL_MISMATCH"),
        ("Phone 18", "v2", "VALUE_LABEL_MISMATCH"),
        ("Phone 18", "v99", "UNKNOWN_EVIDENCE_ALIAS"),
    ],
    ids=["wrong-label", "changed-case", "other-real-reference", "unknown-reference"],
)
def test_wrong_literal_label_or_reference_preserves_authored_text_without_rebinding(
    authored, reference, issue
):
    snapshot = _snapshot("Phone 18", alternate="Phone 19")
    answer = _compile(value_anchor(reference, authored), snapshot)
    assert answer.document.plain_text == authored
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()
    assert issue in {problem.code for problem in answer.attribution.issues}


def test_bare_literal_text_does_not_acquire_proof_from_a_matching_snapshot_field():
    snapshot = _snapshot("Phone 18")
    answer = _compile("Phone 18", snapshot)
    assert answer.document.plain_text == "Phone 18"
    assert answer.attribution.evidence == ()
    assert _bindings(answer) == ()


@pytest.mark.parametrize("label", ["11月2日", "11月02日", "2026年11月2日"])
def test_date_presentation_resolves_only_its_explicit_calendar_identity(label):
    snapshot = _snapshot("2026-11-02", "date")
    answer = _compile(value_anchor("v1", label), snapshot)
    assert answer.document.plain_text == "2026-11-02"
    assert _bindings(answer)[0].evidence_id == snapshot.evidence[0].evidence_id
    assert not answer.attribution.issues


@pytest.mark.parametrize(
    "label", ["2027年11月2日", "11月3日", "2月11日", "11/2", "明年11月2日"]
)
def test_wrong_or_ambiguous_date_presentation_is_not_bound(label):
    snapshot = _snapshot("2026-11-02", "date")
    answer = _compile(value_anchor("v1", label), snapshot)
    assert answer.document.plain_text == label
    assert not _bindings(answer)
    assert "VALUE_LABEL_MISMATCH" in {i.code for i in answer.attribution.issues}


def test_literal_interpretation_uses_citation_without_asserting_value_equality():
    snapshot = _snapshot("true", "boolean")
    cell = model_evidence_cell("v1", snapshot.evidence[0].model_dump(mode="json"))
    assert cell["datatype"] == "boolean"
    answer = _compile("Excluded from the budget" + cell["citation_marker"], snapshot)
    assert _bindings(answer)[0].role == "context"
    assert not _bindings(answer)[0].value_mention_ids
    # An ordinal is not the source boolean. The value operation stays strict.
    invalid = _compile(value_anchor("v1", "1"), snapshot)
    assert not _bindings(invalid)


def test_literal_value_binding_does_not_fabricate_missing_generation_source_proof():
    snapshot = _snapshot("Phone 18")
    (item,) = snapshot.evidence
    cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    answer = _compile(cell["value_marker"], snapshot)
    (required,) = required_tool_result_proof_refs(answer.attribution)
    assert required.run_id == item.origin_run_id
    assert required.call_id == item.origin_call_id

    checked = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=()
    )
    assert checked.status != "passed"
    assert len(checked.evidence) == 1
    assert checked.evidence[0].evidence_id == item.evidence_id
    assert checked.evidence[0].status != "passed"
    assert checked.evidence[0].verified_confidence != 1.0
    assert "TOOL_RESULT_SNAPSHOT_MISSING" in checked.evidence[0].reason_codes


@pytest.mark.parametrize("record", [False, True], ids=["standalone", "record"])
@pytest.mark.parametrize(
    "value",
    [
        "Device 18 plan",
        "Device 18\nService plan",
        "Device 18\rService plan",
        "Device 18\r\nService plan",
    ],
)
def test_catalog_keeps_literal_display_and_reference_together(value, record):
    snapshot = _snapshot(value, record=record)
    item = snapshot.evidence[0]
    cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    catalog = project_evidence_catalog(snapshot)
    assert catalog.evidence_ids == {item.evidence_id}
    assert catalog.text.count(cell["value_marker"]) == 1
    assert (
        catalog.text.count(
            json.dumps(value, ensure_ascii=False)
            if "\n" in value or "\r" in value
            else value
        )
        == 1
    )
    assert catalog.text.count("[cite:v1]") == 1
    assert ("producer_record" in catalog.text) == record


@pytest.mark.parametrize("value", ["Device [18] | plan", "Device 18\nService plan"])
def test_fresh_and_retained_literal_projection_preserves_value_and_source(value):
    snapshot = _snapshot(value)
    item = snapshot.evidence[0]
    cell = model_evidence_cell("v1", item.model_dump(mode="json"))
    assert project_model_output(cell, "full") == cell
    retained = rebind_model_references(cell, {"v1": "v7"})
    assert model_references_in(retained) == {"v7"}
    restored = project_model_output(retained, "full", canonical_evidence={"v7": item})
    assert restored == model_evidence_cell("v7", item.model_dump(mode="json"))
    assert required_tool_result_proof_refs(
        _compile(cell["value_marker"], snapshot).attribution
    ) == required_tool_result_proof_refs(
        _compile(
            rebind_model_references(restored["value_marker"], {"v7": "v1"}),
            snapshot,
        ).attribution
    )


@pytest.mark.parametrize("kind", ["fact", "quote"])
@pytest.mark.parametrize("value", ["Device [18] | plan", "Device 18\nService plan"])
def test_legacy_citation_cell_refreshes_from_current_canonical_identity(value, kind):
    snapshot = _snapshot(value, kind=kind)
    item = snapshot.evidence[0]
    legacy = {
        "ref": "v1",
        "value": value,
        "citation_marker": "[cite:v1]",
        "label": item.label,
    }
    saved = json.dumps(legacy)
    assert project_model_output(legacy, "full") == legacy
    current = project_model_output(legacy, "full", canonical_evidence={"v1": item})
    assert current == model_evidence_cell("v1", item.model_dump(mode="json"))
    assert json.dumps(legacy) == saved
    retained = rebind_model_references(json.loads(json.dumps(current)), {"v1": "v7"})
    replayed = project_model_output(retained, "full", canonical_evidence={"v7": item})
    assert replayed == model_evidence_cell("v7", item.model_dump(mode="json"))
    assert model_references_in(replayed) == {"v7"}
    if kind == "quote":
        assert "value_marker" not in replayed
        assert replayed["value"] == value
    else:
        assert replayed["citation_marker"] == "[cite:v7]"
        marker = rebind_model_references(replayed["value_marker"], {"v7": "v1"})
        answer = _compile(marker, snapshot)
        assert answer.document.plain_text == value
        assert answer.attribution.evidence == (item,)


def test_canonical_projection_does_not_guess_authoring_identity_in_business_dicts():
    item = _snapshot("Device 18").evidence[0]
    business = [
        {"ref": "v1", "value": "ordinary business field"},
        {"ref": "invoice-1", "value": "Device 18", "citation_marker": "[cite:v1]"},
        {"ref": "v1", "value": "Device 18", "citation_marker": "[cite:v2]"},
        {"ref": "v1", "value": "Device 18", "citation_marker": "[cite:v1,v2]"},
    ]
    assert (
        project_model_output(business, "full", canonical_evidence={"v1": item})
        == business
    )
