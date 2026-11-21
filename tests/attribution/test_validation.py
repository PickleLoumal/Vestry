from __future__ import annotations

from decimal import Decimal

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    AttributionGraphSnapshot,
    CanonicalQuantity,
    DecimalExpressionFormulaRecord,
    EvidenceDraft,
    EvidenceValueInline,
)
from vestry.attribution.run import AttributionRun


def _quantity(value: str, *, currency: str = "HKD") -> CanonicalQuantity:
    return CanonicalQuantity(
        decimal_value=Decimal(value),
        dimension="currency",
        canonical_unit=currency,
        currency=currency,
    )


def _compile(
    *drafts: EvidenceDraft,
    markdown: str | None = None,
) -> tuple[AttributedAnswer, tuple[str, ...]]:
    run = AttributionRun.open(run_id="run-validation", session_id="session-validation")
    aliases: list[str] = []
    annotations: list[str] = []
    for index, draft in enumerate(drafts):
        handle = run.ingest_tool_result(
            call_id=f"call-{index}",
            tool_name="ledger",
            drafts=[draft],
        )[0]
        aliases.append(handle.alias)
        annotations.append(value_anchor(handle.alias, handle.display_value))
    answer = AnswerAttributor.compile(
        raw_markdown=markdown or "Values are " + ", ".join(annotations) + ".",
        evidence=run.freeze(),
    )
    return answer, tuple(aliases)


def _draft(
    label: str = "Balance",
    value: str = "10.00",
    *,
    display_value: str | None = None,
    locator: str | None = None,
) -> EvidenceDraft:
    return EvidenceDraft(
        source="ledger",
        kind="fact",
        label=label,
        display_value=display_value or f"HKD {value}",
        quantity=_quantity(value),
        source_revision="ledger-v7",
        locator=locator or f"accounts/{label.lower()}",
    )


def _replace_graph(
    answer: AttributedAnswer,
    **updates: object,
) -> AttributedAnswer:
    graph = answer.attribution
    values = graph.model_dump(exclude={"graph_hash"})
    values.update(updates)
    from vestry.attribution.contracts import EvidenceItem

    values["evidence"] = tuple(
        item if isinstance(item, EvidenceItem) else EvidenceItem.model_validate(item)
        for item in values["evidence"]
    )
    from vestry.attribution.contracts import DecimalExpressionFormulaRecord
    from vestry.attribution.identity import formula_record_id

    formulas = tuple(
        item
        if isinstance(item, DecimalExpressionFormulaRecord)
        else DecimalExpressionFormulaRecord.model_validate(item)
        for item in values["formulas"]
    )
    formula_ids = {item.formula_id: formula_record_id(item) for item in formulas}
    values["formulas"] = tuple(
        item.model_copy(update={"formula_id": formula_ids[item.formula_id]})
        for item in formulas
    )
    values["edges"] = tuple(
        edge.model_copy(
            update={"formula_id": formula_ids.get(edge.formula_id, edge.formula_id)}
        )
        if hasattr(edge, "model_copy")
        else {
            **edge,
            "formula_id": formula_ids.get(
                edge.get("formula_id"), edge.get("formula_id")
            ),
        }
        for edge in values["edges"]
    )
    replacement = AttributionGraphSnapshot.create(**values)
    return AttributedAnswer.model_construct(
        document=answer.document,
        attribution=replacement,
    )


def test_guardian_counts_value_mentions_without_redundant_sentence_citations() -> None:
    answer, aliases = _compile(_draft())
    annotation = value_anchor(aliases[0], answer.attribution.evidence[0].display_value)
    answer, _ = _compile(
        _draft(),
        markdown=f"First {annotation}. Again {annotation}.",
    )

    report = GuardianAgent().validate(answer)

    assert report.is_valid is True
    assert report.checked_mention_count == 2
    assert report.checked_citation_group_count == 0
    assert report.checked_claim_count == 2
    assert report.checked_formula_count == 0
    assert [issue for issue in report.issues if issue.severity == "error"] == []


def test_guardian_flags_every_bare_quantity_and_keeps_explicit_mentions() -> None:
    answer, aliases = _compile(_draft())
    annotation = value_anchor(aliases[0], answer.attribution.evidence[0].display_value)
    answer, _ = _compile(
        _draft(),
        markdown=(
            f"Verified {annotation}. "
            "The same value written raw is HKD 10.00, and HKD 10.40 is raw too."
        ),
    )

    report = GuardianAgent().validate(answer)

    leaks = [issue for issue in report.issues if issue.code == "BARE_QUANTITY"]
    assert report.is_valid is True
    assert len(leaks) == 2
    assert {issue.severity for issue in leaks} == {"warning"}
    assert all(
        any(value in issue.message for issue in leaks)
        for value in ("HKD 10.00", "HKD 10.40")
    )
    assert report.checked_mention_count == 1
    assert answer.document.plain_text.count("HKD 10.00") == 2


def test_guardian_accepts_unitless_display_for_typed_count_evidence() -> None:
    answer, _ = _compile(
        EvidenceDraft(
            source="ledger",
            kind="fact",
            label="Matched transaction count",
            display_value="5",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("5"),
                dimension="count",
                canonical_unit="count",
                measure="transaction_count",
            ),
            source_revision="ledger-v7",
            locator="transactions.matched_count",
        )
    )

    report = GuardianAgent().validate(answer)

    assert report.is_valid is True
    assert "QUANTITY_UNIT_MISMATCH" not in {issue.code for issue in report.issues}


def test_guardian_rejects_orphan_document_reference_in_constructed_payload() -> None:
    answer, _ = _compile(_draft())
    paragraph = answer.document.blocks[0]
    value_node = next(
        node for node in paragraph.inlines if node.type == "evidence_value"
    )
    orphan = EvidenceValueInline.model_construct(
        **{
            **value_node.model_dump(),
            "evidence_id": "ev_missing",
        }
    )
    bad_paragraph = paragraph.model_copy(
        update={
            "inlines": tuple(
                orphan if node.node_id == value_node.node_id else node
                for node in paragraph.inlines
            )
        }
    )
    bad_document = answer.document.model_copy(update={"blocks": (bad_paragraph,)})
    malformed = AttributedAnswer.model_construct(
        document=bad_document,
        attribution=answer.attribution,
    )

    report = GuardianAgent().validate(malformed)

    assert report.is_valid is False
    assert {issue.code for issue in report.issues} >= {
        "ORPHAN_EVIDENCE_REFERENCE",
        "MENTION_BINDING_MISMATCH",
    }


def test_guardian_requires_display_value_to_equal_canonical_quantity_identity() -> None:
    answer, _ = _compile(_draft(value="10000.00", display_value="HKD 10,001.00"))

    report = GuardianAgent().validate(answer)

    assert report.is_valid is False
    assert "QUANTITY_VALUE_MISMATCH" in {issue.code for issue in report.issues}


def test_guardian_rejects_evidence_source_revision_drift() -> None:
    answer, _ = _compile(_draft())
    span = answer.attribution.evidence_spans[0]
    drifted_span = span.model_construct(
        **{**span.model_dump(), "source_revision": "ledger-v8"}
    )
    malformed_graph = answer.attribution.model_construct(
        **{
            **answer.attribution.__dict__,
            "evidence_spans": (drifted_span,),
        }
    )
    malformed = AttributedAnswer.model_construct(
        document=answer.document,
        attribution=malformed_graph,
    )

    report = GuardianAgent().validate(malformed)

    assert report.is_valid is False
    assert "SOURCE_REVISION_MISMATCH" in {issue.code for issue in report.issues}


def test_guardian_evaluates_formula_with_exact_decimal_arithmetic() -> None:
    answer, _ = _compile(
        _draft("InputA", "10.00"),
        _draft("InputB", "5.00"),
        _draft("Output", "15.00"),
    )
    evidence_ids = tuple(item.evidence_id for item in answer.attribution.evidence)
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-add",
        output_evidence_id=evidence_ids[2],
        input_evidence_ids=evidence_ids[:2],
        expression="x0 + x1",
        evaluator_version="decimal-expression-v1",
    )
    calculation_output = answer.attribution.evidence[2].model_copy(
        update={"kind": "calculation"}
    )
    valid = _replace_graph(
        answer,
        evidence=(*answer.attribution.evidence[:2], calculation_output),
        formulas=(formula,),
    )

    valid_report = GuardianAgent().validate(valid)

    assert valid_report.is_valid is True
    assert valid_report.checked_formula_count == 1

    wrong_output = answer.attribution.evidence[2].model_copy(
        update={
            "kind": "calculation",
            "quantity": _quantity("15.01"),
            "display_value": "HKD 15.01",
            "presentation": None,
        }
    )
    mismatched = _replace_graph(
        answer,
        evidence=(*answer.attribution.evidence[:2], wrong_output),
        formulas=(formula,),
    )

    mismatch_report = GuardianAgent().validate(mismatched)

    assert mismatch_report.is_valid is False
    assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in mismatch_report.issues}


def test_guardian_formula_rounds_decimal_results_explicitly() -> None:
    days = _draft("Days", "30.00", display_value="30 day").model_copy(
        update={
            "quantity": CanonicalQuantity(
                decimal_value=Decimal("30"), dimension="duration", canonical_unit="day"
            )
        }
    )
    daily = _draft("Daily budget", "666.67", display_value="666.67 HKD/day").model_copy(
        update={"quantity": _quantity("666.67").model_copy(update={"per_unit": "day"})}
    )
    answer, _ = _compile(
        _draft("Budget", "20000.00"),
        days,
        daily,
    )
    budget_id, days_id, output_id = (
        item.evidence_id for item in answer.attribution.evidence
    )
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-rounded-division",
        output_evidence_id=output_id,
        input_evidence_ids=(budget_id, days_id),
        expression="round(x0 / x1, 2)",
        evaluator_version="decimal-expression-v1",
    )
    calculation_output = answer.attribution.evidence[2].model_copy(
        update={"kind": "calculation"}
    )
    rounded = _replace_graph(
        answer,
        evidence=(*answer.attribution.evidence[:2], calculation_output),
        formulas=(formula,),
    )

    report = GuardianAgent().validate(rounded)

    assert report.is_valid is True


def test_division_cannot_turn_period_totals_into_months() -> None:
    answer, _ = _compile(
        _draft("Cash", "50000"),
        _draft("Period spending", "12000"),
        EvidenceDraft(
            source="calc",
            kind="fact",
            label="Mislabeled coverage",
            display_value="4.17 month",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("4.166666666666666666666666667"),
                dimension="duration",
                canonical_unit="month",
            ),
            source_revision="calc-v1",
            locator="coverage",
        ),
    )
    cash, expense, output = answer.attribution.evidence
    output = output.model_copy(update={"kind": "calculation"})
    formula = DecimalExpressionFormulaRecord(
        formula_id="period-coverage",
        output_evidence_id=output.evidence_id,
        input_evidence_ids=(cash.evidence_id, expense.evidence_id),
        expression="x0/x1",
        evaluator_version="decimal-expression-v1",
    )
    report = GuardianAgent().validate(
        _replace_graph(answer, evidence=(cash, expense, output), formulas=(formula,))
    )
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" in {
        issue.code for issue in report.issues
    }


def test_unscaled_ratio_cannot_be_persisted_as_percent() -> None:
    answer, _ = _compile(
        _draft("Cash", "50000"),
        _draft("Spending", "12000"),
        EvidenceDraft(
            source="calc",
            kind="fact",
            label="Unscaled ratio",
            display_value="4.17%",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("4.166666666666666666666666667"),
                dimension="percentage",
                canonical_unit="percent",
            ),
            source_revision="calc-v1",
            locator="ratio",
        ),
    )
    cash, expense, output = answer.attribution.evidence
    output = output.model_copy(update={"kind": "calculation"})
    report = GuardianAgent().validate(
        _replace_graph(
            answer,
            evidence=(cash, expense, output),
            formulas=(
                DecimalExpressionFormulaRecord(
                    formula_id="unscaled-percent",
                    output_evidence_id=output.evidence_id,
                    input_evidence_ids=(cash.evidence_id, expense.evidence_id),
                    expression="x0/x1",
                    evaluator_version="decimal-expression-v1",
                ),
            ),
        )
    )
    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" in {
        issue.code for issue in report.issues
    }


def test_guardian_quantizes_formula_result_to_canonical_display_precision() -> None:
    answer, _ = _compile(
        _draft("Monthly dining", "4087.32"),
        _draft("Daily dining", "194.63"),
    )
    input_id, output_id = (item.evidence_id for item in answer.attribution.evidence)
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-canonical-rounded-division",
        output_evidence_id=output_id,
        input_evidence_ids=(input_id,),
        expression="x0 / 21",
        evaluator_version="decimal-expression-v1",
    )
    calculation_output = answer.attribution.evidence[1].model_copy(
        update={"kind": "calculation"}
    )
    rounded = _replace_graph(
        answer,
        evidence=(answer.attribution.evidence[0], calculation_output),
        formulas=(formula,),
    )

    report = GuardianAgent().validate(rounded)

    assert report.is_valid is True, report.issues

    wrong_output = calculation_output.model_copy(
        update={
            "quantity": _quantity("194.62"),
            "display_value": "HKD 194.62",
            "presentation": None,
        }
    )
    wrong = _replace_graph(
        answer,
        evidence=(answer.attribution.evidence[0], wrong_output),
        formulas=(formula,),
    )
    wrong_report = GuardianAgent().validate(wrong)
    assert "FORMULA_RESULT_MISMATCH" in {issue.code for issue in wrong_report.issues}


def test_additive_formula_scope_is_not_confused_with_quantity_identity() -> None:
    current_draft = _draft("Current month", "20.00")
    current_draft = current_draft.model_copy(
        update={
            "quantity": current_draft.quantity.model_copy(
                update={"temporal_scope": "2026-07"}
            )
        }
    )
    baseline_draft = _draft("Baseline month", "5.00")
    baseline_draft = baseline_draft.model_copy(
        update={
            "quantity": baseline_draft.quantity.model_copy(
                update={"temporal_scope": "2026-04/2026-06"}
            )
        }
    )
    output_draft = _draft("Difference", "15.00")
    output_draft = output_draft.model_copy(
        update={
            "quantity": output_draft.quantity.model_copy(
                update={"temporal_scope": "comparison"}
            )
        }
    )
    answer, _ = _compile(
        current_draft,
        baseline_draft,
        output_draft,
    )
    current, baseline, output = answer.attribution.evidence
    output = output.model_copy(update={"kind": "calculation"})
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-cross-period-difference",
        output_evidence_id=output.evidence_id,
        input_evidence_ids=(current.evidence_id, baseline.evidence_id),
        expression="x0 - x1",
        evaluator_version="decimal-expression-v1",
    )
    scoped = _replace_graph(
        answer,
        evidence=(current, baseline, output),
        formulas=(formula,),
    )

    report = GuardianAgent().validate(scoped)

    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in {
        issue.code for issue in report.issues
    }
    assert report.is_valid is True, report.issues


def test_growth_formula_allows_same_currency_difference_to_become_percentage() -> None:
    answer, _ = _compile(
        _draft("Q2 income", "143000.00"),
        _draft("Q1 income", "126000.00"),
        EvidenceDraft(
            source="calc",
            kind="fact",
            label="Income growth",
            display_value="13.49%",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("13.49"),
                dimension="percentage",
                canonical_unit="percent",
            ),
            source_revision="calc-v1",
            locator="results.0.computed",
        ),
    )
    q2_income, q1_income, growth = answer.attribution.evidence
    growth = growth.model_copy(update={"kind": "calculation"})
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-quarterly-income-growth",
        output_evidence_id=growth.evidence_id,
        input_evidence_ids=(q2_income.evidence_id, q1_income.evidence_id),
        expression="(x0 - x1) / x1 * 100",
        evaluator_version="decimal-expression-v1",
    )
    attributed = _replace_graph(
        answer,
        evidence=(q2_income, q1_income, growth),
        formulas=(formula,),
    )

    report = GuardianAgent().validate(attributed)

    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" not in {
        issue.code for issue in report.issues
    }
    assert report.is_valid is True, report.issues


def test_formula_rejects_currency_difference_mislabeled_as_percentage() -> None:
    answer, _ = _compile(
        _draft("Q2 income", "143000.00"),
        _draft("Q1 income", "126000.00"),
        EvidenceDraft(
            source="calc",
            kind="fact",
            label="Mislabeled difference",
            display_value="17000.00%",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("17000.00"),
                dimension="percentage",
                canonical_unit="percent",
            ),
            source_revision="calc-v1",
            locator="results.0.computed",
        ),
    )
    q2_income, q1_income, output = answer.attribution.evidence
    output = output.model_copy(update={"kind": "calculation"})
    attributed = _replace_graph(
        answer,
        evidence=(q2_income, q1_income, output),
        formulas=(
            DecimalExpressionFormulaRecord(
                formula_id="formula-mislabeled-difference",
                output_evidence_id=output.evidence_id,
                input_evidence_ids=(q2_income.evidence_id, q1_income.evidence_id),
                expression="x0 - x1",
                evaluator_version="decimal-expression-v1",
            ),
        ),
    )

    report = GuardianAgent().validate(attributed)

    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" in {
        issue.code for issue in report.issues
    }


def test_formula_rejects_addition_across_different_currencies() -> None:
    usd = _draft("USD income", "126000.00", display_value="USD 126,000.00")
    usd = usd.model_copy(update={"quantity": _quantity("126000.00", currency="USD")})
    answer, _ = _compile(
        _draft("HKD income", "143000.00"),
        usd,
        _draft("Invalid total", "269000.00"),
    )
    hkd_income, usd_income, output = answer.attribution.evidence
    output = output.model_copy(update={"kind": "calculation"})
    attributed = _replace_graph(
        answer,
        evidence=(hkd_income, usd_income, output),
        formulas=(
            DecimalExpressionFormulaRecord(
                formula_id="formula-mixed-currency-total",
                output_evidence_id=output.evidence_id,
                input_evidence_ids=(hkd_income.evidence_id, usd_income.evidence_id),
                expression="x0 + x1",
                evaluator_version="decimal-expression-v1",
            ),
        ),
    )

    report = GuardianAgent().validate(attributed)

    assert "FORMULA_QUANTITY_IDENTITY_MISMATCH" in {
        issue.code for issue in report.issues
    }


def test_guardian_rejects_formula_cycles_and_incomplete_input_use() -> None:
    answer, _ = _compile(
        _draft("A", "10.00"),
        _draft("B", "5.00"),
        _draft("C", "15.00"),
    )
    a, b, c = (item.evidence_id for item in answer.attribution.evidence)
    cyclic = (
        DecimalExpressionFormulaRecord(
            formula_id="formula-a",
            output_evidence_id=a,
            input_evidence_ids=(b,),
            expression="x0 + 5",
            evaluator_version="decimal-expression-v1",
        ),
        DecimalExpressionFormulaRecord(
            formula_id="formula-b",
            output_evidence_id=b,
            input_evidence_ids=(a,),
            expression="x0 - 5",
            evaluator_version="decimal-expression-v1",
        ),
        DecimalExpressionFormulaRecord(
            formula_id="formula-c",
            output_evidence_id=c,
            input_evidence_ids=(a, b),
            expression="x0 + 5",
            evaluator_version="decimal-expression-v1",
        ),
    )
    calculation_evidence = tuple(
        item.model_copy(update={"kind": "calculation"})
        for item in answer.attribution.evidence
    )
    malformed = _replace_graph(
        answer,
        evidence=calculation_evidence,
        formulas=cyclic,
    )

    report = GuardianAgent().validate(malformed)

    assert report.is_valid is False
    codes = {issue.code for issue in report.issues}
    assert "FORMULA_CYCLE" in codes
    assert "FORMULA_UNUSED_INPUT" in codes


def test_guardian_formula_evaluator_rejects_calls_and_attributes() -> None:
    answer, _ = _compile(
        _draft("Input", "10.00"),
        _draft("Output", "10.00"),
    )
    input_id, output_id = (item.evidence_id for item in answer.attribution.evidence)
    formula = DecimalExpressionFormulaRecord(
        formula_id="formula-unsafe",
        output_evidence_id=output_id,
        input_evidence_ids=(input_id,),
        expression="__import__('os').system('id') or x0",
        evaluator_version="decimal-expression-v1",
    )
    calculation_output = answer.attribution.evidence[1].model_copy(
        update={"kind": "calculation"}
    )
    malformed = _replace_graph(
        answer,
        evidence=(answer.attribution.evidence[0], calculation_output),
        formulas=(formula,),
    )

    report = GuardianAgent().validate(malformed)

    assert report.is_valid is False
    assert "FORMULA_EVALUATION_ERROR" in {issue.code for issue in report.issues}


def test_guardian_rejects_currency_unit_identity_mismatch_without_coercion() -> None:
    answer, _ = _compile(_draft())
    item = answer.attribution.evidence[0]
    invalid_quantity = CanonicalQuantity.model_construct(
        decimal_value=Decimal("10.00"),
        dimension="currency",
        canonical_unit="USD",
        currency="HKD",
    )
    bad_evidence = item.model_copy(update={"quantity": invalid_quantity})
    malformed = _replace_graph(answer, evidence=(bad_evidence,))

    report = GuardianAgent().validate(malformed)

    assert report.is_valid is False
    assert "QUANTITY_UNIT_MISMATCH" in {issue.code for issue in report.issues}


def test_guardian_does_not_guess_ambiguous_currency_symbols() -> None:
    answer, _ = _compile(_draft(display_value="$10.00"))

    report = GuardianAgent().validate(answer)

    assert report.is_valid is False
    assert "QUANTITY_UNIT_MISMATCH" in {issue.code for issue in report.issues}


def test_guardian_does_not_treat_distinct_time_scales_as_compatible() -> None:
    duration = EvidenceDraft(
        source="calc",
        kind="fact",
        label="Runway",
        display_value="12 months",
        quantity=CanonicalQuantity(
            decimal_value=Decimal("12"),
            dimension="duration",
            canonical_unit="years",
        ),
        source_revision="calc-v1",
        locator="runway/duration",
    )
    answer, _ = _compile(duration)

    report = GuardianAgent().validate(answer)

    assert report.is_valid is False
    assert "QUANTITY_UNIT_MISMATCH" in {issue.code for issue in report.issues}


def test_exact_ratio_display_does_not_bypass_quantity_identity_validation():
    # Exact typography must not be the reason invalid dimensional claims fail.
    for dimension, unit in (("duration", "month"), ("percentage", "percent")):
        output_draft = EvidenceDraft(
            source="calc",
            kind="fact",
            label="Mislabeled ratio",
            display_value="4 month" if dimension == "duration" else "4%",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("4"),
                dimension=dimension,
                canonical_unit=unit,
            ),
            source_revision="calc-v1",
            locator="ratio",
        )
        answer, _ = _compile(_draft("Cash", "8"), _draft("Spending", "2"), output_draft)
        cash, expense, output = answer.attribution.evidence
        report = GuardianAgent().validate(
            _replace_graph(
                answer,
                evidence=(
                    cash,
                    expense,
                    output.model_copy(update={"kind": "calculation"}),
                ),
                formulas=(
                    DecimalExpressionFormulaRecord(
                        formula_id="exact-mislabeled-ratio",
                        output_evidence_id=output.evidence_id,
                        input_evidence_ids=(cash.evidence_id, expense.evidence_id),
                        expression="x0/x1",
                        evaluator_version="decimal-expression-v1",
                    ),
                ),
            )
        )
        assert {issue.code for issue in report.issues} == {
            "FORMULA_QUANTITY_IDENTITY_MISMATCH"
        }


def test_guardian_reports_actual_mention_check_progress() -> None:
    answer, _ = _compile(_draft("One"), _draft("Two", value="20.00"))
    progress = []
    report = GuardianAgent().validate(
        answer, on_progress=lambda checked, total: progress.append((checked, total))
    )
    assert report.checked_mention_count == 2
    assert progress == [(0, 2), (1, 2), (2, 2)]
