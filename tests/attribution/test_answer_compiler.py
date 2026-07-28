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


def test_repeated_exact_quantity_reuses_the_established_value_binding() -> None:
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

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    paragraph = compiled.document.blocks[0]
    mentions = [
        inline for inline in paragraph.inlines if inline.type == "evidence_value"
    ]
    assert len(mentions) == 2
    assert {mention.evidence_id for mention in mentions} == {handle.evidence_id}
    assert len(compiled.attribution.citation_groups) == 2
    assert all(
        assessment.status == "verified_direct"
        for assessment in compiled.attribution.assessments
    )


def test_repeated_count_reuses_the_established_value_binding() -> None:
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
                ),
                source_revision="ledger-v1",
                locator="matched_count",
            )
        ],
    )[0]

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"查询返回 [value:{handle.alias}] 笔记录。证据审计仍为 10 笔。"
        ),
        evidence=run.freeze(),
    )

    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
    assert compiled.document.plain_text.count("10") == 2


def test_bare_quantity_binding_reuses_context_but_rejects_conflicting_scope() -> None:
    run = AttributionRun.open(run_id="run-scoped-binding", session_id="session-a")
    social, dining = run.ingest_tool_result(
        call_id="call-budget",
        tool_name="budget_execution_analysis",
        drafts=tuple(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label=f"{scope} spending",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope=scope,
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator=f"categories.{scope}",
            )
            for scope in ("社交", "餐饮")
        ),
    )
    run.ingest_tool_result(
        call_id="call-budget-unique",
        tool_name="budget_execution_analysis",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="社交 remaining budget",
                display_value="HKD 200.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("200.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="社交",
                    temporal_scope="2026-07",
                ),
                source_revision="budget-v1",
                locator="categories.社交.remaining",
            ),
        ),
    )
    raw_markdown = "2026-07 社交: HKD 100.00\n未标注: HKD 100.00\n餐饮: HKD 200.00"

    compiled = AnswerAttributor.compile(
        raw_markdown=raw_markdown,
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == raw_markdown
    assert {item.evidence_id for item in compiled.attribution.evidence} == {
        social.evidence_id
    }
    assert dining.evidence_id not in {
        item.evidence_id for item in compiled.attribution.evidence
    }
    assert [issue.code for issue in compiled.attribution.issues] == ["BARE_QUANTITY"]


def test_repeated_rounded_currency_copy_renders_canonical_value_binding() -> None:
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

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"月均 [value:{handle.alias}]。后文按月均 4,780 制定预算。摘要再写约 4.8K。"
        ),
        evidence=run.freeze(),
    )

    assert compiled.document.plain_text == (
        "月均 4,779.92 HKD。后文按月均 4,779.92 HKD 制定预算。摘要再写约 4,779.92 HKD。"
    )
    assert len(compiled.attribution.citation_groups) == 3
    assert not [
        issue for issue in compiled.attribution.issues if issue.code == "BARE_QUANTITY"
    ]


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

    compiled = AnswerAttributor.compile(
        raw_markdown=(
            f"餐饮 [value:{handles[0].alias}]，旅行 [value:{handles[1].alias}]。"  # noqa: RUF001
            "后文只写 HKD 100.00。"
        ),
        evidence=run.freeze(),
    )

    assert (
        len(
            [
                issue
                for issue in compiled.attribution.issues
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
    paragraph = compiled.document.blocks[0]
    assert [inline.type for inline in paragraph.inlines][-1] == "terminal_citation"
    assert compiled.attribution.edges[0].relation == "supports"
    assert compiled.attribution.assessments[0].status == "verified_direct"
    assert compiled.attribution.assessments[1].status == "unsupported"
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
    assert joint.attribution.edges[0].support_mode == "derived"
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
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"## 4. Heading — [value:{handle.alias}] (7 月 9 日) "
            f"[cite:{handle.alias}]\n\n"
            f"First [value:{handle.alias}].  \nSecond line.\n\n"
            f"| Amount |\n| --- |\n| [value:{handle.alias}] |"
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
    assert all(issue.code != "BARE_QUANTITY" for issue in answer.attribution.issues)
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
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"支出是 [value:{handle.alias}]。[cite:{handle.alias}]"
            f"余额也是 [value:{handle.alias}]。"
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
        for issue in answer.attribution.issues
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
        for issue in answer.attribution.issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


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

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| 指标 | 数值 | 来源 |\n"
            "|---|---:|---|\n"
            f"| 支出 | [value:{handle.alias}] | [cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert len(answer.attribution.claims) == 1
    detached = [
        issue
        for issue in answer.attribution.issues
        if issue.code == "DETACHED_CITATION_MARKER"
    ]
    assert len(detached) == 1
    assert detached[0].severity == "warning"
    assert GuardianAgent().validate(answer).is_valid is True


def test_compiler_materializes_unique_cited_arithmetic_as_formula_evidence() -> None:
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
    assert len(answer.attribution.formulas) == 1
    assert answer.attribution.formulas[0].expression == "x0 - x1"
    assert answer.attribution.assessments[0].status == "verified_derived"
    assert not [
        issue for issue in answer.attribution.issues if issue.code == "BARE_QUANTITY"
    ]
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
        "HKD 100",
        "HKD 120",
    ]
    bare_surfaces = [
        issue.message
        for issue in answer.attribution.issues
        if issue.code == "BARE_QUANTITY"
    ]
    assert all("4" not in message and "5" not in message for message in bare_surfaces)


def test_transaction_table_rank_date_and_card_last4_are_not_bare_quantities() -> None:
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

    answer = AnswerAttributor.compile(
        raw_markdown=(
            "| # | 日期 | 描述 | 金额 | 账户 |\n"
            "|---:|---|---|---:|---|\n"
            "| 1 | 2026-07-05 | Kiona Birdie 晚餐 | "
            f"[value:{handle.alias}] | HSBC Mastercard ···3197[cite:{handle.alias}] |"
        ),
        evidence=run.freeze(),
    )

    assert all(issue.code != "BARE_QUANTITY" for issue in answer.attribution.issues)
