"""Printed native values keep their identity when the next run changes ordinals."""

import json
from dataclasses import replace

import pytest

from tests.test_evidence_followup_contract import _store, _target
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.references import model_references_in
from vestry.orchestrator.tools.analysis_workspace import _model_projection
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore


@pytest.mark.parametrize("serialized", [False, True])
def test_code_stdout_rebinds_to_the_original_fact_in_followup(serialized):
    store, origin = _store()
    token = value_anchor("v1", origin.evidence[0].display_value)
    text = (
        json.dumps({"ref": "v1", "amount": token})
        if serialized
        else f"Balance: {token}"
    )
    output = _model_projection({"stdout": {"text": text}, "status": "succeeded"})
    # Retrieved documents are not the code-authored execution stream.
    output["content"] = "A quoted earlier [value:v999] remains verbatim."
    records = tuple(
        replace(record, event={**record.event, "output": json.dumps(output)})
        if record.item_kind == "response_item"
        and record.event.get("type") == "function_call_output"
        else record
        for record in store.records
    )
    store = CanonicalChatTranscriptStore(records=records)
    target = _target(origin)
    history = store.history_messages_for_attribution(target)
    projected = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
        )
    )
    assert model_references_in(projected, field="tool_output") == {"v2"}
    assert projected["content"] == output["content"]
    rewritten = projected["diagnostics"]["stdout"]["text"]
    if serialized:
        record = json.loads(rewritten)
        assert record["ref"] == "v2"
        rewritten = record["amount"]
    answer = AnswerAttributor.compile(raw_markdown=rewritten, evidence=target)
    values = [
        node
        for block in answer.document.blocks
        for node in block.inlines
        if node.type == "evidence_value"
    ]
    assert len(values) == 1
    assert values[0].evidence_id == origin.evidence[0].evidence_id
    assert "100.00" in answer.document.plain_text
    assert store.records[2].event["output"] == json.dumps(output)


def test_execution_output_without_its_source_frontier_is_not_reused():
    store, _ = _store()
    output = _model_projection(
        {"stdout": {"text": "Balance [100](value:v1)"}, "status": "succeeded"}
    )
    records = tuple(
        replace(record, event={**record.event, "output": json.dumps(output)})
        if record.item_kind == "response_item"
        and record.event.get("type") == "function_call_output"
        else record
        for record in store.records
        if record.item_kind != "attribution_frontier"
    )
    history = CanonicalChatTranscriptStore(records=records).history_messages()
    assert not any(item.get("type") == "function_call_output" for item in history)
