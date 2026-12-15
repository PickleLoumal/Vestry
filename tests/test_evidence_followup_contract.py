"""Exercise current-reference projection across actual canonical replay boundaries."""

from __future__ import annotations

import json
import shlex
from dataclasses import replace

import pytest

from tests.analysis_runtime.test_command_authoring import _run_prepared
from tests.analysis_runtime.test_command_authoring import runtime as _native_runtime
from tests.support.vql_publication import NativeRuntime
from tests.test_evidence_projection_contract import _result
from vestry.attribution.anchors import value_anchor
from vestry.attribution.references import (
    ModelEvidenceReferenceIndex,
    model_references_in,
)
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tools.analysis_workspace import (
    _model_projection,
    make_analysis_tool_defs,
)
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.loop.compaction import build_compacted_history
from vestry.runtime.loop.context_assembly import (
    CanonicalChatTranscriptStore,
    ContextAssembler,
)
from vestry.runtime.loop.evidence_catalog import (
    evidence_ids_referenced_by_provider_input,
    select_initial_evidence_ids,
)
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.transcript_items import (
    ContextCheckpointCapsule,
    ContextCheckpointItem,
    is_contextual_user_message,
    model_visible_answer_text,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
)

native_runtime = _native_runtime


def _record(kind, event, index=0):
    return ChatRunEventRecord(
        global_seq=index + 1,
        seq=index,
        run_id="projection",
        session_id="session",
        user_id="user",
        item_kind=kind,
        event=event,
    )


def _store(*, cite=True):
    origin, output = _result()
    authored_value_1 = value_anchor("v1", origin.evidence[0].display_value)
    answer = _compile_answer_for_delivery(
        draft=(
            f"Account balance: {authored_value_1}. The service has reopened. [cite:v2]"
        )
        if cite
        else "The service has reopened.",
        snapshot=origin,
        visibility="user",
    )
    items = [
        response_item_from_message(
            role="user", content="Show account and news.", run_id=origin.run_id
        ),
        response_item_from_function_call(
            call_id="result",
            wire_tool_name="mixed_source",
            effective_tool_name="mixed_source",
            tool_ref="mixed_source@1",
            arguments="{}",
            run_id=origin.run_id,
        ),
        response_item_from_function_call_output(
            call_id="result", output=json.dumps(output), run_id=origin.run_id
        ),
        response_item_from_message(
            role="assistant",
            phase="final_answer",
            run_id=origin.run_id,
            content=model_visible_answer_text(answer.document, answer.attribution),
        ),
    ]
    records = (
        *tuple(
            _record("response_item", item.model_dump(mode="json"), index)
            for index, item in enumerate(items)
        ),
        _record(
            "attribution_frontier",
            {
                "type": "attribution_frontier",
                "run_id": origin.run_id,
                "snapshot": origin.model_dump(mode="json"),
            },
            4,
        ),
        _record(
            "emitted_event",
            {
                "event": "run_completed",
                "output": {
                    "document": answer.document.model_dump(mode="json"),
                    "attribution": answer.attribution.model_dump(mode="json"),
                },
            },
            5,
        ),
    )
    return CanonicalChatTranscriptStore(records=records), origin


def _target(origin):
    target = AttributionRun.open(run_id="followup", session_id="session")
    # Reverse the order deliberately: a historical v1 must never bind by ordinal.
    for item in reversed(origin.evidence):
        target.import_snapshot(origin, evidence_ids=(item.evidence_id,))
    return target.freeze()


def test_followup_carries_local_verification_limits_without_repeating_pending_claims():
    store, origin = _store()
    answer = _compile_answer_for_delivery(
        draft=(
            f"Account balance: {value_anchor('v1', origin.evidence[0].display_value)}. "
            "There is HKD 42.00 left over. The service has reopened. [cite:v2]"
        ),
        snapshot=origin,
        visibility="user",
    )
    original_document = answer.document.model_dump_json()
    original_graph = answer.attribution.model_dump_json()
    records = []
    for record in store.records:
        event = record.event
        if record.item_kind == "response_item" and event.get("phase") == "final_answer":
            event = {
                **event,
                "content": model_visible_answer_text(
                    answer.document,
                    answer.attribution,
                ),
            }
        elif record.item_kind == "emitted_event":
            event = {
                **event,
                "output": {
                    "document": answer.document.model_dump(mode="json"),
                    "attribution": answer.attribution.model_dump(mode="json"),
                },
            }
        records.append(replace(record, event=event))
    store = CanonicalChatTranscriptStore(records=tuple(records))
    history = store.history_messages_for_attribution(_target(origin))
    final = next(
        item["content"] for item in history if item.get("phase") == "final_answer"
    )
    assert "UNCITED_VERIFIABLE_CLAIM" not in final
    assert "Semantic support was not assessed" not in final
    assert "Known verification limits" not in final
    assert "There is HKD 42.00 left over." in final
    assert final == model_visible_answer_text(
        answer.document,
        answer.attribution,
        evidence_references=ModelEvidenceReferenceIndex.from_snapshot(
            _target(origin)
        ).reference_by_evidence_id,
    )
    context = ContextAssembler(
        system_prompt="system",
        query="Explain the account balance.",
        transcript_store=store,
        attribution_snapshot=_target(origin),
    ).assemble()
    messages = context.provider_input()
    internal = [item for item in messages if is_contextual_user_message(item)]
    assert len(internal) == 1
    assert internal[0]["role"] == "user"
    assert 'source="answer_verification"' in internal[0]["content"]
    state = json.loads(internal[0]["content"].split("\n", 2)[2].rsplit("\n", 1)[0])
    assert state["answers"][0]["run_id"] == origin.run_id
    assert state["answers"][0]["semantic_assessment_pending"] is True
    limits = state["answers"][0]["claim_limits"]
    assert any("UNCITED_VERIFIABLE_CLAIM" in item["reasons"] for item in limits)
    assert all(item["claim_id"] for item in limits)
    assert all("SEMANTIC_CHECK_PENDING" not in item["reasons"] for item in limits)
    claims = {claim.claim_id: claim for claim in answer.attribution.claims}
    assert all(
        item["claim_position"] == claims[item["claim_id"]].ordinal + 1
        for item in limits
    )
    assert all("claim" not in item for item in limits)
    assert all(
        claims[item["claim_id"]].claim_text != "The service has reopened."
        for item in limits
    )
    assert messages[-1] == {"role": "user", "content": "Explain the account balance."}
    assert context.budget.component("verification").item_count == 1
    compacted = build_compacted_history(
        messages,
        summary_text="Keep relevant financial limitations.",
        max_user_message_tokens=1000,
        created_for_run_id="next-run",
    )
    assert not any("answer_verification" in str(item.content) for item in compacted)
    assert (
        store.history_messages()
        == CanonicalChatTranscriptStore(records=tuple(records)).history_messages()
    )
    assert all(
        "answer_verification" not in str(record.event) for record in store.records
    )
    assert answer.document.model_dump_json() == original_document
    assert answer.attribution.model_dump_json() == original_graph


def test_followup_restores_answer_citations_and_remaps_tool_refs_by_identity():
    store, origin = _store()
    target = _target(origin)
    before = store.history_messages()
    history = (
        ContextAssembler(
            system_prompt="system",
            query="And now?",
            transcript_store=store,
            attribution_snapshot=target,
        )
        .assemble()
        .provider_input()
    )
    refs = ModelEvidenceReferenceIndex.from_snapshot(target)
    amount_ref = refs.reference_for_evidence_id(origin.evidence[0].evidence_id)
    source_ref = refs.reference_for_evidence_id(origin.evidence[1].evidence_id)
    assert amount_ref == "v2" and source_ref == "v1"
    final = next(
        item["content"] for item in history if item.get("phase") == "final_answer"
    )
    assert value_anchor(amount_ref) in final
    assert f"[cite:{source_ref}]" in final
    tool = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
        )
    )
    assert tool["evidence"][0]["ref"] == amount_ref
    assert tool["evidence"][1]["ref"] == source_ref
    assert tool["evidence"][1]["citation_marker"] == f"[cite:{source_ref}]"
    assert {
        item.evidence_id for item in origin.evidence
    } == evidence_ids_referenced_by_provider_input(target, history)
    assert store.history_messages() == before  # persisted canonical text is untouched


def test_followup_rebuilds_canonical_numeric_display_before_deduplication():
    store, origin = _store()
    original = store.records[2]
    output = json.loads(original.event["output"])
    # Extraneous envelope fields cannot replace the canonical owned item.
    output["evidence"][0]["formula_value"] = "99999.000000"
    output_json = json.dumps(output)
    modified = replace(original, event={**original.event, "output": output_json})
    store = CanonicalChatTranscriptStore(
        records=(
            *store.records[:2],
            modified,
            *store.records[3:],
        )
    )
    target = _target(origin)
    history = store.history_messages_for_attribution(target)
    projected = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
        )
    )
    amount = projected["evidence"][0]
    assert amount["ref"] == "v2"
    assert amount["answer_token"] == value_anchor(
        "v2", origin.evidence[0].display_value
    )
    assert "value" not in amount
    assert "display_value" not in amount
    assert "formula_value" not in amount
    assert store.records[2].event["output"] == output_json
    assert target.evidence[-1].quantity == origin.evidence[0].quantity


@pytest.mark.asyncio
async def test_followup_preserves_failed_native_call_without_inventing_a_source(
    native_runtime,
):
    store, origin = _store()
    run = AttributionRun.open(run_id=origin.run_id, session_id="session")
    run.import_snapshot(
        origin, evidence_ids=tuple(item.evidence_id for item in origin.evidence)
    )
    native = NativeRuntime(run=run)
    native_runtime._domain_query = native.query
    execute, _ = make_analysis_tool_defs(native_runtime)
    plan = {
        "inputs": [
            {"name": "known", "kind": "reference", "ref": "v1"},
            {"name": "missing", "kind": "reference", "ref": "v999"},
        ],
        "metrics": [{"name": "amount", "expression": "known.value + missing.value"}],
    }
    code = f"from ledger_client import query; query({plan!r})"
    arguments = {"cmd": "python3 -c " + shlex.quote(code)}
    before = run.freeze()
    prepared = await execute.runtime.prepare_arguments(arguments, native.context)
    result = await _run_prepared(native_runtime, prepared)
    assert result.status == "failed"
    assert "Unknown source field 'v999'" in result.stderr.text
    assert run.freeze() == before
    assert native.publications == []
    assert result.ledger_results == ()
    assert result.artifacts == ()

    call = response_item_from_function_call(
        call_id="calculation",
        wire_tool_name=execute.name,
        effective_tool_name=execute.name,
        tool_ref=execute.tool_ref,
        arguments=json.dumps(arguments),
        run_id=origin.run_id,
    )
    output = response_item_from_function_call_output(
        call_id="calculation",
        output=json.dumps(_model_projection(result.model_dump(mode="json"))),
        run_id=origin.run_id,
    )
    records = [
        *store.records[:3],
        _record("response_item", call.model_dump(mode="json")),
        _record("response_item", output.model_dump(mode="json")),
        *store.records[3:],
    ]
    store = CanonicalChatTranscriptStore(
        records=tuple(
            replace(record, global_seq=i + 1, seq=i) for i, record in enumerate(records)
        )
    )
    target = _target(origin)
    history = store.history_messages_for_attribution(target)
    projected = json.loads(
        next(
            item["arguments"]
            for item in history
            if item.get("type") == "function_call" and item["call_id"] == "calculation"
        )
    )
    # Commands are historical code, not formula recipes to rewrite or re-execute.
    assert projected == arguments
    assert json.loads(call.arguments) == arguments
    failed_output = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
            and item["call_id"] == "calculation"
        )
    )
    assert failed_output["status"] == "failed"
    # The archive retains stderr. Model replay carries the typed error once.
    (error,) = failed_output["diagnostics"]["errors"]
    assert "Unknown source field 'v999'" in error["message"]
    assert failed_output["diagnostics"]["stderr"]["text"] == ""
    assert model_references_in(failed_output, field="tool_output") == set()
    source_output = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
            and item["call_id"] == "result"
        )
    )
    assert source_output["evidence"][0]["ref"] == "v2"
    index = ModelEvidenceReferenceIndex.from_snapshot(target)
    assert (
        index.evidence_for_reference("v2").evidence_id == origin.evidence[0].evidence_id
    )
    assert index.evidence_for_reference("v999") is None
    assert {item.evidence_id for item in target.evidence} == {
        item.evidence_id for item in origin.evidence
    }


def test_uncited_prior_answer_does_not_erase_tool_evidence_from_followup():
    store, origin = _store(cite=False)
    imported = store.attribution_snapshots_for_replay()
    assert {
        item.evidence_id for snapshot in imported for item in snapshot.evidence
    } == {item.evidence_id for item in origin.evidence}
    target = _target(origin)
    assert model_references_in(store.history_messages_for_attribution(target)) == {
        "v1",
        "v2",
    }


def test_compaction_summary_and_capsule_keep_evidence_after_final_graph_is_empty():
    store, origin = _store(cite=False)
    capsule = ContextCheckpointCapsule(
        window_id="w1",
        first_window_id="w1",
        provider="deepseek",
        model="test",
        active_user_request_sha256="sha256:" + "0" * 64,
        evidence_ids=tuple(item.evidence_id for item in origin.evidence),
        tool_snapshot_id="tools",
        input_tokens_before=200,
        compaction_request_tokens=100,
        input_tokens_after=50,
        reserved_output_tokens=10,
        rewritten_tool_outputs=1,
        omitted_tool_output_bytes=100,
        removed_history_groups=0,
    )
    authored_value_1 = value_anchor("v1", origin.evidence[0].display_value)
    summary = f"Earlier account value {authored_value_1}. Source [cite:v2]."
    checkpoint = ContextCheckpointItem(
        message=summary,
        replacement_history=[
            response_item_from_message(
                role="user", content=summary, run_id=origin.run_id
            )
        ],
        original_item_count=4,
        reason="size",
        trigger="auto",
        created_for_run_id=origin.run_id,
        capsule=capsule,
    )
    store = CanonicalChatTranscriptStore(
        records=(
            *store.records,
            _record("context_checkpoint", checkpoint.model_dump(mode="json"), 6),
        )
    )
    snapshots = store.attribution_snapshots_for_replay()
    assert len(snapshots) == 1
    target = _target(origin)
    authored_value_2 = value_anchor("v2", origin.evidence[0].display_value)
    assert store.history_messages_for_attribution(target)[0]["content"] == (
        f"Earlier account value {authored_value_2}. Source [cite:v1]."
    )
    assert select_initial_evidence_ids(
        target, historical_evidence_ids=store.checkpoint_evidence_ids()
    ) == set(capsule.evidence_ids)
    # A provisional checkpoint without its source frontier cannot erase the
    # earlier committed answer when a run is interrupted or cancelled.
    interrupted = CanonicalChatTranscriptStore(
        records=tuple(
            record
            for record in store.records
            if record.item_kind != "attribution_frontier"
        )
    )
    assert interrupted.checkpoint_evidence_ids() == ()
    assert len(interrupted.history_messages()) == 2


def test_narrative_sources_are_not_computed_values_or_verified_semantics():
    origin, _ = _result()
    cited = _compile_answer_for_delivery(
        draft="The service has reopened. [cite:v2]", snapshot=origin, visibility="user"
    )
    assert cited.attribution.edges
    assert all(edge.confidence == 0 for edge in cited.attribution.edges)
    assert all(
        item.reason_codes == ("SEMANTIC_CHECK_PENDING",)
        for item in cited.attribution.assessments
    )
    uncited = _compile_answer_for_delivery(
        draft="The service has reopened.", snapshot=origin, visibility="user"
    )
    assert all(
        item.status == "unverifiable" and item.confidence == 0
        for item in uncited.attribution.assessments
    )


def test_live_compiler_never_guesses_provenance_from_matching_raw_numbers():
    origin, _ = _result()
    plain = _compile_answer_for_delivery(
        draft="Account balance: HKD 100.00.", snapshot=origin, visibility="user"
    )
    assert plain.document.plain_text == "Account balance: HKD 100.00."
    assert not plain.attribution.edges
    from vestry.attribution.validation import validate_attribution

    validated = validate_attribution(
        document=plain.document, attribution=plain.attribution
    )
    assert "UNCITED_VERIFIABLE_CLAIM" in {issue.code for issue in validated.issues}
    authored_value_1 = value_anchor("v1", origin.evidence[0].display_value)
    bound = _compile_answer_for_delivery(
        draft=f"Account balance: {authored_value_1}.",
        snapshot=origin,
        visibility="user",
    )
    assert bound.document.plain_text == plain.document.plain_text
    assert bound.attribution.edges


def test_pending_verification_is_internal_even_without_evidence_rebinding():
    store, _ = _store()
    context = ContextAssembler(
        system_prompt="system", query="Continue.", transcript_store=store
    ).assemble()
    messages = context.provider_input()
    internal = [item for item in messages if is_contextual_user_message(item)]
    assert len(internal) == 1
    assert '"semantic_assessment_pending":true' in internal[0]["content"]
    assert '"claim_limits":[]' in internal[0]["content"]
    assert all(
        "semantic_assessment_pending" not in str(item["content"])
        for item in messages
        if item.get("role") == "assistant"
    )
    assert len(store.verification_context_for_replay()) == 1
    assert store.verification_context_for_replay() == internal


def test_uncommitted_answer_does_not_contribute_verification_context():
    store, _ = _store()
    store = CanonicalChatTranscriptStore(
        records=tuple(
            record for record in store.records if record.item_kind != "emitted_event"
        )
    )
    assert store.verification_context_for_replay() == []


def _claim_context_signature(answer):
    edges = {}
    for edge in answer.attribution.edges:
        edges.setdefault(edge.claim_id, set()).update(
            binding.evidence_id
            for binding in edge.bindings
            if binding.role == "context"
        )
    assessments = {
        item.claim_id: item.status for item in answer.attribution.assessments
    }
    return [
        (
            claim.claim_text,
            edges.get(claim.claim_id, set()),
            assessments.get(claim.claim_id),
        )
        for claim in answer.attribution.claims
    ]


def test_followup_restores_heading_and_table_context_at_original_claims():
    from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot

    draft = (
        "## **中文😀服务已恢复。** [cite:v2]\n\n"
        "| Service | Account |\n| --- | --- |\n"
        "| The service has reopened. [cite:v2] | The account is available. [cite:v1] |"
    )
    store, origin = _store()
    answer = _compile_answer_for_delivery(
        draft=draft, snapshot=origin, visibility="user"
    )
    assert len(answer.attribution.citation_groups) == 3
    original_document = answer.document.model_dump_json()
    original_graph = answer.attribution.model_dump_json()
    durable = model_visible_answer_text(answer.document, answer.attribution)
    assert "[cite:" not in durable
    records = []
    for record in store.records:
        event = record.event
        if record.item_kind == "response_item" and event.get("phase") == "final_answer":
            event = {**event, "content": durable}
        elif record.item_kind == "emitted_event":
            event = {
                **event,
                "output": {
                    "document": json.loads(original_document),
                    "attribution": json.loads(original_graph),
                },
            }
        records.append(replace(record, event=event))
    replay = CanonicalChatTranscriptStore(records=tuple(records))
    target = _target(origin)
    history = replay.history_messages_for_attribution(target)
    projected = next(
        item["content"] for item in history if item.get("phase") == "final_answer"
    )
    assert "**中文😀服务已恢复。**[cite:v1]" in projected
    assert (
        "| The service has reopened.[cite:v1] | The account is available.[cite:v2] |"
        in projected
    )
    recovered = _compile_answer_for_delivery(
        draft=projected, snapshot=target, visibility="user"
    )
    assert _claim_context_signature(recovered) == _claim_context_signature(answer)
    assert all(
        status not in {"verified_direct", "verified_derived"}
        for _, _, status in _claim_context_signature(recovered)
    )
    assert (
        replay.history_messages()
        == CanonicalChatTranscriptStore(records=tuple(records)).history_messages()
    )
    assert answer.document.model_dump_json() == original_document
    assert answer.attribution.model_dump_json() == original_graph
    # Round-trip storage keeps the original plain provider history unchanged.
    assert (
        model_visible_answer_text(
            AnswerDocument.model_validate_json(original_document),
            AttributionGraphSnapshot.model_validate_json(original_graph),
        )
        == durable
    )


def test_followup_sentence_group_does_not_broadcast_sources_between_claims():
    origin, _ = _result()
    draft = "The service has reopened; [cite:v2] the account is available. [cite:v1]"
    answer = _compile_answer_for_delivery(
        draft=draft, snapshot=origin, visibility="user"
    )
    assert any(
        len(group.claim_ids) == 2 for group in answer.attribution.citation_groups
    )
    target = _target(origin)
    projected = model_visible_answer_text(
        answer.document,
        answer.attribution,
        evidence_references=ModelEvidenceReferenceIndex.from_snapshot(
            target
        ).reference_by_evidence_id,
    )
    assert "The service has reopened;[cite:v1]" in projected
    assert "the account is available.[cite:v2]" in projected
    assert "[cite:v1,v2]" not in projected and "[cite:v2,v1]" not in projected
    recovered = _compile_answer_for_delivery(
        draft=projected, snapshot=target, visibility="user"
    )
    assert _claim_context_signature(recovered) == _claim_context_signature(answer)


def test_followup_missing_reference_does_not_guess_or_erase_other_claim_bindings():
    origin, _ = _result()
    answer = _compile_answer_for_delivery(
        draft=(
            "## The service has reopened. [cite:v2]\n\n"
            "The account is available. [cite:v1]"
        ),
        snapshot=origin,
        visibility="user",
    )
    partial = {origin.evidence[1].evidence_id: "v9"}
    projected = model_visible_answer_text(
        answer.document, answer.attribution, evidence_references=partial
    )
    assert "## The service has reopened.[cite:v9]" in projected
    assert "The account is available." in projected
    assert projected.count("[cite:") == 1
    assert model_visible_answer_text(
        answer.document, answer.attribution, evidence_references={}
    ) == model_visible_answer_text(answer.document, answer.attribution)


def test_followup_context_projection_does_not_turn_premise_into_context():
    origin, _ = _result()
    amount = value_anchor("v1", origin.evidence[0].display_value)
    answer = _compile_answer_for_delivery(
        draft=(
            f"| Summary |\n| --- |\n| Account {amount}; "
            "The service has reopened. [cite:v2] |"
        ),
        snapshot=origin,
        visibility="user",
    )
    target = _target(origin)
    projected = model_visible_answer_text(
        answer.document,
        answer.attribution,
        evidence_references=ModelEvidenceReferenceIndex.from_snapshot(
            target
        ).reference_by_evidence_id,
    )
    assert value_anchor("v2") in projected
    assert "[cite:v2]" not in projected
    assert "[cite:v1]" in projected
    recovered = _compile_answer_for_delivery(
        draft=projected, snapshot=target, visibility="user"
    )
    assert _claim_context_signature(recovered) == _claim_context_signature(answer)
    assert {
        (binding.evidence_id, binding.role)
        for edge in recovered.attribution.edges
        for binding in edge.bindings
    } == {
        (binding.evidence_id, binding.role)
        for edge in answer.attribution.edges
        for binding in edge.bindings
    }


def test_failed_history_with_missing_output_reference_can_be_replayed_twice():
    store, origin = _store()
    records = []
    for record in store.records:
        event = record.event
        if event.get("phase") == "final_answer":
            continue
        if event.get("type") == "function_call_output":
            event = {**event, "output": json.dumps({"ref": "v3012", "text": "Originally v3012"})}
        if event.get("event") == "run_completed":
            event = {"event": "run_failed"}
        records.append(replace(record, event=event))
    replay = CanonicalChatTranscriptStore(records=tuple(records))
    for _ in range(2):
        items = replay.history_messages_for_attribution(_target(origin))
        output = next(item["output"] for item in items if item["type"] == "function_call_output")
        assert json.loads(output) == {"ref": "unresolved_v3012", "text": "Originally v3012"}


@pytest.mark.parametrize(("output", "retained"), [
    ({"ref": "v3012"}, False),
    ({"ref": "e_00000000000000000001"}, False),
    ({"text": "Quoted example e_00000000000000000001"}, True),
])
def test_checkpoint_replays_only_resolvable_evidence_pairs(output, retained):
    from vestry.runtime.loop.context_assembly import _checkpoint_items_with_evidence

    call = response_item_from_function_call(
        call_id="c", wire_tool_name="read", effective_tool_name="read",
        tool_ref="read@1", arguments="{}", run_id="prior",
    )
    result = response_item_from_function_call_output(
        call_id="c", output=json.dumps(output), run_id="prior",
    )
    items = [call, result]
    assert _checkpoint_items_with_evidence(items, frontier_run_ids=set()) == (items if retained else [])
    assert _checkpoint_items_with_evidence(items, frontier_run_ids={"prior"}) == items


def test_failed_turn_imports_evidence_used_only_in_assistant_commentary():
    store, origin = _store()
    commentary = response_item_from_message(
        role="assistant", phase="commentary", run_id=origin.run_id,
        content="Read the account. [cite:v1]",
    )
    from vestry.runtime.loop.context_assembly import _checkpoint_items_with_evidence
    assert _checkpoint_items_with_evidence([commentary], frontier_run_ids=set()) == []
    assert _checkpoint_items_with_evidence([commentary], frontier_run_ids={origin.run_id}) == [commentary]
    records = (
        store.records[0],
        store.records[1],
        replace(store.records[2], event={**store.records[2].event, "output": "done"}),
        _record("response_item", commentary.model_dump(mode="json"), 3),
        store.records[-2],
        replace(store.records[-1], event={"event": "run_failed"}),
    )
    replay = CanonicalChatTranscriptStore(records=records)
    frontier, = replay.attribution_snapshots_for_replay()
    assert replay.evidence_ids_for_replay(frontier) == (origin.evidence[0].evidence_id,)
    items = replay.history_messages_for_attribution(_target(origin))
    assert any(item.get("content") == "Read the account. [cite:v2]" for item in items)
