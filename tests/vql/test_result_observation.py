"""The real code-to-model boundary carries usable facts, not just handles."""

import asyncio
import json

import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine, restored_rows
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import model_references_in, rebind_model_references
from vestry.orchestrator.tools.analysis_workspace import _model_projection
from vestry.vql.sdk.ledger_client import query


@pytest.mark.parametrize(
    "text",
    ["first\nsecond", "first\r\nsecond", "[item] *name* & <data>", "店名 | 活动", ""],
)
def test_source_display_survives_markdown_without_rewriting_the_value(text):
    from vestry.attribution.contracts import (
        CanonicalLiteral,
        EvidenceDraft,
        LiteralSemanticKey,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.vql.receipts import result_cell

    run = AttributionRun.open(run_id="display", session_id="display")
    run.ingest_tool_result(
        call_id="query",
        tool_name="vql",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Description",
                display_value=text,
                source_revision="source",
                locator="row.description",
                literal=CanonicalLiteral(
                    lexical_value=text,
                    datatype="string",
                    semantic_key=LiteralSemanticKey(
                        field_id="description", entity_id="row"
                    ),
                ),
            )
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown=result_cell(
            {
                "display_value": text,
                "literal": {"datatype": "string", "lexical_value": text},
            },
            "v1",
        )["answer_token"],
        evidence=run.freeze(),
    )
    assert answer.document.plain_text == text
    assert all(edge.bindings for edge in answer.attribution.edges)
    assert not any(
        issue.code == "VALUE_LABEL_MISMATCH" for issue in answer.attribution.issues
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 1, 2000])
async def test_selected_stdout_keeps_the_code_result_and_its_evidence(
    monkeypatch, count
):
    service, reads = engine(n=count)
    runtime = NativeRuntime(service)
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        result = await asyncio.to_thread(
            query, {"queries": [{"name": "tx", "domain": "transaction"}]}
        )
    finally:
        await bridge.close()
    # No second automatic result expansion beside the program's selected stdout.
    assert "items" not in _model_projection({"ledger_results": bridge.results})
    selected = json.dumps(result, default=str)
    receipt = _model_projection(
        {"ledger_results": bridge.results, "stdout": {"text": selected}}
    )
    assert "ledger_results" not in receipt and "items" not in receipt
    assert receipt["diagnostics"]["stdout"]["text"] == selected
    projected = json.loads(receipt["diagnostics"]["stdout"]["text"])
    item = next(iter(projected["items"].values()))
    assert item == json.loads(json.dumps(result["items"]["tx"], default=str))
    native_item = result["items"]["tx"]
    assert native_item["row_count"].value == count
    assert item["row_count"] == str(native_item["row_count"])
    assert len(item["rows"]) == count
    assert "preview" not in item
    assert len(reads) == 1
    # Compile the exact presentation printed by code, including an empty count.
    cell = item["rows"][0]["amount"] if count else item["row_count"]
    draft = cell
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=runtime.run.freeze())
    assert answer.document.plain_text == ("1 HKD" if count else "0")
    assert all(edge.bindings for edge in answer.attribution.edges)
    checked = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert checked.status == "passed", checked.model_dump_json()
    references = model_references_in(receipt, field="tool_output")
    assert references == {
        native_item["ref"],
        native_item["row_count"].ref,
        *(
            cell.ref
            for row in native_item["rows"]
            for cell in row.values()
            if cell.answer_token is not None
        ),
    }
    # Dates and literal text travel with the same source links as quantities.
    source_index = runtime.run.reference_index()
    for native_row, printed_row in zip(native_item["rows"], item["rows"], strict=True):
        for name, native_cell in native_row.items():
            assert native_cell.answer_token is not None
            assert printed_row[name] == native_cell.answer_token
            assert source_index.evidence_for_reference(native_cell.ref)
    mapping = {
        ref: "v" + str(10000 + index) for index, ref in enumerate(sorted(references))
    }
    rebound = rebind_model_references(receipt, mapping, field="tool_output")
    assert model_references_in(rebound, field="tool_output") == set(mapping.values())
    rebound_result = json.loads(rebound["diagnostics"]["stdout"]["text"])
    rebound_item = next(iter(rebound_result["items"].values()))
    assert rebound_item["ref"] == mapping[native_item["ref"]]
    rebound_cell = (
        rebound_item["rows"][0]["amount"] if count else rebound_item["row_count"]
    )
    assert rebound_cell != cell


@pytest.mark.asyncio
async def test_code_result_preserves_the_exported_financial_context():
    runtime = NativeRuntime(engine(n=6)[0])
    result = await runtime.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    item = returned_item(result, "tx")
    observed = restored_rows(
        {
            "items": {
                "tx": {
                    "result_id": item["result_id"],
                    "columns": item["columns"],
                    **item,
                    "rows": [
                        {field: cell["value"] for field, cell in row.items()}
                        for row in item["rows"]
                    ],
                }
            }
        },
        "tx",
    )
    exported = restored_rows(inspect_publication(result), "tx")
    for seen, full, row in zip(observed, exported, item["rows"], strict=True):
        for field in row:
            assert {
                key: value
                for key, value in seen[field].items()
                if key not in {"value", "ref"}
            } == {
                key: value
                for key, value in full[field].items()
                if key not in {"value", "ref", "answer_token"}
            }


def test_source_owned_literal_numbers_stay_plain_and_bound():
    from vestry.attribution.contracts import (
        CanonicalLiteral,
        EvidenceDraft,
        LiteralSemanticKey,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.validation import binding_target_analysis

    run = AttributionRun.open(run_id="literal-number", session_id="literal-number")
    run.ingest_tool_result(
        call_id="query",
        tool_name="vql",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Goal purpose",
                display_value="目标 110,000 HKD; 储蓄率 15%",
                source_revision="recorded",
                locator="goal.purpose",
                literal=CanonicalLiteral(
                    lexical_value="目标 110,000 HKD; 储蓄率 15%",
                    datatype="string",
                    semantic_key=LiteralSemanticKey(
                        field_id="purpose", entity_id="goal"
                    ),
                ),
            )
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor("v1"), evidence=run.freeze()
    )
    assert answer.document.plain_text == "目标 110,000 HKD; 储蓄率 15%"
    assert all(n.type != "evidence_value" for n in answer.document.blocks[0].inlines)
    assert all(edge.bindings for edge in answer.attribution.edges)
    _, bare = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert not bare
    # A changed source-bound leaf must not inherit protection for copied numbers.
    block = answer.document.blocks[0]
    changed = block.model_copy(
        update={
            "inlines": tuple(
                node.model_copy(update={"text": "目标 999,999 HKD"})
                if node.type == "text"
                else node
                for node in block.inlines
            )
        }
    )
    document = answer.document.model_copy(update={"blocks": (changed,)})
    _, bare = binding_target_analysis(document=document, attribution=answer.attribution)
    assert bare
