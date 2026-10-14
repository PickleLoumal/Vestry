"""Context selection must not turn source identifiers into financial values."""

from decimal import Decimal

import pytest
from pydantic import BaseModel

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
)
from vestry.attribution.validation import (
    binding_target_analysis,
    literal_integer_ranges,
)
from vestry.runtime.loop.execution import _compile_answer_for_delivery


def _setup(source="Device 18 plan"):
    run = AttributionRun.open(run_id="overlap-run", session_id="overlap-session")
    run.ingest_tool_result(
        call_id="overlap-source",
        tool_name="ledger",
        drafts=observations_to_evidence(
            (
                EvidenceObservation(
                    source="ledger",
                    kind="context",
                    label="Description",
                    display_value=source,
                    literal=CanonicalLiteral(
                        lexical_value=source,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="description", entity_id="transaction:one"
                        ),
                    ),
                    locator="items.0.description",
                ),
                *(
                    EvidenceObservation(
                        source="ledger",
                        kind="metric",
                        label=f"Amount {amount}",
                        display_value=f"{amount} HKD",
                        numeric_value=Decimal(amount),
                        currency="HKD",
                        unit="currency",
                        locator=f"amounts.{index}",
                    )
                    for index, amount in enumerate(("18", "100"))
                ),
                EvidenceObservation(
                    source="ledger",
                    kind="context",
                    label="Other description",
                    display_value="Other 18 model",
                    literal=CanonicalLiteral(
                        lexical_value="Other 18 model",
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="description", entity_id="transaction:other"
                        ),
                    ),
                    locator="items.1.description",
                ),
            ),
            source_revision="overlap-source-revision",
        ),
    )
    return run, None


def _compile(run, draft):
    return _compile_answer_for_delivery(
        draft=draft, snapshot=run.freeze(), visibility="user"
    )[0]


def _bare(answer):
    issues, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    report = GuardianAgent().validate(answer)
    assert tuple(i for i in issues if i.code == "BARE_QUANTITY") == tuple(
        i for i in report.issues if i.code == "BARE_QUANTITY"
    )
    return tuple(q.surface for values in quantities.values() for q in values)


def _text_nodes(value):
    if isinstance(value, BaseModel):
        if hasattr(value, "node_id") and hasattr(value, "text"):
            yield value
        for field in value.__dict__.values():
            yield from _text_nodes(field)
    elif isinstance(value, tuple):
        for field in value:
            yield from _text_nodes(field)


@pytest.mark.parametrize(
    "body",
    ["Device 18 plan", "Device **18** plan", "Device [18](https://example.test) plan"],
)
def test_selected_literal_ranges_share_the_validator_rule_across_rich_leaves(body):
    run, _ = _setup()
    answer = _compile(run, f"{body}, paid 100 HKD.")
    assert len(answer.attribution.claims) == 1
    claim_id = answer.attribution.claims[0].claim_id
    ranges = literal_integer_ranges(
        document=answer.document,
        attribution=answer.attribution,
        selected_literals_by_claim={claim_id: ("Device 18 plan",)},
    )
    texts = {node.node_id: node.text for node in _text_nodes(answer.document)}
    assert [
        texts[node_id][start:end]
        for node_id, spans in ranges.items()
        for start, end in spans
    ] == ["18"]
    assert (
        literal_integer_ranges(
            document=answer.document,
            attribution=answer.attribution,
            selected_literals_by_claim={"missing-claim": ("Device 18 plan",)},
        )
        == {}
    )
    cited = _compile(run, f"{body}, paid 100 HKD.[cite:v1]")
    assert _bare(cited) == ("100 HKD",)


@pytest.mark.parametrize(
    "body",
    [
        "Device 18 plan, paid 100 HKD.",
        "Device **18** plan, paid 100 HKD.",
        "Device [18](https://example.test) plan, paid 100 HKD.",
        "用途：Device 18 plan，金额 100 HKD。",  # noqa: RUF001 - UTF-8 span boundaries
    ],
)
def test_context_and_numeric_choices_preserve_identifier_and_bind_only_amount(body):
    run, _ = _setup()
    before = _compile(run, body)
    result = body.replace("100 HKD", "[100 HKD](value:v3)") + "[cite:v1]"
    assert "value:v2" not in result
    assert "[100 HKD](value:v3)" in result
    after = _compile(run, result)
    assert after.document.plain_text == before.document.plain_text
    assert _bare(after) == ()
    assert all(item in run.freeze().evidence for item in after.attribution.evidence)
    assert all(item in run.freeze().sources for item in after.attribution.sources)
    assert after.attribution.formulas == before.attribution.formulas == ()
    bindings = [b for edge in after.attribution.edges for b in edge.bindings]
    assert len(bindings) == 2
    assert {(b.evidence_id, b.role) for b in bindings} == {
        (run.freeze().evidence[0].evidence_id, "context"),
        (run.freeze().evidence[2].evidence_id, "premise"),
    }
    assert all(a.status != "verified_direct" for a in after.attribution.assessments)


@pytest.mark.parametrize("source_ref", [None, "missing", "v4"])
def test_absent_or_wrong_selected_literal_cannot_cover_an_identifier(source_ref):
    run, _ = _setup()
    result = "Device 18 plan, paid [100 HKD](value:v3)."
    if source_ref:
        result += f"[cite:{source_ref}]"
    answer = _compile(run, result)
    assert _bare(answer) == ("18",)


def test_context_selection_stays_with_its_claim_and_deduplicates_selected_ref():
    run, _ = _setup()
    after = _compile(
        run, "Device 18 plan, paid [100 HKD](value:v3).[cite:v1,v1]\n\nDevice 18 plan."
    )
    assert _bare(after) == ("18",)
    context = [
        b
        for edge in after.attribution.edges
        for b in edge.bindings
        if b.role == "context"
    ]
    assert len(context) == 1


@pytest.mark.parametrize(
    "source",
    ["Paid 100 HKD", "Paid 100%", "Ordered 100 items", "Paid 100.00", "Paid -100"],
)
def test_new_context_selection_does_not_erase_financial_quantity_targets(source):
    run, _ = _setup(source)
    after = _compile(run, source + "[cite:v1]")
    assert _bare(after)
    assert GuardianAgent().validate(after).checked_mention_count == 0
    assert all(a.status != "verified_direct" for a in after.attribution.assessments)


def test_unitless_literal_selection_never_creates_financial_proof():
    run, _ = _setup("Paid 100")
    body = "Paid 100, separate charge 19 HKD."
    after = _compile(run, body + "[cite:v1]")
    assert _bare(after) == ("19 HKD",)
    assert GuardianAgent().validate(after).checked_mention_count == 0
    assert not after.attribution.formulas
    assert all(
        a.status == "unverifiable" and "SEMANTIC_CHECK_PENDING" in a.reason_codes
        for a in after.attribution.assessments
    )
