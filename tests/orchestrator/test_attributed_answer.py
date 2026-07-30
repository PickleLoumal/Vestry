from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    CanonicalLiteral,
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.references import ModelEvidenceRecordIndex
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_scheduler import (
    ScheduledTurnResult,
    SchedulerToolResult,
)
from vestry.orchestrator.tools.attributed_answer import (
    SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME,
    attributed_answer_tool_def,
    bind_attributed_answer_handler,
    validate_attributed_answer,
)
from vestry.runtime.loop.model_loop import _scheduled_turn_transition


def _run_with_amount() -> tuple[AttributionRun, str, str]:
    run = AttributionRun.open(
        run_id="run-attributed-answer",
        session_id="session-attributed-answer",
    )
    handle = run.ingest_tool_result(
        call_id="call-balance",
        tool_name="quant_get_balance",
        drafts=(
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Net worth",
                display_value="HKD 89,062.01",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("89062.01"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-07-29",
                    entity_scope="ledger",
                    measure="net_worth",
                    aggregation="snapshot",
                ),
                source_revision="balance-v1",
                locator="net_worth.amount",
            ),
        ),
    )[0]
    return run, "v1", handle.alias


def _run_with_literal() -> tuple[AttributionRun, str, str]:
    run = AttributionRun.open(
        run_id="run-attributed-literal",
        session_id="session-attributed-literal",
    )
    handle = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Transaction date",
                display_value="2026-07-05",
                literal=CanonicalLiteral(
                    lexical_value="2026-07-05",
                    datatype="date",
                    semantic_key=LiteralSemanticKey(
                        field_id="transaction_date",
                        entity_id="transaction:tx-1",
                        period_id="2026-07-05",
                    ),
                ),
                source_revision="transactions-v1",
                locator="items.0.transaction_date",
            ),
        ),
    )[0]
    return run, "v1", handle.alias


def _run_with_transaction_record(
    *,
    record_count: int = 1,
) -> tuple[AttributionRun, tuple[str, ...]]:
    run = AttributionRun.open(
        run_id="run-attributed-record",
        session_id="session-attributed-record",
    )
    required_field_ids = ["transaction_date", "description", "amount"]

    def metadata(
        record_id: str,
        field_id: str,
        field_label: str,
        field_order: int,
    ) -> dict:
        return {
            AUTHORING_RECORD_METADATA_KEY: {
                "schema_id": "ledger.transaction.v1",
                "record_id": record_id,
                "field_id": field_id,
                "field_label": field_label,
                "field_order": field_order,
                "required_field_ids": required_field_ids,
                "collection_id": "query-1",
                "collection_label": "Kiona",
            }
        }

    drafts: list[EvidenceDraft] = []
    for index in range(record_count):
        record_id = f"tx-{index + 1}"
        transaction_date = f"2026-07-{index + 5:02d}"
        description = f"Kiona activity {index + 1}"
        amount = Decimal(1000 + index)
        drafts.extend(
            (
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label="Transaction date",
                    display_value=transaction_date,
                    literal=CanonicalLiteral(
                        lexical_value=transaction_date,
                        datatype="date",
                        semantic_key=LiteralSemanticKey(
                            field_id="transaction_date",
                            entity_id=f"transaction:{record_id}",
                            period_id=transaction_date,
                        ),
                    ),
                    source_revision="transactions-v1",
                    locator=f"items.{index}.transaction_date",
                    metadata=metadata(
                        record_id,
                        "transaction_date",
                        "Date",
                        0,
                    ),
                ),
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label="Transaction description",
                    display_value=description,
                    literal=CanonicalLiteral(
                        lexical_value=description,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="description",
                            entity_id=f"transaction:{record_id}",
                            period_id=transaction_date,
                        ),
                    ),
                    source_revision="transactions-v1",
                    locator=f"items.{index}.description",
                    metadata=metadata(
                        record_id,
                        "description",
                        "Description",
                        1,
                    ),
                ),
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label="Transaction amount",
                    display_value=f"HKD {amount:,.2f}",
                    quantity=CanonicalQuantity(
                        decimal_value=amount,
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                        temporal_scope=transaction_date,
                        entity_scope=f"transaction:{record_id}",
                        measure="transaction_amount",
                    ),
                    source_revision="transactions-v1",
                    locator=f"items.{index}.amount",
                    metadata=metadata(
                        record_id,
                        "amount",
                        "Amount",
                        2,
                    ),
                ),
            )
        )

    handles = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=tuple(drafts),
    )
    return run, tuple(handle.alias for handle in handles)


def _run_with_dimensionally_invalid_formula() -> tuple[AttributionRun, str, str]:
    run = AttributionRun.open(
        run_id="run-invalid-formula",
        session_id="session-invalid-formula",
    )
    drafts = (
        EvidenceDraft(
            source="ledger",
            kind="fact",
            label="First transaction",
            display_value="HKD 10.00",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("10"),
                dimension="currency",
                canonical_unit="HKD",
                currency="HKD",
                measure="transaction_amount",
            ),
            source_revision="transactions-v1",
            locator="items.0.amount",
        ),
        EvidenceDraft(
            source="ledger",
            kind="fact",
            label="Second transaction",
            display_value="HKD 20.00",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("20"),
                dimension="currency",
                canonical_unit="HKD",
                currency="HKD",
                measure="transaction_amount",
            ),
            source_revision="transactions-v1",
            locator="items.1.amount",
        ),
        EvidenceDraft(
            source="ledger",
            kind="calculation",
            label="Transaction total",
            display_value="HKD 30.00",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("30"),
                dimension="currency",
                canonical_unit="HKD",
                currency="HKD",
                measure="transaction_amount_total",
            ),
            source_revision="transactions-v1",
            locator="totals.0.amount",
            derivation=EvidenceDerivationDraft(
                expression="x0 + x1",
                inputs=(
                    EvidenceDerivationInput(locator="items.0.amount"),
                    EvidenceDerivationInput(locator="items.1.amount"),
                ),
            ),
        ),
    )
    handles = run.ingest_tool_result(
        call_id="call-transactions",
        tool_name="ledger_transactions_query",
        drafts=drafts,
    )
    return run, "v3", handles[-1].alias


def test_accepts_explicit_current_run_value_and_preserves_list_ordinal() -> None:
    run, reference, alias = _run_with_amount()
    markdown = f"2. 净资产为 [value:{alias}]。"

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"\n2. 净资产为 {{{{{reference}}}}}。\n",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "accepted"
    assert result["answer_markdown"] == markdown
    assert (
        result["validation"]["authoring_contract"]
        == "atomic_typed_blocks_v1"
    )
    assert result["validation"]["placeholder_count"] == 1
    assert result["validation"]["claim_coverage"] == "1"
    assert result["validation"]["evidence_value_mention_count"] == 1


def test_rejects_bare_quantity_without_unique_value_recovery() -> None:
    run, _reference, _alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "净资产为 HKD 89,062.01。"}
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "ATTRIBUTION_ISSUES_REMAIN"}]
    assert result["details"]["issue_counts"] == {"BARE_QUANTITY": 1}
    assert result["details"]["affected_claims"] == ["净资产为 HKD 89,062.01。"]


def test_bare_quantity_feedback_is_local_and_actionable_without_guessing() -> None:
    run, reference, _alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"近6个月净资产为 {{{{{reference}}}}}。",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["details"]["issue_counts"] == {"BARE_QUANTITY": 1}
    assert result["details"]["diagnostics"] == [
        {
            "code": "BARE_QUANTITY",
            "message": (
                "Visible quantity '6个月' is not owned by an evidence_value node."
            ),
            "claim_text": "近6个月净资产为 HKD 89,062.01。",
        }
    ]
    assert "{{vN}}" in result["instruction"]
    assert "no current-run ref" in result["instruction"]
    assert "without digits" in result["instruction"]


def test_accepts_server_realized_typed_literal_as_an_exact_table_cell() -> None:
    run, reference, alias = _run_with_literal()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"| 日期 |\n|---|\n| {{{{{reference}}}}} |",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "accepted"
    assert result["answer_markdown"] == f"| 日期 |\n|---|\n| [value:{alias}] |"
    assert result["validation"]["claim_coverage"] == "1"
    assert result["validation"]["evidence_value_mention_count"] == 1


def test_rejects_copied_exact_literal_instead_of_guessing_its_binding() -> None:
    run, reference, _alias = _run_with_literal()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": "| 日期 |\n|---|\n| 2026-07-05 |",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "UNBOUND_EXACT_LITERAL"}]
    assert result["details"]["reference"] == reference


def test_rejects_prose_only_answer_when_claim_coverage_has_zero_denominator() -> None:
    run, _reference, _alias = _run_with_literal()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "最近有一些共同活动记录。"}
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "ATTRIBUTION_BINDING_REQUIRED"}]
    assert result["details"]["coverage_denominator"] == 0


def test_rejects_heading_only_answer_with_no_atomic_claims() -> None:
    run, _reference, _alias = _run_with_literal()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "## Conclusion: none"}
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "ATTRIBUTION_BINDING_REQUIRED"}]
    assert result["details"] == {
        "claim_count": 0,
        "placeholder_count": 0,
        "coverage_denominator": 0,
    }


def test_claim_coverage_rejection_identifies_only_unsupported_verifiable_claims() -> (
    None
):
    run, reference, _alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": (
                        f"净资产为 {{{{{reference}}}}}。"
                        f"净资产仍然健康。{{{{cite:{reference}}}}}"
                        "这提醒我们保持谨慎。"
                    ),
                },
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "CLAIM_COVERAGE_BELOW_THRESHOLD"}]
    assert result["details"]["numerator"] == 1
    assert result["details"]["denominator"] == 2
    assert result["details"]["coverage"] == "0.5"
    assert result["details"]["unsupported_claim_count"] == 1
    assert result["details"]["unsupported_claims"] == [
        {
            "claim_id": "run-attributed-answer:claim:0002",
            "claim_text": "净资产仍然健康。",
        }
    ]
    assert "保持谨慎" not in str(result["details"]["unsupported_claims"])


def test_rejects_unknown_ref_without_exposing_validation_trace() -> None:
    run, _reference, _alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "净资产为 {{v999}}。"}
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "UNKNOWN_CURRENT_RUN_REF"}]
    assert result["details"] == {
        "block_index": 0,
        "placeholder_index": 0,
        "reference": "v999",
    }
    assert "ValidationError" not in str(result)
    assert "answer_units" not in str(result)


def test_rejects_server_owned_marker_syntax_inside_template() -> None:
    run, _reference, alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"净资产为 [value:{alias}]。",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "INVALID_TEMPLATE_TEXT"}]
    assert result["details"] == {"block_index": 0, "placeholder_index": 0}


def test_rejects_raw_short_ref_inside_template_text() -> None:
    run, _reference, _alias = _run_with_amount()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "净资产为 v1。"}
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "INVALID_TEMPLATE_TEXT"}]
    assert result["details"] == {"block_index": 0, "placeholder_index": 0}


def test_terminal_schema_exposes_only_atomic_delexicalized_blocks() -> None:
    schema = attributed_answer_tool_def().input_schema

    assert set(schema["properties"]) == {"blocks"}
    schema_text = str(schema)
    assert "answer_markdown" not in schema_text
    assert "e_[a-f0-9]" not in schema_text
    assert "{{vN}}" in schema_text
    assert "{{cite:vN,vM}}" in schema_text
    assert "record_table" in schema_text
    assert "{{table:tN}}" not in schema_text
    assert "table_id" not in schema_text
    assert "uniqueItems" not in schema_text


def test_server_expands_one_record_ref_into_all_canonical_child_bindings() -> None:
    run, aliases = _run_with_transaction_record()
    records = ModelEvidenceRecordIndex.from_snapshot(run.freeze())

    assert tuple(records.record_by_reference) == ("r1",)
    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "### Kiona"},
                {"kind": "record_table", "record_refs": ["r1"]},
            ],
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "accepted"
    assert result["answer_markdown"] == (
        "### Kiona\n\n"
        "| Date | Description | Amount |\n"
        "| --- | --- | --- |\n"
        f"| [value:{aliases[0]}] | [value:{aliases[1]}] | "
        f"[value:{aliases[2]}] |"
    )
    assert result["validation"]["placeholder_count"] == 3
    assert result["validation"]["answer_block_count"] == 2
    assert result["validation"]["record_table_count"] == 1
    assert result["validation"]["selected_record_count"] == 1
    assert result["validation"]["evidence_value_mention_count"] == 3
    assert result["validation"]["claim_coverage"] == "1"


def test_server_owns_record_table_block_boundaries() -> None:
    run, _aliases = _run_with_transaction_record(record_count=3)
    snapshot = run.freeze()
    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "### First"},
                {"kind": "record_table", "record_refs": ["r1"]},
                {"kind": "markdown", "template": "### Second"},
                {"kind": "record_table", "record_refs": ["r2"]},
                {"kind": "markdown", "template": "### Third"},
                {"kind": "record_table", "record_refs": ["r3"]},
                {"kind": "markdown", "template": "### Summary"},
            ],
        },
        snapshot=snapshot,
    )

    assert result["status"] == "accepted"
    attributed = AnswerAttributor.compile(
        raw_markdown=result["answer_markdown"],
        evidence=snapshot,
        binding_mode="explicit",
    )
    tables = [
        block for block in attributed.document.blocks if block.type == "table"
    ]
    assert len(tables) == 3
    assert [len(table.rows) for table in tables] == [1, 1, 1]
    assert result["validation"]["selected_record_count"] == 3
    assert result["validation"]["evidence_value_mention_count"] == 9
    assert result["validation"]["claim_coverage"] == "1"


def test_rejects_unknown_record_ref_without_guessing_child_values() -> None:
    run, _aliases = _run_with_transaction_record()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "record_table", "record_refs": ["r999"]},
            ],
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "UNKNOWN_CURRENT_RUN_RECORD_REF"}]


def test_server_rejects_duplicate_record_refs_without_provider_schema_keyword() -> None:
    run, _aliases = _run_with_transaction_record()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "record_table", "record_refs": ["r1", "r1"]},
            ],
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "DUPLICATE_RECORD_REF"}]


def test_server_rejects_duplicate_record_ref_across_atomic_blocks() -> None:
    run, _aliases = _run_with_transaction_record()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "record_table", "record_refs": ["r1"]},
                {"kind": "record_table", "record_refs": ["r1"]},
            ],
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "DUPLICATE_RECORD_REF"}]
    assert result["details"] == {"block_index": 1, "references": ["r1"]}


def test_markdown_block_rejects_retired_table_token() -> None:
    run, _aliases = _run_with_transaction_record()

    result = validate_attributed_answer(
        {
            "blocks": [
                {"kind": "markdown", "template": "{{table:t1}}"},
            ],
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "INVALID_TEMPLATE_TOKEN"}]


def test_rejects_the_same_formula_issue_as_the_delivery_guardian() -> None:
    run, reference, _alias = _run_with_dimensionally_invalid_formula()

    result = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"交易总额为 {{{{{reference}}}}}。",
                }
            ]
        },
        snapshot=run.freeze(),
    )

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "GUARDIAN_VALIDATION_FAILED"}]
    assert result["details"]["issue_counts"] == {
        "FORMULA_QUANTITY_IDENTITY_MISMATCH": 1
    }


@pytest.mark.asyncio
async def test_bound_handler_returns_structured_rejection_instead_of_raising() -> None:
    run, _reference, _alias = _run_with_amount()
    handlers = bind_attributed_answer_handler(
        {
            SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME: (
                attributed_answer_tool_def().custom_handler
            )
        },
        attribution_run=run,
    )

    result = await handlers[SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME]({})

    assert result["status"] == "rejected"
    assert result["issues"] == [{"code": "ANSWER_BLOCKS_REQUIRED"}]


def test_accepted_submission_is_the_server_owned_terminal_answer() -> None:
    run, reference, _alias = _run_with_amount()
    accepted = validate_attributed_answer(
        {
            "blocks": [
                {
                    "kind": "markdown",
                    "template": f"净资产为 {{{{{reference}}}}}。",
                }
            ]
        },
        snapshot=run.freeze(),
    )
    tool_def = attributed_answer_tool_def()
    result = ScheduledTurnResult(
        events=(
            SchedulerToolResult(
                call_id="call-final",
                tool_name=SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME,
                summary=accepted["summary"],
                output=accepted,
                model_output=accepted,
                duration_ms=1,
                tool_def=tool_def,
            ),
        ),
        pending_tool_outputs=(
            {
                "type": "function_call_output",
                "call_id": "call-final",
                "output": accepted,
            },
        ),
        pending_permission_requests=(),
        deferred_calls=(),
        turn_result_chars=1,
    )

    transition = _scheduled_turn_transition(result)

    assert transition.server_owned_answer == accepted["answer_markdown"]
    assert transition.proposal_only is False
