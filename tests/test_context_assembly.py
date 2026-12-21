from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.runtime.chat_run_events import (
    ITEM_KIND_ATTRIBUTION_FRONTIER,
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
)
from vestry.runtime.contracts import RunOutput
from vestry.runtime.loop.compaction import SUMMARY_PREFIX
from vestry.runtime.loop.context_assembly import (
    CanonicalChatTranscriptStore,
    ContextAssembler,
    ContextBudget,
    TranscriptReplayPolicy,
    approximate_token_count,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointCapsule,
    ContextCheckpointItem,
    contextual_user_message,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
    response_item_from_web_search_call,
)


def _conversation_messages(store):
    return [
        {"role": item["role"], "content": item["content"]}
        for item in store.history_messages()
        if item.get("role") == "user"
        or (
            item.get("role") == "assistant"
            and item.get("phase") in (None, "final_answer")
        )
    ]


class _FakeStore:
    def __init__(self, turns):
        self._turns = turns

    def history_messages(self):
        return list(self._turns)


class _FakeMessageStore:
    def __init__(self, messages):
        self._messages = messages

    def history_messages(self):
        return list(self._messages)


def test_context_assembler_assembles_system_history_query() -> None:
    assembler = ContextAssembler(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore(
            [
                *(
                    {"role": "user", "content": "u1"},
                    {"role": "assistant", "content": "a1"},
                ),
                *(
                    {"role": "user", "content": "u2"},
                    {"role": "assistant", "content": "a2"},
                ),
            ]
        ),
    )
    snapshot = assembler.assemble()
    li = snapshot.provider_input()
    assert li == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "Q"},
    ]


def test_history_keeps_adjacent_complete_tool_batches():
    from vestry.runtime.loop.context_assembly import _provider_safe_tool_item_indexes

    items = [
        item
        for call_id in ("one", "two")
        for item in (
            {
                "type": "function_call",
                "call_id": call_id,
                "name": "read",
                "arguments": "{}",
            },
            {"type": "function_call_output", "call_id": call_id, "output": "100"},
        )
    ]
    assert _provider_safe_tool_item_indexes(items) == frozenset(range(4))
    assert _provider_safe_tool_item_indexes(items[:-1]) == frozenset((0, 1))


@pytest.mark.parametrize("client_id", ["accepted", None])
def test_committed_user_steer_is_part_of_the_same_turn_history(client_id):
    records = list(_committed("r", "Original", "Answer"))
    correction = _response_item("r", "user", "Correction")
    if client_id is not None:
        correction.event["client_user_message_id"] = client_id
    records.insert(2, correction)
    messages = CanonicalChatTranscriptStore(records=tuple(records)).history_messages()
    assert [m["content"] for m in messages] == ["Original", "Correction", "Answer"]


@pytest.mark.parametrize("tamper", [None, "checkpoint_prefix", "final_answer"])
def test_checkpoint_replay_requires_exact_prefix_and_canonical_answer(tamper):
    replacement = [
        response_item_from_message(
            role="user", content="Earlier condition", run_id="earlier"
        ),
        response_item_from_message(
            role="user", content=f"{SUMMARY_PREFIX}\nSummary", run_id="current"
        ),
    ]
    rows = [
        _checkpoint("current", replacement),
        _response_item("current", "user", "Current question"),
    ]
    for item in replacement:
        payload = item.model_dump(mode="json", exclude_none=True)
        if tamper == "checkpoint_prefix" and item.run_id == "earlier":
            payload["content"] = "Forged condition"
        rows.append(_rec("current", ITEM_KIND_RESPONSE_ITEM, payload))
    rows.extend(
        [
            _response_item(
                "current",
                "assistant",
                "Forged answer" if tamper == "final_answer" else "Answer",
            ),
            _completed("current", "Answer"),
        ]
    )
    contents = [
        m.get("content")
        for m in CanonicalChatTranscriptStore(records=tuple(rows)).history_messages()
    ]
    assert ("Answer" in contents) is (tamper is None)
    assert "Forged answer" not in contents
    assert "Forged condition" not in contents
    assert contents.count("Earlier condition") == 1


def test_context_assembler_rebuilds_canonical_context_after_compaction() -> None:
    assembler = ContextAssembler(
        system_prompt="CURRENT SYS",
        query="Q",
        transcript_store=_FakeMessageStore(
            [
                {"role": "user", "content": "Original request"},
                {"role": "system", "content": "STALE SYS"},
                contextual_user_message(
                    source="runtime_evidence_update",
                    content="STALE EVIDENCE",
                ),
                {"role": "user", "content": f"{SUMMARY_PREFIX}\nSummary"},
            ]
        ),
    )

    assert assembler.assemble().provider_input() == [
        {"role": "system", "content": "CURRENT SYS"},
        {"role": "user", "content": "Original request"},
        {"role": "user", "content": f"{SUMMARY_PREFIX}\nSummary"},
        {"role": "user", "content": "Q"},
    ]


def test_context_snapshot_measures_exact_input_by_component():
    snapshot = ContextAssembler(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore([]),
    ).assemble()

    assert snapshot.budget.item_count == 2
    assert snapshot.budget.characters == len(snapshot.input_json)
    assert snapshot.budget.component("system").item_count == 1
    assert snapshot.budget.component("current_query").item_count == 1


def test_approximate_token_count_matches_codex_utf8_byte_budget() -> None:
    assert approximate_token_count("abcd") == 1
    assert approximate_token_count("你好") == 2


def test_context_budget_sums_codex_style_item_estimates() -> None:
    budget = ContextBudget.capture([{"role": "user", "content": ""}])

    assert budget.estimated_tokens == approximate_token_count(
        '{"content":"","role":"user"}'
    )


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"role": "user", "content": "晚餐100 🍜"}],
        [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "a"},
            {"role": "user", "content": "二"},
        ],
    ],
)
def test_context_capture_serializes_each_item_once_with_exact_sizes(monkeypatch, items):
    from vestry.runtime.loop import context_assembly as module

    encode = module._canonical_json
    calls = []

    def counted(value):
        calls.append(value)
        return encode(value)

    monkeypatch.setattr(module, "_canonical_json", counted)
    snapshot = module.ContextSnapshot.capture(items)
    assert calls == items
    assert snapshot.input_json == encode(items)
    assert snapshot.budget.characters == len(snapshot.input_json)
    assert snapshot.budget.utf8_bytes == len(snapshot.input_json.encode())
    assert snapshot.budget.estimated_tokens == sum(
        approximate_token_count(encode(item)) for item in items
    )


def _rec(run_id, item_kind, event):
    return SimpleNamespace(run_id=run_id, item_kind=item_kind, event=event)


def _response_item(run_id: str, role: str, content: str):
    return _rec(
        run_id,
        ITEM_KIND_RESPONSE_ITEM,
        response_item_from_message(
            role=role,  # type: ignore[arg-type]
            content=content,
            run_id=run_id,
            phase="final_answer" if role == "assistant" else None,
        ).model_dump(mode="json", exclude_none=True),
    )


def _checkpoint(run_id: str, replacement_history, *, capsule=None):
    return _rec(
        run_id,
        ITEM_KIND_CONTEXT_CHECKPOINT,
        ContextCheckpointItem(
            message="compacted",
            replacement_history=replacement_history,
            original_item_count=4,
            reason="token_budget",
            trigger="auto",
            created_for_run_id=run_id,
            capsule=capsule,
        ).model_dump(mode="json", exclude_none=True),
    )


def _started(run_id, text):
    return _rec(
        run_id, ITEM_KIND_EMITTED_EVENT, {"event": "run_started", "input": text}
    )


def _completed(run_id, text, visibility="user"):
    attribution_run = AttributionRun.open(
        run_id=run_id,
        session_id="session-context",
    )
    answer = AnswerAttributor.compile(
        raw_markdown=text,
        evidence=attribution_run.freeze(),
        visibility=visibility,
    )
    return _rec(
        run_id,
        ITEM_KIND_EMITTED_EVENT,
        {
            "event": "run_completed",
            "output": RunOutput(
                document=answer.document,
                attribution=answer.attribution,
            ).model_dump(mode="json"),
        },
    )


def _structured_completed(run_id: str, group_id: str):
    attribution_run = AttributionRun.open(
        run_id=run_id,
        session_id="session-context",
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"[proposal:{group_id}]",
        proposal_group_ids=(group_id,),
        evidence=attribution_run.freeze(),
        visibility="user",
    )
    assert answer.document.plain_text == ""
    return _rec(
        run_id,
        ITEM_KIND_EMITTED_EVENT,
        {
            "event": "run_completed",
            "output": RunOutput(
                document=answer.document,
                attribution=answer.attribution,
            ).model_dump(mode="json"),
        },
    )


def _committed(run_id: str, user: str, assistant: str, visibility="user"):
    records = [_started(run_id, user)]
    if visibility == "user":
        records.extend(
            (
                _response_item(run_id, "user", user),
                _response_item(run_id, "assistant", assistant),
            )
        )
    records.append(_completed(run_id, assistant, visibility=visibility))
    return tuple(records)


def test_chat_run_events_store_pairs_runs_in_order():
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed("r1", "u1", "a1"),
            _rec("r1", ITEM_KIND_EMITTED_EVENT, {"event": "work_activity"}),
            *_committed("r2", "u2", "a2"),
        )
    )
    assert _conversation_messages(store) == [
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"}),
        *({"role": "user", "content": "u2"}, {"role": "assistant", "content": "a2"}),
    ]


def test_transcript_decodes_completed_output_once_per_snapshot(monkeypatch):
    from vestry.runtime.loop import context_assembly

    records = _committed("r1", "u1", "a1")
    for record in records:
        record.session_id = "session-context"
    decode = context_assembly._validated_completed_output
    calls = []

    def tracked(run_id, records):
        calls.append(run_id)
        return decode(run_id, records)

    monkeypatch.setattr(context_assembly, "_validated_completed_output", tracked)
    store = CanonicalChatTranscriptStore(records=records)
    assert _conversation_messages(store)[-1]["content"] == "a1"
    store.verification_context_for_replay()
    store.latest_artifact("text/markdown")
    store.attribution_snapshots_for_replay()
    store.history_messages_for_attribution(
        AttributionRun.open(run_id="r2", session_id="session-context").freeze()
    )
    assert calls == ["r1"]

    # The persisted document authenticates plain text and blocks together.
    # Reject an altered answer before importing any of its projection roots.
    records[-1].event["output"]["document"]["plain_text"] = "tampered"
    changed = CanonicalChatTranscriptStore(records=records)
    assert _conversation_messages(changed) == []
    changed.verification_context_for_replay()
    changed.latest_artifact("text/markdown")
    assert calls == ["r1", "r1"]

    # Test ownership independently on a valid document.
    records[-1].event["output"]["document"]["plain_text"] = "a1"
    records[-1].event["output"]["attribution"]["run_id"] = "wrong-owner"
    invalid = CanonicalChatTranscriptStore(records=records)
    assert _conversation_messages(invalid) == []
    assert calls == ["r1", "r1", "r1"]


def test_context_assembler_replays_structured_only_completed_turn() -> None:
    structured_answer = "[proposal:grp-bookkeeping]"
    store = CanonicalChatTranscriptStore(
        records=(
            _started("proposal-run", "消费记账, 打车 66.8"),
            _response_item("proposal-run", "user", "消费记账, 打车 66.8"),
            _response_item("proposal-run", "assistant", structured_answer),
            _structured_completed("proposal-run", "grp-bookkeeping"),
        )
    )

    assert ContextAssembler(
        system_prompt="SYS",
        query="我刚才发了什么?",
        transcript_store=store,
    ).assemble().provider_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "消费记账, 打车 66.8"},
        {
            "role": "assistant",
            "content": structured_answer,
            "phase": "final_answer",
        },
        {"role": "user", "content": "我刚才发了什么?"},
    ]


def test_context_assembler_drops_structured_turn_without_typed_items() -> None:
    store = CanonicalChatTranscriptStore(
        records=(
            _started("legacy-proposal-run", "消费记账, 打车 66.8"),
            _structured_completed("legacy-proposal-run", "grp-bookkeeping"),
        )
    )

    assert ContextAssembler(
        system_prompt="SYS",
        query="有没有提到一次性订阅?",
        transcript_store=store,
    ).assemble().provider_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "有没有提到一次性订阅?"},
    ]


def test_chat_run_events_store_drops_incomplete_and_transient():
    store = CanonicalChatTranscriptStore(
        records=(
            # complete, user-visible
            *_committed("r1", "u1", "a1"),
            # transient answer -> dropped
            *_committed("r2", "u2", "a2", visibility="transient"),
            # no completion -> dropped (in-flight)
            _started("r3", "u3"),
        )
    )
    assert _conversation_messages(store) == [
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"})
    ]


def test_chat_run_events_store_reverse_scans_checkpoint():
    # Records before the newest context_checkpoint are pruned; only the
    # replacement history plus forward-replayed suffix contributes turns.
    replacement = [
        response_item_from_message(role="user", content="kept-u", run_id="ckpt"),
        response_item_from_message(role="assistant", content="kept-a", run_id="ckpt"),
    ]
    capsule = ContextCheckpointCapsule(
        window_id="cw_latest",
        first_window_id="cw_first",
        previous_window_id="cw_previous",
        provider="xai",
        model="grok-test",
        active_user_request_sha256="sha256:" + "1" * 64,
        tool_snapshot_id="sha256:" + "1" * 64,
        input_tokens_before=1_000,
        compaction_request_tokens=900,
        input_tokens_after=100,
        reserved_output_tokens=50,
        rewritten_tool_outputs=0,
        omitted_tool_output_bytes=0,
        removed_history_groups=0,
    )
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed("r0", "old-u", "old-a"),
            _checkpoint("ckpt", replacement, capsule=capsule),
            *_committed("r1", "u1", "a1"),
        )
    )
    assert _conversation_messages(store) == [
        *(
            {"role": "user", "content": "kept-u"},
            {"role": "assistant", "content": "kept-a"},
        ),
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"}),
    ]
    assert store.latest_context_checkpoint() is not None
    assert store.latest_context_checkpoint().capsule == capsule


def test_chat_run_events_store_skips_checkpoint_owned_by_different_run():
    valid_replacement = [
        response_item_from_message(role="user", content="kept-u", run_id="valid"),
        response_item_from_message(role="assistant", content="kept-a", run_id="valid"),
    ]
    mismatched = _checkpoint(
        "newer-record",
        [response_item_from_message(role="user", content="injected", run_id="x")],
    )
    mismatched.event["created_for_run_id"] = "different-run"
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed("old", "old-u", "old-a"),
            _checkpoint("valid", valid_replacement),
            *_committed("suffix", "suffix-u", "suffix-a"),
            mismatched,
        )
    )

    assert _conversation_messages(store) == [
        *(
            {"role": "user", "content": "kept-u"},
            {"role": "assistant", "content": "kept-a"},
        ),
        *(
            {"role": "user", "content": "suffix-u"},
            {"role": "assistant", "content": "suffix-a"},
        ),
    ]


def test_chat_run_events_store_prefers_response_item_rollout():
    store = CanonicalChatTranscriptStore(
        records=(
            _started("r1", "ignored-emitted-user"),
            _response_item("r1", "user", "response-u"),
            _response_item("r1", "assistant", "response-a"),
            _completed("r1", "response-a"),
        )
    )
    assert _conversation_messages(store) == [
        *(
            {"role": "user", "content": "response-u"},
            {"role": "assistant", "content": "response-a"},
        )
    ]


def test_chat_run_events_store_ignores_uncommitted_response_items():
    store = CanonicalChatTranscriptStore(
        records=(
            _response_item("orphan", "user", "response-u"),
            _response_item("orphan", "assistant", "response-a"),
        )
    )

    assert _conversation_messages(store) == []


def test_chat_run_events_store_drops_legacy_runs_without_typed_items():
    store = CanonicalChatTranscriptStore(
        records=(
            _started("legacy-run", "legacy-u"),
            _rec(
                "legacy-run",
                ITEM_KIND_EMITTED_EVENT,
                {
                    "event": "run_completed",
                    "output": {"answer": {"text": "legacy-a", "visibility": "user"}},
                },
            ),
            *_committed("new-run", "response-u", "response-a"),
        )
    )

    assert _conversation_messages(store) == [
        *(
            {"role": "user", "content": "response-u"},
            {"role": "assistant", "content": "response-a"},
        ),
    ]


def test_chat_run_events_store_drops_typed_answer_that_disagrees_with_document():
    store = CanonicalChatTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "fabricated answer"),
            _completed("r1", "canonical answer"),
        )
    )

    assert store.history_messages() == []


def test_chat_run_events_store_drops_malformed_typed_item_as_a_whole_run():
    store = CanonicalChatTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _rec("r1", ITEM_KIND_RESPONSE_ITEM, {"type": "message"}),
            _response_item("r1", "assistant", "a1"),
            _completed("r1", "a1"),
        )
    )

    assert store.history_messages() == []


def test_context_assembler_keeps_financial_anxiety_context_for_budget_follow_up():
    store = CanonicalChatTranscriptStore(
        records=(
            _response_item("r1", "user", "那我最近有点财务焦虑怎么办"),
            _response_item(
                "r1",
                "assistant",
                "先把财务焦虑拆成现金流、固定支出、缓冲金和可控消费。",
            ),
            _completed(
                "r1",
                "先把财务焦虑拆成现金流、固定支出、缓冲金和可控消费。",
            ),
        )
    )
    assembler = ContextAssembler(
        system_prompt="SYS",
        query="很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
        transcript_store=store,
    )

    assert assembler.assemble().provider_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "那我最近有点财务焦虑怎么办"},
        {
            "role": "assistant",
            "content": "先把财务焦虑拆成现金流、固定支出、缓冲金和可控消费。",
            "phase": "final_answer",
        },
        *store.verification_context_for_replay(),
        {
            "role": "user",
            "content": "很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
        },
    ]


def test_context_assembler_replays_typed_tool_history_in_provider_order() -> None:
    typed_items = (
        response_item_from_message(
            role="user",
            content="晚餐 128",
            run_id="r1",
        ),
        response_item_from_function_call(
            call_id="call-1",
            wire_tool_name="transaction_match",
            effective_tool_name="transaction_match",
            tool_ref="transaction_match@1",
            arguments='{"amount":128}',
            run_id="r1",
            item_id="fc-1",
            output_index=0,
            provider_turn=0,
        ),
        response_item_from_function_call_output(
            call_id="call-1",
            output='{"matched":true}',
            run_id="r1",
            item_id="fc-1:output",
            output_index=0,
            provider_turn=0,
        ),
        response_item_from_message(
            role="assistant",
            content="已匹配。",
            run_id="r1",
            phase="final_answer",
        ),
    )
    store = CanonicalChatTranscriptStore(
        records=(
            *[
                _rec(
                    "r1",
                    ITEM_KIND_RESPONSE_ITEM,
                    item.model_dump(mode="json", exclude_none=True),
                )
                for item in typed_items
            ],
            _completed("r1", "已匹配。"),
        )
    )

    loop_input = (
        ContextAssembler(
            system_prompt="SYS",
            query="继续",
            transcript_store=store,
        )
        .assemble()
        .provider_input()
    )

    assert loop_input == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "晚餐 128"},
        {
            "type": "function_call",
            "call_id": "call-1",
            "name": "transaction_match",
            "arguments": '{"amount":128}',
        },
        {
            "type": "function_call_output",
            "call_id": "call-1",
            "output": '{"matched":true}',
        },
        {
            "role": "assistant",
            "content": "已匹配。",
            "phase": "final_answer",
        },
        *store.verification_context_for_replay(),
        {"role": "user", "content": "继续"},
    ]


def test_context_budget_counts_large_function_output_and_arguments() -> None:
    large_output = '{"rows":"' + ("x" * 20_000) + '"}'
    snapshot = ContextAssembler(
        system_prompt="SYS",
        query="继续",
        transcript_store=_FakeMessageStore(
            [
                {"role": "user", "content": "查账"},
                {
                    "type": "function_call",
                    "call_id": "call-large",
                    "name": "ledger_search",
                    "arguments": '{"query":"all"}',
                },
                {
                    "type": "function_call_output",
                    "call_id": "call-large",
                    "output": large_output,
                },
                {
                    "role": "assistant",
                    "content": "已汇总。",
                    "phase": "final_answer",
                },
            ]
        ),
    ).assemble()

    output_budget = snapshot.budget.component("tool_outputs")
    arguments_budget = snapshot.budget.component("tool_arguments")
    assert output_budget is not None
    assert output_budget.characters > len(large_output)
    assert output_budget.estimated_tokens > 4_000
    assert arguments_budget is not None
    assert snapshot.budget.estimated_tokens > output_budget.estimated_tokens


def test_context_assembler_excludes_unpaired_and_malformed_tool_fragments() -> None:
    snapshot = ContextAssembler(
        system_prompt="SYS",
        query="继续",
        transcript_store=_FakeMessageStore(
            [
                {"role": "user", "content": "查账"},
                {
                    "type": "function_call",
                    "call_id": "orphan-call",
                    "name": "ledger_search",
                    "arguments": "{}",
                },
                {
                    "type": "function_call_output",
                    "call_id": "orphan-output",
                    "output": "{}",
                },
                {"type": "function_call", "call_id": "malformed"},
                {"role": "assistant", "content": "已完成。"},
            ]
        ),
    ).assemble()

    assert snapshot.provider_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "查账"},
        {"role": "assistant", "content": "已完成。"},
        {"role": "user", "content": "继续"},
    ]
    assert snapshot.budget.component("tool_arguments") is None
    assert snapshot.budget.component("tool_outputs") is None


def test_context_assembler_does_not_pair_tools_across_role_message() -> None:
    snapshot = ContextAssembler(
        system_prompt="SYS",
        query="继续",
        transcript_store=_FakeMessageStore(
            [
                {
                    "type": "function_call",
                    "call_id": "cross-boundary",
                    "name": "ledger_search",
                    "arguments": "{}",
                },
                {"role": "user", "content": "新的问题"},
                {
                    "type": "function_call_output",
                    "call_id": "cross-boundary",
                    "output": "{}",
                },
            ]
        ),
    ).assemble()

    assert snapshot.provider_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "新的问题"},
        {"role": "user", "content": "继续"},
    ]


def _committed_tool_run(
    run_id: str,
    *,
    user: str,
    answer: str,
    call_id: str,
    output: str = '{"count":3}',
) -> tuple[SimpleNamespace, ...]:
    items = (
        response_item_from_message(role="user", content=user, run_id=run_id),
        response_item_from_function_call(
            call_id=call_id,
            wire_tool_name="ledger_search",
            effective_tool_name="ledger_search",
            tool_ref="ledger_search@1",
            arguments='{"query":"transactions"}',
            run_id=run_id,
        ),
        response_item_from_function_call_output(
            call_id=call_id,
            output=output,
            run_id=run_id,
        ),
        response_item_from_message(
            role="assistant",
            content=answer,
            run_id=run_id,
            phase="final_answer",
        ),
    )
    return (
        *(
            _rec(
                run_id,
                ITEM_KIND_RESPONSE_ITEM,
                item.model_dump(mode="json", exclude_none=True),
            )
            for item in items
        ),
        _completed(run_id, answer),
    )


def _committed_web_search_run(
    run_id: str,
    *,
    user: str,
    answer: str,
) -> tuple[SimpleNamespace, ...]:
    items = (
        response_item_from_message(role="user", content=user, run_id=run_id),
        response_item_from_web_search_call(
            item_id="web-search-1",
            status="completed",
            action={
                "type": "search",
                "query": "Hong Kong market outlook",
                "sources": [{"url": "https://example.com/market"}],
            },
            run_id=run_id,
            response_id="response-web-search",
            output_index=0,
            provider_turn=0,
        ),
        response_item_from_message(
            role="assistant",
            content=answer,
            run_id=run_id,
            phase="final_answer",
        ),
    )
    return (
        *(
            _rec(
                run_id,
                ITEM_KIND_RESPONSE_ITEM,
                item.model_dump(mode="json", exclude_none=True),
            )
            for item in items
        ),
        _completed(run_id, answer),
    )


def test_old_completed_tool_rollout_projects_to_user_final_envelope() -> None:
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed_tool_run(
                "old-tools",
                user="查三月交易",
                answer="三月共有三笔交易。",
                call_id="call-old",
            ),
            *_committed("latest", "再解释一下", "结论来自已确认的三笔交易。"),
        )
    )

    assert store.history_messages() == [
        {"type": "message", "role": "user", "content": "查三月交易"},
        {
            "type": "message",
            "role": "assistant",
            "content": "三月共有三笔交易。",
            "phase": "final_answer",
        },
        {"type": "message", "role": "user", "content": "再解释一下"},
        {
            "type": "message",
            "role": "assistant",
            "content": "结论来自已确认的三笔交易。",
            "phase": "final_answer",
        },
    ]


def test_latest_completed_tool_rollout_retains_exact_pair_order() -> None:
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed("old", "旧问题", "旧答案"),
            *_committed_tool_run(
                "latest-tools",
                user="查最新交易",
                answer="最新交易已汇总。",
                call_id="call-latest",
            ),
        )
    )

    history = store.history_messages()
    assert [item.get("type") for item in history] == [
        "message",
        "message",
        "message",
        "function_call",
        "function_call_output",
        "message",
    ]
    assert history[3]["call_id"] == history[4]["call_id"] == "call-latest"


def test_completed_run_does_not_replay_run_local_evidence_refs() -> None:
    store = CanonicalChatTranscriptStore(
        records=_committed_tool_run(
            "latest-tools",
            user="查最新交易",
            answer="最新交易已汇总。",
            call_id="call-latest",
            output='{"items":[{"amount":{"ref":"v1","value":"HKD 10.00"}}]}',
        )
    )

    history = store.history_messages()

    assert [item.get("type") for item in history] == ["message", "message"]
    assert all('"v1"' not in str(item) for item in history)


def test_explicit_active_intent_keeps_older_typed_tool_rollout() -> None:
    store = CanonicalChatTranscriptStore(
        records=(
            *_committed_tool_run(
                "active-intent",
                user="执行预算调整",
                answer="预算调整已准备。",
                call_id="call-active-intent",
            ),
            *_committed("latest", "暂缓", "已暂缓。"),
        ),
        replay_policy=TranscriptReplayPolicy(
            full_rollout_run_ids=frozenset({"active-intent"})
        ),
    )

    history = store.history_messages()
    assert [
        item["type"] for item in history if item.get("call_id") == "call-active-intent"
    ] == ["function_call", "function_call_output"]


def test_latest_web_search_rollout_replays_only_for_capable_provider() -> None:
    store = CanonicalChatTranscriptStore(
        records=_committed_web_search_run(
            "latest-web-search",
            user="查最近市场",
            answer="市场资料已汇总。",
        )
    )

    history = store.history_messages()
    assert [item["type"] for item in history] == [
        "message",
        "web_search_call",
        "message",
    ]

    excluded = ContextAssembler(
        system_prompt="SYS",
        query="继续",
        transcript_store=store,
    ).assemble()
    assert all(
        item.get("type") != "web_search_call" for item in excluded.provider_input()
    )

    included = ContextAssembler(
        system_prompt="SYS",
        query="继续",
        transcript_store=store,
        include_web_search_calls=True,
    ).assemble()
    search_item = next(
        item
        for item in included.provider_input()
        if item.get("type") == "web_search_call"
    )
    assert search_item == {
        "type": "web_search_call",
        "id": "web-search-1",
        "status": "completed",
        "action": {
            "type": "search",
            "query": "Hong Kong market outlook",
            "sources": [{"url": "https://example.com/market"}],
        },
    }
    assert included.budget.component("native_web_search") is not None


def test_chat_run_events_store_dedups_when_completion_precedes_start():
    # Defensive: even if rows arrive out of order (completion before its
    # start), a run must yield exactly one turn, not a duplicate.
    store = CanonicalChatTranscriptStore(
        records=(
            _completed("r1", "a1"),
            _started("r1", "u1"),
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "a1"),
        )
    )
    assert _conversation_messages(store) == [
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"})
    ]


def test_chat_run_events_store_replays_typed_run_without_emitted_start():
    store = CanonicalChatTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "a1"),
            _completed("r1", "a1"),
        )
    )
    assert _conversation_messages(store) == [
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"})
    ]


def test_chat_run_events_store_drops_completion_without_typed_items():
    store = CanonicalChatTranscriptStore(records=(_completed("r1", "a1"),))
    assert _conversation_messages(store) == []


def test_chat_run_events_store_empty_and_malformed_are_safe():
    store = CanonicalChatTranscriptStore(
        records=(
            _rec("r1", ITEM_KIND_EMITTED_EVENT, None),
            _rec("r1", ITEM_KIND_EMITTED_EVENT, {"event": "run_completed"}),
            _rec("", ITEM_KIND_EMITTED_EVENT, {"event": "run_started", "input": "x"}),
        )
    )
    assert _conversation_messages(store) == []
    assert _conversation_messages(CanonicalChatTranscriptStore()) == []


class _FakeTurnControl:
    def __init__(self, records):
        self._records = records
        self.calls: list[dict] = []

    async def model_context_records(
        self,
        *,
        user_id,
        thread_id,
        after_sequence=0,
        exclude_turn_id=None,
    ):
        self.calls.append(
            {
                "user_id": user_id,
                "thread_id": thread_id,
                "after_sequence": after_sequence,
                "exclude_turn_id": exclude_turn_id,
            }
        )
        protocol_records = []
        for index, record in enumerate(self._records):
            event_name = (
                record.event.get("event") if isinstance(record.event, dict) else None
            )
            if (
                record.item_kind == ITEM_KIND_EMITTED_EVENT
                and event_name == "run_completed"
            ):
                protocol_records.append(
                    SimpleNamespace(
                        record_kind="context_marker",
                        turn_id=record.run_id,
                        thread_id=thread_id,
                        sequence=index,
                        payload={
                            "markerKind": ITEM_KIND_EMITTED_EVENT,
                            "item": record.event,
                        },
                    )
                )
            elif record.item_kind in {
                ITEM_KIND_RESPONSE_ITEM,
                ITEM_KIND_CONTEXT_CHECKPOINT,
                ITEM_KIND_ATTRIBUTION_FRONTIER,
            }:
                protocol_records.append(
                    SimpleNamespace(
                        record_kind="context_marker",
                        turn_id=record.run_id,
                        thread_id=thread_id,
                        sequence=index,
                        payload={
                            "markerKind": record.item_kind,
                            "item": record.event,
                        },
                    )
                )
        return protocol_records

    async def attribution_snapshots(self, *, user_id, frontiers, select_evidence=None):  # noqa: ARG002
        from vestry.attribution.history import read_persisted_run_snapshot

        return tuple(read_persisted_run_snapshot(frontier) for frontier in frontiers)


@pytest.mark.asyncio
async def test_from_canonical_records_excludes_in_flight_run():
    fake = _FakeTurnControl(
        [
            *_committed("r1", "u1", "a1"),
            # in-flight current run: started persisted, no completion yet
            _started("current", "current-q"),
        ]
    )
    store = await CanonicalChatTranscriptStore.from_turn_control(
        fake,
        "sess-1",
        user_id="user-1",
        exclude_run_id="current",
    )
    assert fake.calls == [
        {
            "user_id": "user-1",
            "thread_id": "sess-1",
            "after_sequence": 0,
            "exclude_turn_id": "current",
        }
    ]
    assert _conversation_messages(store) == [
        *({"role": "user", "content": "u1"}, {"role": "assistant", "content": "a1"})
    ]


@pytest.mark.asyncio
async def test_from_canonical_records_preserves_tool_pair_order():
    active_run = "active-run"
    active_items = (
        response_item_from_message(
            role="user",
            content="晚餐 128",
            run_id=active_run,
        ),
        response_item_from_function_call(
            call_id="call-active",
            wire_tool_name="transaction_match",
            effective_tool_name="transaction_match",
            tool_ref="transaction_match@1",
            arguments='{"amount":128}',
            run_id=active_run,
            item_id="fc-active",
            output_index=0,
            provider_turn=0,
        ),
        response_item_from_function_call_output(
            call_id="call-active",
            output='{"matched":true}',
            run_id=active_run,
            item_id="fc-active:output",
            output_index=0,
            provider_turn=0,
        ),
        response_item_from_message(
            role="assistant",
            content="已匹配。",
            run_id=active_run,
            phase="final_answer",
        ),
    )
    active_records = [
        _rec(
            active_run,
            ITEM_KIND_RESPONSE_ITEM,
            item.model_dump(mode="json", exclude_none=True),
        )
        for item in active_items
    ]
    fake = _FakeTurnControl(
        [
            active_records[0],
            active_records[1],
            active_records[2],
            active_records[3],
            _completed(active_run, "已匹配。"),
        ]
    )

    store = await CanonicalChatTranscriptStore.from_turn_control(
        fake,
        "sess-1",
        user_id="user-1",
    )
    loop_input = (
        ContextAssembler(
            system_prompt="SYS",
            query="继续",
            transcript_store=store,
        )
        .assemble()
        .provider_input()
    )

    assert fake.calls == [
        {
            "user_id": "user-1",
            "thread_id": "sess-1",
            "after_sequence": 0,
            "exclude_turn_id": None,
        }
    ]
    assert loop_input == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "晚餐 128"},
        {
            "type": "function_call",
            "call_id": "call-active",
            "name": "transaction_match",
            "arguments": '{"amount":128}',
        },
        {
            "type": "function_call_output",
            "call_id": "call-active",
            "output": '{"matched":true}',
        },
        {
            "role": "assistant",
            "content": "已匹配。",
            "phase": "final_answer",
        },
        *store.verification_context_for_replay(),
        {"role": "user", "content": "继续"},
    ]


@pytest.mark.asyncio
async def test_from_canonical_records_no_thread_returns_empty():
    fake = _FakeTurnControl(list(_committed("r1", "u1", "a1")))
    store = await CanonicalChatTranscriptStore.from_turn_control(
        fake,
        None,
        user_id=None,
    )
    assert fake.calls == []
    assert _conversation_messages(store) == []
