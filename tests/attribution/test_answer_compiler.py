from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
)


@pytest.mark.parametrize(
    "expression,allowed", [("round(x0 / x1, 2)", True), ("x0", False)]
)
def test_per_transaction_qualifier_requires_a_source_count_divisor(expression, allowed):
    run = AttributionRun.open(run_id="count-average", session_id="count-average")
    amount = Decimal("33.33") if allowed else Decimal("100")
    handles = run.ingest_tool_result(
        call_id="source-average",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Total",
                display_value="100.00 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="source",
                locator="total",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Count",
                display_value="3",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("3"),
                    dimension="count",
                    canonical_unit="count",
                ),
                source_revision="source",
                locator="count",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Average",
                display_value=f"{amount:.2f} HKD",
                quantity=CanonicalQuantity(
                    decimal_value=amount,
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="source",
                locator="average",
                derivation=EvidenceDerivationDraft(
                    expression=expression,
                    inputs=tuple(
                        EvidenceDerivationInput(locator=p)
                        for p in (("total", "count") if allowed else ("total",))
                    ),
                ),
            ),
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"平均 [{amount:.2f} HKD](value:{handles[-1].alias})/笔。",
        evidence=run.freeze(),
    )
    report = GuardianAgent().validate(answer)
    assert ("VALUE_LABEL_MISMATCH" not in {i.code for i in report.issues}) is allowed
    assert report.checked_mention_count == int(allowed)


@pytest.mark.parametrize(
    ("label", "bound"),
    [
        ("-26251.830 HKD", True),
        ("HKD -26,251.83", True),
        ("-26,251.83 港元", True),
        ("-26,252 HKD", True),
        ("26,251.83 HKD", False),
        ("-26,251.83 USD", False),
        ("-26,251.83 HKD/月", False),
        ("-26,251.83 HKD/year", False),
        ("-26251.83", True),
        ("-26,251.82 HKD", False),
        ("-26,251.83 HKD and no risk", False),
    ],
)
@pytest.mark.parametrize("per_unit", [None, "month"])
def test_explicit_value_reference_uses_quantity_not_typography(label, bound, per_unit):
    run = AttributionRun.open(run_id="label-quantity", session_id="label-session")
    (handle,) = run.ingest_tool_result(
        call_id="label-source",
        tool_name="ledger",
        drafts=observations_to_evidence(
            (
                EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Signed target margin",
                    display_value="-26,251.83 HKD" + ("/month" if per_unit else ""),
                    numeric_value=Decimal("-26251.83"),
                    unit="currency",
                    currency="HKD",
                    per_unit=per_unit,
                    locator="margin",
                    allowed_display_quantums=(Decimal("1"),),
                ),
            ),
            source_revision="source-1",
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Signed target margin: [{label}](value:{handle.alias}).",
        evidence=run.freeze(),
    )
    check = GuardianAgent().validate(answer)
    bound = bound or (per_unit == "month" and label == "-26,251.83 HKD/月")
    assert check.checked_mention_count == int(bound)
    assert ("VALUE_LABEL_MISMATCH" in {i.code for i in check.issues}) is not bound
    if not bound:
        mismatch = next(i for i in check.issues if i.code == "VALUE_LABEL_MISMATCH")
        assert mismatch.evidence_id == run.freeze().evidence[0].evidence_id
    assert answer.document.plain_text == (
        f"Signed target margin: {handle.display_value if bound else label}."
    )


@pytest.mark.parametrize(
    ("label", "bound"),
    [
        ("4.65%", True),
        ("4.649%", True),
        ("4.6%", True),
        ("4.64%", False),
        ("-4.65%", False),
        ("4.65 HKD", False),
        ("4.65%/month", False),
    ],
)
def test_selected_quantity_rounding_is_not_limited_to_display_presets(label, bound):
    run = AttributionRun.open(run_id="rounding", session_id="rounding-session")
    (handle,) = run.ingest_tool_result(
        call_id="share-source",
        tool_name="ledger",
        drafts=observations_to_evidence(
            (
                EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Expense share",
                    display_value="4.6%",
                    numeric_value=Decimal("4.648546874194259452160592246"),
                    unit="percent",
                    locator="percentage",
                ),
            ),
            source_revision="source-1",
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Share: [{label}](value:{handle.alias}).",
        evidence=run.freeze(),
    )
    check = GuardianAgent().validate(answer)
    assert check.checked_mention_count == int(bound)
    assert ("VALUE_LABEL_MISMATCH" in {i.code for i in check.issues}) is not bound


def test_visible_annotation_preserves_each_typed_mention() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-06",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(f"**Balance: {annotated_value}.** Again {annotated_value}."),
        evidence=run.freeze(),
    )

    paragraph = compiled.document.blocks[0]
    evidence_nodes = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    citation_nodes = [
        inline for inline in paragraph.inlines if inline.type == "terminal_citation"
    ]
    assert len(evidence_nodes) == 2
    assert len(citation_nodes) == 2
    assert len(compiled.attribution.citation_groups) == 2
    assert evidence_nodes[0].mention_id != evidence_nodes[1].mention_id
    assert evidence_nodes[0].evidence_id == handle.evidence_id
    assert evidence_nodes[0].marks == ("strong",)
    assert "[value:" not in compiled.document.plain_text
    assert compiled.document.plain_text.count("HKD 10,000.00") == 2
    assert len(compiled.attribution.claims) == 2
    assert len(compiled.attribution.edges) == 2


def test_cjk_bold_keeps_value_and_citation_bindings() -> None:
    run = AttributionRun.open(run_id="cjk-value", session_id="cjk-value")
    (handle,) = run.ingest_tool_result(
        call_id="balance",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="100 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger",
                locator="balance",
            )
        ],
    )
    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"**余额为{annotated_value}。**请核查。",
        evidence=run.freeze(),
    )
    value = next(
        inline
        for inline in answer.document.blocks[0].inlines
        if inline.type == "evidence_value"
    )
    assert value.marks == ("strong",)
    assert value.evidence_id == handle.evidence_id
    assert "**" not in answer.document.plain_text
    assert len(answer.attribution.edges) == 1
    assert GuardianAgent().validate(answer).checked_mention_count == 1


def test_repeated_exact_quantity_stays_unbound_without_its_own_annotation() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Verified value: {annotated_value}. An uncited copy is HKD 10,000.00."
        ),
        evidence=run.freeze(),
    )

    assert (
        len(
            [
                issue
                for issue in GuardianAgent().validate(compiled).issues
                if issue.code == "BARE_QUANTITY"
            ]
        )
        == 1
    )
    paragraph = compiled.document.blocks[0]
    mentions = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    assert len(mentions) == 1
    assert mentions[0].evidence_id == handle.evidence_id
    assert len(compiled.attribution.citation_groups) == 1
    assert compiled.document.plain_text.count("HKD 10,000.00") == 2


def test_count_labels_do_not_bind_unannotated_numbers() -> None:
    run = AttributionRun.open(run_id="run-count-repeat", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-count",
        tool_name="ledger_transactions_query",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Matched transaction count",
                display_value="10",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="count",
                    canonical_unit="count",
                    measure="transaction_count",
                    entity_scope="ledger_transactions",
                ),
                source_revision="ledger-v1",
                locator="matched_count",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Matched transaction count: {annotated_value} transactions. "
            "The audited transaction count is still 10 transactions."
        ),
        evidence=run.freeze(),
    )

    assert (
        len(
            [
                issue
                for issue in GuardianAgent().validate(compiled).issues
                if issue.code == "BARE_QUANTITY"
            ]
        )
        == 1
    )
    assert compiled.document.plain_text.count("10") == 2

    first_binding = AnswerAttributor.compile(
        raw_markdown="Matched transaction count: 10.",
        evidence=run.freeze(),
    )
    assert any(
        issue.code == "BARE_QUANTITY"
        for issue in GuardianAgent().validate(first_binding).issues
    )
    assert first_binding.document.plain_text == "Matched transaction count: 10."
    assert first_binding.attribution.evidence == ()


def test_unitless_number_cannot_become_a_currency_annotation() -> None:
    run = AttributionRun.open(
        run_id="run-currency-count-collision",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-average",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="HKD 4,779.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="monthly_average",
                    entity_scope="Dining",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            ),
        ),
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Dining average: {annotated_value}. Average attendance was 4,780 guests."
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "Dining average: HKD 4,779.92. Average attendance was 4,780 guests."
    )
    assert compiled.document.plain_text.count("HKD 4,779.92") == 1
    assert any(
        issue.code == "BARE_QUANTITY"
        for issue in GuardianAgent().validate(compiled).issues
    )


def test_ordinary_prose_cannot_reuse_an_annotation_from_another_claim() -> None:
    run = AttributionRun.open(
        run_id="run-explicit-currency-scope-collision",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-average",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="HKD 4,779.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    measure="monthly_average",
                    entity_scope="Dining",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            ),
        ),
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Dining monthly average: {annotated_value}. Acme invoice: HKD 4,779.92."
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "Dining monthly average: HKD 4,779.92. Acme invoice: HKD 4,779.92."
    )
    assert any(
        issue.code == "BARE_QUANTITY"
        for issue in GuardianAgent().validate(compiled).issues
    )
    assert (
        sum(
            len(binding.value_mention_ids)
            for edge in compiled.attribution.edges
            for binding in edge.bindings
        )
        == 1
    )


def test_calendar_year_in_natural_month_phrase_is_not_a_bare_quantity() -> None:
    run = AttributionRun.open(
        run_id="run-natural-calendar",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-calendar-value",
        tool_name="quant",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="March operating cash",
                display_value="GBP 2,735.91",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("2735.91"),
                    dimension="currency",
                    canonical_unit="GBP",
                    currency="GBP",
                    measure="operating_cash",
                    entity_scope="Saffron Pier",
                    temporal_scope="2033-03",
                    scenario_id="actual",
                ),
                source_revision="quant-v1",
                locator="operating_cash.march",
            ),
        ),
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Saffron Pier's actual operating cash for March 2033 is {annotated_value}."
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue
        for issue in GuardianAgent().validate(compiled).issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert {
        binding.evidence_id
        for edge in compiled.attribution.edges
        for binding in edge.bindings
        if binding.value_mention_ids
    } == {handle.evidence_id}


def test_fiscal_year_and_slash_date_are_not_bare_quantities() -> None:
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "Reporting periods are FY 2026, fiscal year 2033, and 2033/03/15."
        ),
        evidence=AttributionRun.open(
            run_id="run-calendar-variants",
            session_id="session-a",
        ).freeze(),
    )

    assert not [
        issue
        for issue in GuardianAgent().validate(compiled).issues
        if issue.code == "BARE_QUANTITY"
    ]


def test_spelled_out_quarter_and_year_are_not_bare_quantities() -> None:
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            "The comparison covers the first quarter of 2032, "
            "second quarter 2033, 3rd quarter of 2034, and fourth quarter 2035."
        ),
        evidence=AttributionRun.open(
            run_id="run-spelled-quarter-variants",
            session_id="session-a",
        ).freeze(),
    )

    assert not [
        issue
        for issue in GuardianAgent().validate(compiled).issues
        if issue.code == "BARE_QUANTITY"
    ]


def test_repeated_undeclared_rounded_currency_copies_remain_visible() -> None:
    run = AttributionRun.open(run_id="run-rounded", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Dining monthly average",
                display_value="4,779.92 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("4779.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="quant-v1",
                locator="categories.dining.average",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"月均 {annotated_value}。"
            "后文按月均 4,780 HKD 制定预算。摘要再写约 4.8K HKD。"
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "月均 4,779.92 HKD。后文按月均 4,780 HKD 制定预算。摘要再写约 4.8K HKD。"
    )
    assert len(compiled.attribution.citation_groups) == 1
    assert (
        len(
            [
                issue
                for issue in GuardianAgent().validate(compiled).issues
                if issue.code == "BARE_QUANTITY"
            ]
        )
        == 2
    )


def test_ambiguous_repeated_amount_remains_unbound() -> None:
    run = AttributionRun.open(run_id="run-ambiguous", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=label,
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator=locator,
            )
            for label, locator in (("Dining", "dining"), ("Travel", "travel"))
        ],
    )

    annotated_value_1 = value_anchor(handles[0].alias, handles[0].display_value)
    annotated_value_2 = value_anchor(handles[1].alias, handles[1].display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"餐饮 {annotated_value_1}，旅行 {annotated_value_2}。"  # noqa: RUF001
            "后文只写 HKD 100.00。"
        ),
        evidence=run.freeze(),
    )

    assert (
        len(
            [
                issue
                for issue in GuardianAgent().validate(compiled).issues
                if issue.code == "BARE_QUANTITY"
            ]
        )
        == 1
    )


def test_answer_span_uses_exact_utf8_offsets_and_round_trips_multilingual_text() -> (
    None
):
    run = AttributionRun.open(run_id="run-utf8", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 40,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("40000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07",
                ),
                source_revision="ledger-v8",
                locator="transactions/2026-07/expense-total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=f"  本月支出为 {annotated_value}。",
        evidence=run.freeze(),
    )

    claim = compiled.attribution.claims[0]
    span = compiled.attribution.answer_spans[0]
    assert claim.claim_text == "本月支出为 HKD 40,000.00。"
    assert span.quote == claim.claim_text
    assert span.start.utf8_offset == 0
    assert span.end.utf8_offset == len("。".encode())


def test_causal_sentence_has_atomic_claims_and_one_sentence_citation() -> None:
    run = AttributionRun.open(run_id="run-atomic", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="本月支出",
                display_value="HKD 40,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("40000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v8",
                locator="transactions/2026-07/expense-total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"本月支出为 {annotated_value}，因此现金流压力比上月明显增加。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    assert [claim.claim_text for claim in compiled.attribution.claims] == [
        "本月支出为 HKD 40,000.00，",  # noqa: RUF001
        "因此现金流压力比上月明显增加。",
    ]
    paragraph = compiled.document.blocks[0]
    assert [inline.type for inline in paragraph.inlines][-1] == "terminal_citation"
    assert compiled.attribution.edges[0].relation == "insufficient"
    assert compiled.attribution.assessments[0].status == "unverifiable"
    assert "VALUE_BINDINGS_CHECKED" in compiled.attribution.assessments[0].reason_codes
    # Syntax cannot establish the causal prose's meaning or truth from "比".
    causal_assessment = compiled.attribution.assessments[1]
    assert causal_assessment.status == "unverifiable"
    assert causal_assessment.confidence == 0
    assert causal_assessment.edge_ids == ()
    assert causal_assessment.reason_codes == ("SEMANTIC_CHECK_PENDING",)
    group = compiled.attribution.citation_groups[0]
    assert group.claim_ids == tuple(
        claim.claim_id for claim in compiled.attribution.claims
    )
    assert group.edge_ids == (compiled.attribution.edges[0].edge_id,)
    assert compiled.attribution.sentence_spans[0].quote == (
        "本月支出为 HKD 40,000.00，因此现金流压力比上月明显增加。"  # noqa: RUF001
    )


def test_citation_only_claim_is_pending_semantic_support_not_verified() -> None:
    run = AttributionRun.open(run_id="run-citation", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=f"现金流压力明显增加。[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert compiled.attribution.edges[0].relation == "insufficient"
    assert compiled.attribution.assessments[0].status == "unverifiable"
    assert compiled.attribution.assessments[0].reason_codes == (
        "SEMANTIC_CHECK_PENDING",
    )


def test_opaque_calculation_is_not_labeled_verified_derived() -> None:
    run = AttributionRun.open(run_id="run-opaque", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="observation",
                label="Projected runway",
                display_value="12 months",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("12"),
                    dimension="duration",
                    canonical_unit="month",
                ),
                source_revision="quant-v2",
                locator="metrics/runway",
                metadata={"calculation_method": "opaque-provider-computation"},
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=f"Projected runway is {annotated_value}.",
        evidence=run.freeze(),
    )

    assert compiled.attribution.edges[0].relation == "insufficient"
    assert compiled.attribution.assessments[0].status == "unverifiable"
    assert compiled.attribution.assessments[0].reason_codes == ("OPAQUE_DERIVATION",)


def test_resolved_decimal_derivation_compiles_and_validates_as_verified() -> None:
    run = AttributionRun.open(run_id="run-derived", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-derive",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Assets",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.assets",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Liabilities",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.liabilities",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Net worth",
                display_value="HKD 80.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("80.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="balance.net_worth",
                derivation=EvidenceDerivationDraft(
                    expression="x0 - x1",
                    inputs=(
                        EvidenceDerivationInput(locator="balance.assets"),
                        EvidenceDerivationInput(locator="balance.liabilities"),
                    ),
                ),
            ),
        ],
    )

    snapshot = run.freeze()
    annotated_value_1 = value_anchor(handles[2].alias, handles[2].display_value)
    annotated_value_2 = value_anchor(handles[0].alias, handles[0].display_value)
    compiled = AnswerAttributor.compile(
        raw_markdown=f"Net worth: {annotated_value_1}.",
        evidence=snapshot,
    )
    report = GuardianAgent().validate(compiled)

    assert len(snapshot.formulas) == 1
    assert snapshot.formulas[0].input_evidence_ids == (
        handles[0].evidence_id,
        handles[1].evidence_id,
    )
    assert compiled.attribution.edges[0].support_mode == "derived"
    assert compiled.attribution.assessments[0].status == "verified_derived"
    assert report.is_valid is True, report.issues
    assert report.checked_formula_count == 1

    joint = AnswerAttributor.compile(
        raw_markdown=(
            f"Net worth {annotated_value_1} uses assets {annotated_value_2}."
        ),
        evidence=snapshot,
    )
    joint_report = GuardianAgent().validate(joint)
    assert joint.attribution.edges[0].support_mode == "derived"
    assert joint.attribution.assessments[0].status == "unverifiable"
    assert "VALUE_BINDINGS_CHECKED" in joint.attribution.assessments[0].reason_codes
    assert joint_report.checked_formula_count == 1
    assert joint_report.is_valid is True, joint_report.issues

    # A wrong label in one sentence must not invalidate the same source's
    # canonical quantity when another sentence derives a correct result.
    mislabeled = AnswerAttributor.compile(
        raw_markdown=(
            f"Assets: [HKD 101.00](value:{handles[0].alias}).\n\n"
            f"Net worth: {annotated_value_1}.\n\n"
            f"Assets: {annotated_value_2}."
        ),
        evidence=snapshot,
    )
    label_report = GuardianAgent().validate(mislabeled)
    codes = {issue.code for issue in label_report.issues}
    assert "VALUE_LABEL_MISMATCH" in codes
    assert "OPAQUE_DERIVATION" not in codes
    assert label_report.is_valid, label_report.issues
    from vestry.runtime.loop.execution import _answer_with_validation_issues

    published = _answer_with_validation_issues(mislabeled, label_report.issues)
    assert published.attribution.assessments[-1].status == "verified_direct"


def test_cross_turn_calculation_import_brings_formula_dependency_closure() -> None:
    origin = AttributionRun.open(run_id="run-origin", session_id="session-a")
    handles = origin.ingest_tool_result(
        call_id="call-derive",
        tool_name="quant",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Assets",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v9",
                locator="balance.assets",
            ),
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Double assets",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="calc-v1",
                locator="balance.double_assets",
                derivation=EvidenceDerivationDraft(
                    expression="x0 * 2",
                    inputs=(EvidenceDerivationInput(locator="balance.assets"),),
                ),
            ),
        ],
    )
    target = AttributionRun.open(run_id="run-target", session_id="session-a")

    imported = target.import_snapshot(
        origin.freeze(),
        evidence_ids=(handles[1].evidence_id,),
    )
    snapshot = target.freeze()
    annotated_value = value_anchor(imported[0].alias, imported[0].display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Double assets are {annotated_value}.",
        evidence=snapshot,
    )

    assert len(imported) == 1
    assert {item.evidence_id for item in snapshot.evidence} == {
        handles[0].evidence_id,
        handles[1].evidence_id,
    }
    assert snapshot.formulas[0].input_evidence_ids == (handles[0].evidence_id,)
    assert GuardianAgent().validate(answer).is_valid is True


def test_terminal_citations_are_prose_only_and_precede_hard_breaks() -> None:
    run = AttributionRun.open(run_id="run-layout", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-layout",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="balance",
            )
        ],
    )[0]
    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"## 4. Heading — {annotated_value} (7 月 9 日) "
            f"[cite:{handle.alias}]\n\n"
            f"First {annotated_value}.  \nSecond line.\n\n"
            f"| Amount |\n| --- |\n| {annotated_value} |"
        ),
        evidence=run.freeze(),
    )

    heading = answer.document.blocks[0]
    paragraph = answer.document.blocks[1]
    table = answer.document.blocks[2]
    heading_evidence = [
        inline for inline in heading.inlines if inline.type == "evidence_value"
    ]
    assert len(heading_evidence) == 1
    assert heading_evidence[0].evidence_id == handle.evidence_id
    assert heading_evidence[0].claim_id in {
        claim.claim_id for claim in answer.attribution.claims
    }
    assert all(inline.type != "terminal_citation" for inline in heading.inlines)
    assert all(
        issue.code != "BARE_QUANTITY"
        for issue in GuardianAgent().validate(answer).issues
    )
    guardian_report = GuardianAgent().validate(answer)
    assert all(issue.code != "BARE_QUANTITY" for issue in guardian_report.issues)
    paragraph_types = [inline.type for inline in paragraph.inlines]
    assert paragraph_types.index("terminal_citation") < paragraph_types.index(
        "hard_break"
    )
    table_inlines = [
        inline for row in table.rows for cell in row for inline in cell.inlines
    ]
    assert any(inline.type == "evidence_value" for inline in table_inlines)
    assert all(inline.type != "terminal_citation" for inline in table_inlines)


def test_cjk_sentences_get_one_group_each_and_deduplicate_evidence() -> None:
    run = AttributionRun.open(run_id="run-cjk", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-cjk",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spend",
            )
        ],
    )[0]
    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"支出是 {annotated_value}。[cite:{handle.alias}]"
            f"余额也是 {annotated_value}。"
        ),
        evidence=run.freeze(),
    )

    assert len(answer.attribution.citation_groups) == 2
    edge_by_id = {edge.edge_id: edge for edge in answer.attribution.edges}
    assert all(
        {
            binding.evidence_id
            for edge_id in group.edge_ids
            for binding in edge_by_id[edge_id].bindings
        }
        == {handle.evidence_id}
        for group in answer.attribution.citation_groups
    )
    assert [span.quote for span in answer.attribution.sentence_spans] == [
        "支出是 HKD 10.00。",
        "余额也是 HKD 10.00。",
    ]


def test_citation_after_cjk_sentence_and_whitespace_binds_to_previous_claim() -> None:
    run = AttributionRun.open(run_id="run-cjk-space", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-cjk-space",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"这是结论。 [cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "这是结论。"
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.citation_groups) == 1
    assert answer.attribution.sentence_spans[0].quote == "这是结论。"


@pytest.mark.parametrize("separator", [" ", "\t", "\n", "  \n"])
def test_citation_follows_last_visible_leaf_before_trailing_space(
    separator: str,
) -> None:
    run = AttributionRun.open(run_id="run-trailing-space", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"余额 {value_anchor(handle.alias, handle.display_value)}"
            f"{separator}[cite:{handle.alias}]"
        ),
        evidence=run.freeze(),
    )
    inlines = answer.document.blocks[0].inlines
    span = answer.attribution.sentence_spans[0]
    end_index = next(
        i for i, node in enumerate(inlines) if node.node_id == span.end.leaf_id
    )
    assert inlines[end_index + 1].type == "terminal_citation"
    assert span.quote == "余额 HKD 10.00"
    assert GuardianAgent().validate(answer).is_valid is True


def test_citation_after_hard_break_binds_before_break() -> None:
    run = AttributionRun.open(run_id="run-hard-break-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-hard-break-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出趋势",
                display_value="支出趋势稳定",
                source_revision="ledger-v1",
                locator="spending/trend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"支出趋势保持稳定。  \n[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    paragraph = answer.document.blocks[0]
    inline_types = [inline.type for inline in paragraph.inlines]
    assert inline_types.index("terminal_citation") < inline_types.index("hard_break")
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.citation_groups) == 1
    assert not [
        issue
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert GuardianAgent().validate(answer).is_valid is True


def test_standalone_citation_paragraph_is_warning_not_turn_failure() -> None:
    run = AttributionRun.open(run_id="run-detached-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-detached-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出趋势",
                display_value="支出趋势稳定",
                source_revision="ledger-v1",
                locator="spending/trend",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"支出趋势保持稳定。\n\n[cite:{handle.alias}]",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "支出趋势保持稳定。"
    assert len(answer.document.blocks) == 1
    detached = [
        issue
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


def test_selected_value_marker_inserts_the_producer_display() -> None:
    run = AttributionRun.open(run_id="run-detached-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-detached-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    answer = AnswerAttributor.compile(
        raw_markdown=f"支出是 [value:{handle.alias}]。",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "支出是 HKD 10.00。"
    assert len(answer.document.blocks) == 1
    assert [item.evidence_id for item in answer.attribution.evidence] == [
        handle.evidence_id
    ]
    assert not GuardianAgent().validate(answer).issues


def test_compiler_preserves_value_only_table_cell_structural_anchor() -> None:
    run = AttributionRun.open(run_id="run-table-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-table-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(f"| 指标 | 数值 |\n|---|---:|\n| 支出 | {annotated_value} |"),
        evidence=run.freeze(),
    )

    table = answer.document.blocks[0]
    assert table.type == "table"
    assert any(
        inline.type == "evidence_value"
        for row in table.rows
        for cell in row
        for inline in cell.inlines
    )
    assert not GuardianAgent().validate(answer).issues


def test_compiler_preserves_a_value_only_direct_answer() -> None:
    run = AttributionRun.open(run_id="run-direct-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-direct-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"{annotated_value}",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "HKD 10.00"
    assert len(answer.attribution.claims) == 1
    assert len(answer.attribution.edges) == 1
    assert not GuardianAgent().validate(answer).issues


def test_compiler_preserves_visible_value_only_list_item() -> None:
    run = AttributionRun.open(run_id="run-list-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-list-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"总结。\n\n- {annotated_value}",
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "总结。\n\nHKD 10.00"
    assert [block.type for block in answer.document.blocks] == ["paragraph", "list"]
    assert len(answer.attribution.edges) == 1
    assert not GuardianAgent().validate(answer).issues


def test_compiler_preserves_date_anchored_list_value() -> None:
    run = AttributionRun.open(run_id="run-list-date-value", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-list-date-value",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="7/27 支出",
                display_value="HKD 186.40",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("186.40"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07-27",
                ),
                source_revision="ledger-v1",
                locator="spending/2026-07-27",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"每日节奏\n\n- 7/27：{annotated_value}",  # noqa: RUF001
        evidence=run.freeze(),
    )

    assert answer.document.plain_text == "每日节奏\n\n7/27：HKD 186.40"  # noqa: RUF001
    assert len(answer.attribution.edges) == 1
    assert not GuardianAgent().validate(answer).issues


def test_citation_only_table_cell_is_warning_not_atomic_claim() -> None:
    run = AttributionRun.open(run_id="run-table-detached-cite", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-table-detached-cite",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="支出",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="spending/total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| 指标 | 数值 | 来源 |\n"
            "|---|---:|---|\n"
            f"| 支出 | {annotated_value} | [cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert len(answer.attribution.claims) == 1
    detached = [
        issue
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


def test_cited_arithmetic_cannot_create_formula_evidence() -> None:
    run = AttributionRun.open(run_id="run-auto-formula", session_id="session-a")
    handles = run.ingest_tool_result(
        call_id="call-auto-formula",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Gross spend",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="gross",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Travel spend",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="travel",
            ),
        ],
    )

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "扣除旅行后的支出为 HKD 80.00。"
            f"[cite:{handles[0].alias},{handles[1].alias}]"
        ),
        evidence=run.freeze(),
    )
    report = GuardianAgent().validate(answer)

    assert answer.document.plain_text == "扣除旅行后的支出为 HKD 80.00。"
    assert answer.attribution.formulas == ()
    assert all(
        assessment.status != "verified_derived"
        for assessment in answer.attribution.assessments
    )
    assert any(
        issue.code == "BARE_QUANTITY"
        for issue in GuardianAgent().validate(answer).issues
    )
    assert not any(
        binding.value_mention_ids
        for edge in answer.attribution.edges
        for binding in edge.bindings
    )
    assert report.is_valid is True, report.issues


def test_headings_table_headers_and_month_axes_are_not_claims() -> None:
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "## 1. 月度趋势\n\n"
            "| 月份 | 支出 |\n"
            "|---|---|\n"
            "| 4 月 | HKD 100 |\n"
            "| 5 月 | HKD 120 |"
        ),
        evidence=AttributionRun.open(
            run_id="run-structural", session_id="session-a"
        ).freeze(),
    )

    assert [claim.claim_text for claim in answer.attribution.claims] == [
        "[section: 1. 月度趋势; column: 支出; row: 4 月] HKD 100",
        "[section: 1. 月度趋势; column: 支出; row: 5 月] HKD 120",
    ]
    bare_surfaces = [
        issue.message
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert all("4" not in message and "5" not in message for message in bare_surfaces)


def test_guardian_uses_claim_spans_instead_of_reparsing_layout_ordinals() -> None:
    run = AttributionRun.open(
        run_id="run-structural-ordinal",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-income",
        tool_name="quant_get_income",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Income",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="income-v1",
                locator="income.total",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    attributed = AnswerAttributor.compile(
        raw_markdown=(f"**1. Income summary**\nIncome was {annotated_value}."),
        evidence=run.freeze(),
    )
    guardian = GuardianAgent().validate(attributed)

    assert all(issue.code != "BARE_QUANTITY" for issue in guardian.issues)
    assert guardian.is_valid is True

    unsupported = AnswerAttributor.compile(
        raw_markdown="**1. Income summary**\nIncome was HKD 99.00.",
        evidence=AttributionRun.open(
            run_id="run-structural-ordinal-unsupported",
            session_id="session-a",
        ).freeze(),
    )
    unsupported_guardian = GuardianAgent().validate(unsupported)
    bare_messages = [
        issue.message
        for issue in unsupported_guardian.issues
        if issue.code == "BARE_QUANTITY"
    ]

    assert bare_messages == [
        "Visible quantity 'HKD 99.00' is not owned by an evidence_value node."
    ]


@pytest.mark.parametrize("date_label", ["2026-07-05", "07-05", "02-29"])
def test_transaction_table_rank_date_and_card_last4_are_not_bare_quantities(
    date_label: str,
) -> None:
    run = AttributionRun.open(
        run_id="run-transaction-table",
        session_id="session-a",
    )
    handle = run.ingest_tool_result(
        call_id="call-transaction",
        tool_name="ledger_transactions_query",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Kiona Birdie dinner",
                display_value="HKD 1,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="items.0.amount",
            )
        ],
    )[0]

    annotated_value = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| # | 日期 | 描述 | 金额 | 账户 |\n"
            "|---:|---|---|---:|---|\n"
            f"| 1 | {date_label} | Kiona Birdie 晚餐 | "
            f"{annotated_value} | HSBC Mastercard ···3197[cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert all(
        issue.code != "BARE_QUANTITY"
        for issue in GuardianAgent().validate(answer).issues
    )


def test_date_column_does_not_hide_invalid_dates_or_unattributed_amounts() -> None:
    answer = AnswerAttributor.compile(
        raw_markdown=("| 日期 | 金额 |\n|---|---:|\n| 99-99 | 12 |\n| 07-05 | 7.05 |"),
        evidence=AttributionRun.open(
            run_id="run-date-column-boundary", session_id="session-a"
        ).freeze(),
    )
    quantities = [
        issue.message
        for issue in GuardianAgent().validate(answer).issues
        if issue.code == "BARE_QUANTITY"
    ]
    # The same unbound number twice in one claim has one diagnostic.
    assert len(quantities) == 3
    assert "Visible quantity '12' is not owned by an evidence_value node." in quantities
    assert (
        "Visible quantity '7.05' is not owned by an evidence_value node." in quantities
    )


def test_rank_column_does_not_exempt_financial_values_or_prose():
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| 排序 | 内容 |\n|---|---|\n| 1 | 档 1 |\n| 50 HKD | 档 100 HKD |"
        ),
        evidence=AttributionRun.open(run_id="rank", session_id="s").freeze(),
    )
    leaks = [
        i.message
        for i in GuardianAgent().validate(answer).issues
        if i.code == "BARE_QUANTITY"
    ]
    assert len(leaks) == 2
    assert any("50 HKD" in text for text in leaks)
    assert any("100 HKD" in text for text in leaks)


def test_markdown_library_preserves_alignment_tasks_and_math():
    answer = AnswerAttributor.compile(
        raw_markdown=(
            "##### Detail\n\n- [x] Checked\n- [ ] Pending\n\n"
            "| Left | Right |\n| :--- | ---: |\n| a | b |\n\n$$\nx+y\n$$"
        ),
        evidence=AttributionRun.open(
            run_id="markdown-library", session_id="markdown-library"
        ).freeze(),
    )
    heading, checklist, table, math = answer.document.blocks
    assert heading.level == 5
    assert [item.checked for item in checklist.items] == [True, False]
    assert [cell.alignment for cell in table.header] == ["left", "right"]
    assert [cell.alignment for cell in table.rows[0]] == ["left", "right"]
    assert math.type == "math_block"
    assert math.value.strip() == "x+y"
    assert "<input" not in answer.document.plain_text


@pytest.mark.parametrize(
    ("label", "bound"),
    [
        ("15 笔", True),
        ("15 筆", True),
        ("15 transactions", True),
        ("15 records", True),
        ("15", True),
        ("14 笔", False),
        ("-15 笔", False),
        ("15 HKD", False),
        ("15%", False),
        ("15 months", False),
    ],
)
def test_explicit_count_classifier_uses_typed_canonical_unit(label, bound):
    run = AttributionRun.open(run_id="typed-count", session_id="typed-count-session")
    (handle,) = run.ingest_tool_result(
        call_id="count-source",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Matched transaction count",
                display_value="15",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("15"),
                    dimension="count",
                    canonical_unit="count",
                    measure="transaction_count",
                    temporal_scope="2026-09",
                    entity_scope="ledger:example",
                ),
                source_revision="count-source-v1",
                locator="matched_count",
            ),
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Count [{label}](value:{handle.alias}).",
        evidence=run.freeze(),
    )
    report = GuardianAgent().validate(answer)
    assert report.checked_mention_count == int(bound)
    assert (
        "VALUE_LABEL_MISMATCH" not in {issue.code for issue in report.issues}
    ) == bound
    if bound:
        assert answer.attribution.evidence[0].quantity.temporal_scope == "2026-09"
        assert answer.attribution.evidence[0].quantity.entity_scope == "ledger:example"


def test_count_classifier_does_not_promote_an_untyped_scalar_to_count():
    from vestry.attribution.compiler import value_label_matches

    run = AttributionRun.open(run_id="scalar-count", session_id="scalar-count-session")
    run.ingest_tool_result(
        call_id="scalar-source",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Unqualified scalar",
                display_value="15",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("15"),
                    dimension="scalar",
                    canonical_unit="1",
                ),
                source_revision="scalar-source-v1",
                locator="scalar",
            ),
        ),
    )
    assert not value_label_matches("15 笔", run.freeze().evidence[0])
