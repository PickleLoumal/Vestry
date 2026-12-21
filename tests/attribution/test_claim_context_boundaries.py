from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
    CanonicalQuantity,
    EvidenceDraft,
    canonical_attribution_graph_hash,
)
from vestry.attribution.evaluation import (
    ShadowEvaluationInput,
    build_semantic_check_requests,
)
from vestry.attribution.history import read_persisted_run_snapshot
from vestry.attribution.run import AttributionRun

FIXTURES = Path(__file__).parent / "fixtures"


def test_legacy_literal_table_remains_readable_while_new_output_exposes_sources():
    fixture = Path(__file__).parents[1] / "fixtures/typed_table_claim_context.json"
    payload = json.loads(fixture.read_text())
    answer = AnswerAttributor.compile(
        raw_markdown=payload["raw_markdown"],
        evidence=AttributionRunSnapshot.model_validate_json(
            json.dumps(payload["snapshot"])
        ),
    )
    saved = AttributedAnswer.model_validate_json(json.dumps(payload["answer"]))
    assert saved.document.digest == payload["answer"]["document"]["digest"]
    assert saved.attribution.model_dump(mode="json") == payload["answer"]["attribution"]
    assert AttributedAnswer.model_validate_json(saved.model_dump_json()) == saved
    assert saved.attribution.citation_groups == ()
    assert answer.document.plain_text == saved.document.plain_text
    assert answer.attribution.evidence == saved.attribution.evidence
    assert [claim.claim_text for claim in answer.attribution.claims] == [
        claim.claim_text for claim in saved.attribution.claims
    ]
    assert len(answer.attribution.citation_groups) == 3
    assert not GuardianAgent().validate(saved).issues
    assert not GuardianAgent().validate(answer).issues


def _saved_case(name: str):
    payload = json.loads((FIXTURES / f"october02_{name}.json").read_text())
    markdown = payload["raw_markdown_excerpt"]
    for reference, alias in payload["aliases"].items():
        markdown = markdown.replace(f"value:{reference})", f"value:{alias})")
    snapshot = read_persisted_run_snapshot(payload["snapshot"])
    return markdown, snapshot


def _quantity_source(per_unit: str | None = None):
    run = AttributionRun.open(run_id="format-boundary", session_id="format-session")
    handle = run.ingest_tool_result(
        call_id="amount-source",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Payment",
                locator="payment.amount",
                display_value="100.00 HKD" + (f"/{per_unit}" if per_unit else ""),
                source_revision="ledger-1",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit=per_unit,
                ),
            )
        ],
    )[0]
    return handle, run.freeze()


@pytest.mark.parametrize("prefix,suffix", [("", " HKD"), ("HKD ", ""), ("", " 个月")])
def test_heading_quantity_scan_does_not_reassign_owned_number_to_unit_text(
    prefix, suffix
):
    handle, snapshot = _quantity_source()
    raw = f"## Cash: {prefix}{value_anchor(handle.alias, '100.00')}{suffix}; 25 HKD"
    answer = AnswerAttributor.compile(raw_markdown=raw, evidence=snapshot)
    check = GuardianAgent().validate(answer)
    bare = [issue for issue in check.issues if issue.code == "BARE_QUANTITY"]
    assert len(bare) == 1, bare
    assert "25 HKD" in bare[0].message
    assert check.checked_mention_count == 1
    assert "100.00" in answer.document.plain_text
    assert "25 HKD" in answer.document.plain_text


def test_saved_history_table_passes_column_and_row_scope_to_semantic_evaluation():
    markdown, snapshot = _saved_case("history_table")
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=snapshot)
    requests = build_semantic_check_requests(
        ShadowEvaluationInput(graph=answer.attribution)
    )
    assert len(requests) == 2
    historical, current = requests
    assert "column: 历史(2026-09-29 口径)" in historical.claim.claim_text
    assert "column: 今天重读(2026-10-02)" in current.claim.claim_text
    assert all("row: 2026-07 净现金流" in r.claim.claim_text for r in requests)
    assert historical.evidence[0].metadata["scope_payload"]["as_of"] == "2026-10-02"
    assert historical.evidence[0].evidence_id != current.evidence[0].evidence_id
    # Exact bindings and formula provenance survive, while the historical
    # qualifiers remain explicitly pending semantic verification.
    assert all(a.status == "unverifiable" for a in answer.attribution.assessments)
    assert all(
        a.reason_codes == ("VALUE_BINDINGS_CHECKED", "SEMANTIC_CHECK_PENDING")
        for a in answer.attribution.assessments
    )
    assert all(edge.formula_id for edge in answer.attribution.edges)
    assert [span.quote for span in answer.attribution.answer_spans] == [
        "+7,370.80 HKD", "+7,370.80 HKD"
    ]
    assert not GuardianAgent().validate(answer).issues
    assert AttributedAnswer.model_validate_json(answer.model_dump_json()) == answer


def test_nested_table_section_and_right_hand_row_label_reach_semantic_request():
    handle, snapshot = _quantity_source()
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "## 历史口径\n\n> | 金额 | 对象 |\n> |---|---|\n"
            f"> | {value_anchor(handle.alias, handle.display_value)} | 房租 |"
        ),
        evidence=snapshot,
    )
    request = build_semantic_check_requests(
        ShadowEvaluationInput(graph=answer.attribution)
    )[0]
    assert (
        request.claim.claim_text
        == "[section: 历史口径; column: 金额; row: 房租] 100.00 HKD"
    )
    assert not GuardianAgent().validate(answer).issues


def test_contextual_claim_cannot_invent_a_table_qualifier_and_old_hash_is_preserved():
    markdown, snapshot = _saved_case("history_table")
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=snapshot)
    payload = answer.model_dump(mode="json")
    spans = {s["span_id"]: s for s in payload["attribution"]["answer_spans"]}
    # This is the persisted cell-only representation from before context was
    # passed to the evaluator. Loading must not add fields or rewrite its hash.
    for claim in payload["attribution"]["claims"]:
        claim["claim_text"] = spans[claim["answer_span_id"]]["quote"]
    graph = payload["attribution"]
    graph.pop("graph_hash")
    graph["graph_hash"] = canonical_attribution_graph_hash(graph)
    restored = AttributedAnswer.model_validate_json(json.dumps(payload))
    assert restored.model_dump(mode="json") == payload
    assert not GuardianAgent().validate(restored).issues

    altered = answer.attribution.claims[0].model_copy(
        update={"claim_text": "[column: Invented] 7,370.80 HKD"}
    )
    graph = answer.attribution.model_dump(exclude={"graph_hash", "claims"})
    invalid_graph = AttributionGraphSnapshot.create(
        **graph, claims=(altered, *answer.attribution.claims[1:])
    )
    with pytest.raises(ValidationError, match="differs from its answer span"):
        AttributedAnswer(document=answer.document, attribution=invalid_graph)
    bypassed = answer.model_copy(update={"attribution": invalid_graph})
    assert "CLAIM_TEXT_MISMATCH" in {
        i.code for i in GuardianAgent().validate(bypassed).issues
    }


def test_saved_occurrence_keeps_amount_identity_without_absorbing_external_cadence():
    markdown, snapshot = _saved_case("payment_cadence")
    answer = AnswerAttributor.compile(raw_markdown=markdown, evidence=snapshot)
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 3
    assert all(
        e.quantity.per_unit is None for e in answer.attribution.evidence if e.quantity
    )
    assert answer.document.plain_text == "502.27 HKD/月、387.50 HKD/月、234.36 CNY/月"
    # Binding proves the source amounts, not the adjacent authored cadence.
    assert check.is_valid


@pytest.mark.parametrize(
    "suffix", ["/月", "/month", " / **月**", "`/月`", "/年", " USD", "%"]
)
def test_external_unit_text_cannot_retype_or_remove_an_owned_value(suffix):
    handle, snapshot = _quantity_source()
    marker = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Payment: {marker}{suffix}.",
        evidence=snapshot,
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 1
    assert "VALUE_LABEL_MISMATCH" not in {i.code for i in check.issues}
    assert all(
        e.quantity.per_unit is None for e in answer.attribution.evidence if e.quantity
    )
    assert "100.00 HKD" in answer.document.plain_text


@pytest.mark.parametrize("suffix", ["/月", "/month", " / **月**", "`/月`"])
def test_external_cadence_is_preserved_as_separate_authored_text(suffix):
    handle, snapshot = _quantity_source("month")
    answer = AnswerAttributor.compile(
        raw_markdown=f"Payment: {value_anchor(handle.alias, '100.00 HKD')}{suffix}.",
        evidence=snapshot,
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 1
    assert not check.issues
    # The adjacent authored cadence is presented once, outside the value.
    visible_suffix = suffix.replace("**", "").replace("`", "")
    assert answer.document.plain_text == f"Payment: 100.00 HKD{visible_suffix}."
    (value,) = (
        leaf
        for leaf in answer.document.blocks[0].inlines
        if leaf.type == "evidence_value"
    )
    assert value.display_value == "100.00 HKD"
    assert answer.attribution.evidence[0].display_value == "100.00 HKD/month"
    assert answer.attribution.evidence[0].quantity.per_unit == "month"


@pytest.mark.parametrize("label", ["100 HKD/month", "100 USD", "100%", "100 HKD/year"])
def test_explicit_label_still_rejects_incompatible_currency_and_cadence(label):
    handle, snapshot = _quantity_source()
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, label), evidence=snapshot
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 0
    assert "VALUE_LABEL_MISMATCH" in {i.code for i in check.issues}


@pytest.mark.parametrize(
    "suffix",
    [
        " monthly payments",
        " USDollars",
        ", per month",
        "\n/month",
        " 年内暂不动用",
        " 月度支出另算",
        " 年度报告另算",
    ],
)
def test_quantity_binding_does_not_infer_units_from_prose_or_other_lines(suffix):
    handle, snapshot = _quantity_source()
    marker = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Payment: {marker}{suffix}.",
        evidence=snapshot,
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 1
    assert "VALUE_LABEL_MISMATCH" not in {i.code for i in check.issues}


@pytest.mark.parametrize("currency", ["港币", "HKD", "USD", "CNY"])
def test_percentage_does_not_inherit_the_currency_it_qualifies(currency):
    run = AttributionRun.open(run_id="percent-boundary", session_id="percent-session")
    handle = run.ingest_tool_result(
        call_id="scenario",
        tool_name="user_input",
        drafts=[
            EvidenceDraft(
                source="user",
                kind="fact",
                label="Exchange-rate scenario",
                locator="rate",
                display_value="8%",
                source_revision="query-1",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(8),
                    dimension="percentage",
                    canonical_unit="percent",
                ),
            )
        ],
    )[0]
    marker = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"多付 {marker} {currency}。", evidence=run.freeze()
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 1
    assert not check.issues
    assert answer.document.plain_text == f"多付 8% {currency}。"
    invalid = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias, f"8 {currency}"),
        evidence=run.freeze(),
    )
    assert "VALUE_LABEL_MISMATCH" in {
        i.code for i in GuardianAgent().validate(invalid).issues
    }


def test_saved_inline_code_amount_receives_the_same_quantity_diagnostic_as_prose():
    # october01-canonical-runway-live, run 01a0f638-377c-7ee1-b9c2-bcd43c5352d0.
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "`83,748.17 HKD` 是分子的共同值，两个口径用的都是 "  # noqa: RUF001
            "**2026 年 3–8 月这 6 个完整月**的平均流水。"  # noqa: RUF001
        ),
        evidence=AttributionRun.open(
            run_id="run-code", session_id="session-code"
        ).freeze(),
    )
    issues = GuardianAgent().validate(answer).issues
    assert any(
        i.code == "BARE_QUANTITY" and "83,748.17 HKD" in i.message for i in issues
    )
    assert answer.document.blocks[0].inlines[0].marks == ("code",)


def test_code_identifiers_and_unitless_constants_remain_code():
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "Use `x0 / 2`, `v123`, and `cash_flow.3.net` on `2026-10-02`. "
            "Examples: `[artifact:sample]` and `[proposal:sample]`."
        ),
        evidence=AttributionRun.open(
            run_id="run-code", session_id="session-code"
        ).freeze(),
    )
    assert not {"BARE_QUANTITY", "UNCITED_VERIFIABLE_CLAIM"}.intersection(
        i.code for i in GuardianAgent().validate(answer).issues
    )


def test_statement_calendar_ranges_do_not_become_amounts():
    answer = AnswerAttributor.compile(
        raw_markdown="账单周期：09-14 至 10-14。扣卡日 10-18，金额 502.27 HKD。",  # noqa: RUF001
        evidence=AttributionRun.open(run_id="calendar", session_id="calendar").freeze(),
    )
    bare = [
        i for i in GuardianAgent().validate(answer).issues if i.code == "BARE_QUANTITY"
    ]
    assert len(bare) == 1
    assert "502.27 HKD" in bare[0].message


@pytest.mark.parametrize("legacy_marker", [False, True])
def test_inline_code_preserves_literal_reference_syntax(legacy_marker):
    handle, snapshot = _quantity_source()
    marker = (
        f"[value:{handle.alias}]"
        if legacy_marker
        else value_anchor(handle.alias, handle.display_value)
    )
    answer = AnswerAttributor.compile(raw_markdown=f"**`{marker}`**", evidence=snapshot)
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == 0
    assert answer.document.blocks[0].inlines[0].marks == ("strong", "code")
    assert answer.document.plain_text == marker


@pytest.mark.parametrize(
    "prefix", ["(1)", "\uff082\uff09", "方案 1", "组合 2", "Option 3", "1 · 单笔达标"]
)
def test_list_prefix_is_not_a_financial_quantity(prefix):
    from vestry.attribution.quantity_parser import parse_visible_quantities

    quantities = parse_visible_quantities(f"{prefix} 账单未付 502.27 HKD。")
    assert [q.decimal_value for q in quantities] == [Decimal("502.27")]
    # Parenthesized accounting amounts must still be checked.
    assert parse_visible_quantities("(300) HKD")
    assert parse_visible_quantities("\uff08300\uff09港元")
    assert parse_visible_quantities("方案 1000 港元")
    assert parse_visible_quantities("共 3 项订阅")
