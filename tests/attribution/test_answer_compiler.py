from __future__ import annotations

from decimal import Decimal

from vestry.agents.guardian import GuardianAgent
from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)


def test_value_alias_compiles_to_typed_ast_and_preserves_each_mention() -> None:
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

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"**Balance: [value:{handle.alias}].** Again [value:{handle.alias}]."
        ),
        evidence=run.freeze(),
    )

    paragraph = compiled.document.blocks[0]
    evidence_nodes = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    assert len(evidence_nodes) == 2
    assert evidence_nodes[0].mention_id != evidence_nodes[1].mention_id
    assert evidence_nodes[0].evidence_id == handle.evidence_id
    assert evidence_nodes[0].marks == ("strong",)
    assert "[value:" not in compiled.document.plain_text
    assert compiled.document.plain_text.count("HKD 10,000.00") == 2
    assert len(compiled.attribution.claims) == 2
    assert len(compiled.attribution.edges) == 2


def test_bare_quantity_is_flagged_even_when_the_same_evidence_is_cited_elsewhere() -> (
    None
):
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

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"Verified value: [value:{handle.alias}]. An uncited copy is HKD 10,000.00."
        ),
        evidence=run.freeze(),
    )

    leaks = [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert len(leaks) == 1
    assert leaks[0].claim_id == compiled.attribution.claims[1].claim_id
    assert "HKD 10,000.00" in leaks[0].message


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

    compiled = AnswerAttributor.compile(
        raw_markdown=f"  本月支出为 [value:{handle.alias}]。",
        evidence=run.freeze(),
    )

    claim = compiled.attribution.claims[0]
    span = compiled.attribution.answer_spans[0]
    assert claim.claim_text == "本月支出为 HKD 40,000.00。"
    assert span.quote == claim.claim_text
    assert span.start.utf8_offset == 0
    assert span.end.utf8_offset == len("。".encode())


def test_causal_sentence_is_split_into_atomic_claims_without_support_bleed() -> None:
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

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"本月支出为 [value:{handle.alias}]，因此现金流压力比上月明显增加。"  # noqa: RUF001
        ),
        evidence=run.freeze(),
    )

    assert [claim.claim_text for claim in compiled.attribution.claims] == [
        "本月支出为 HKD 40,000.00，",  # noqa: RUF001
        "因此现金流压力比上月明显增加。",
    ]
    assert compiled.attribution.assessments[0].status == "verified_direct"
    assert compiled.attribution.assessments[1].status == "unsupported"
    assert compiled.attribution.assessments[1].edge_ids == ()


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

    compiled = AnswerAttributor.compile(
        raw_markdown=f"Projected runway is [value:{handle.alias}].",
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
    compiled = AnswerAttributor.compile(
        raw_markdown=f"Net worth is [value:{handles[2].alias}].",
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
            f"Net worth [value:{handles[2].alias}] uses assets "
            f"[value:{handles[0].alias}]."
        ),
        evidence=snapshot,
    )
    joint_report = GuardianAgent().validate(joint)
    assert joint.attribution.edges[0].support_mode == "joint"
    assert joint.attribution.assessments[0].status == "verified_derived"
    assert joint_report.is_valid is True, joint_report.issues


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
    answer = AnswerAttributor.compile(
        raw_markdown=f"Double assets are [value:{imported[0].alias}].",
        evidence=snapshot,
    )

    assert len(imported) == 1
    assert {item.evidence_id for item in snapshot.evidence} == {
        handles[0].evidence_id,
        handles[1].evidence_id,
    }
    assert snapshot.formulas[0].input_evidence_ids == (handles[0].evidence_id,)
    assert GuardianAgent().validate(answer).is_valid is True
