"""A cited source field owns text, never an inferred financial quantity."""

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    CanonicalLiteral,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.validation import binding_target_analysis


def _answer(source_text, body=None, *, cite=True):
    run = AttributionRun.open(run_id="literal-coverage", session_id="literal-session")
    (handle,) = run.ingest_tool_result(
        call_id="literal-proof",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Transaction description",
                display_value=source_text,
                literal=CanonicalLiteral(
                    datatype="string",
                    lexical_value=source_text,
                    semantic_key=LiteralSemanticKey(
                        field_id="description", entity_id="transaction:example"
                    ),
                ),
                source_revision="record-v1",
                locator="items.0.description",
            ),
        ),
    )
    text = body or source_text
    text = text.replace("{citation}", f"[cite:{handle.alias}]")
    if cite:
        text += f"[cite:{handle.alias}]"
    return AnswerAttributor.compile(raw_markdown=text, evidence=run.freeze())


def _bare_surfaces(answer):
    issues, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(issue for issue in issues if issue.code == "BARE_QUANTITY") == tuple(
        issue
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "BARE_QUANTITY"
    )
    return tuple(q.surface for values in quantities.values() for q in values)


@pytest.mark.parametrize(
    "body",
    ["Device 18 plan", "Device **18** plan", "Device [18](https://example.test) plan"],
)
def test_exact_cited_literal_covers_model_integer_across_inline_formatting(body):
    answer = _answer("Device 18 plan", body)
    assert _bare_surfaces(answer) == ()
    replay = AttributedAnswer.model_validate_json(answer.model_dump_json())
    assert _bare_surfaces(replay) == ()
    assert replay.attribution.evidence == answer.attribution.evidence


@pytest.mark.parametrize(
    "body",
    ["Device 19 plan", "Device 18 altered plan", "Device 180 plan"],
)
def test_changed_source_field_has_no_literal_coverage(body):
    assert _bare_surfaces(_answer("Device 18 plan", body))


def test_source_in_snapshot_without_claim_citation_has_no_coverage():
    assert _bare_surfaces(_answer("Device 18 plan", cite=False)) == ("18",)


def test_another_claim_citation_does_not_cover_this_claim():
    answer = _answer(
        "Device 18 plan", "Device 18 plan{citation}.\n\nDevice 18 plan", cite=False
    )
    assert _bare_surfaces(answer) == ("18",)


def test_metadata_description_does_not_grant_literal_coverage():
    run = AttributionRun.open(run_id="metadata-only", session_id="metadata-session")
    (handle,) = run.ingest_tool_result(
        call_id="metadata-proof",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Record status",
                display_value="Posted",
                source_revision="record-v1",
                locator="items.0.status",
                metadata={"transaction_description": "Device 18 plan"},
            ),
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Device 18 plan[cite:{handle.alias}]", evidence=run.freeze()
    )
    assert _bare_surfaces(answer) == ("18",)


@pytest.mark.parametrize(
    "source_text",
    [
        "Paid 100 HKD",
        "Paid 100%",
        "Ordered 100 items",
        "Term 100 months",
        "Paid 100.00",
        "Paid +100",
        "Paid -100",
        "Paid 100k",
        "Calculated 18 * 2",
    ],
)
def test_literal_citation_does_not_cover_financial_notation(source_text):
    assert _bare_surfaces(_answer(source_text))


@pytest.mark.parametrize("suffix", [" 100 HKD", " 100%", " 100", " 100.00"])
def test_appended_quantities_remain_binding_targets(suffix):
    answer = _answer("Device 18 plan", "Device 18 plan" + suffix)
    assert _bare_surfaces(answer) == (suffix.strip(),)


def test_unitless_source_amount_is_only_a_string_not_a_financial_proof():
    answer = _answer("Paid 100")
    assert _bare_surfaces(answer) == ()
    report = GuardianAgent().validate(answer)
    assert report.checked_mention_count == 0
    assert not answer.attribution.formulas
    assert all(item.quantity is None for item in answer.attribution.evidence)
    assert all(
        binding.role == "context" and not binding.value_mention_ids
        for edge in answer.attribution.edges
        for binding in edge.bindings
    )
    assert all(
        assessment.status == "unverifiable"
        and "SEMANTIC_CHECK_PENDING" in assessment.reason_codes
        for assessment in answer.attribution.assessments
    )
