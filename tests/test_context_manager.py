from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.orchestrator.context_manager import (
    ChatRunEventsTranscriptStore,
    ContextManager,
    ConversationTurn,
)
from vestry.runtime.chat_run_events import (
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
)
from vestry.runtime.contracts import RunOutput
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
)


class _FakeStore:
    def __init__(self, turns):
        self._turns = turns

    def history_pairs(self):
        return list(self._turns)


def test_context_manager_assembles_system_history_query():
    cm = ContextManager(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore([
            ConversationTurn(user="u1", assistant="a1"),
            ConversationTurn(user="u2", assistant="a2"),
        ]),
    )
    li = cm.build_loop_input()
    assert li == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "Q"},
    ]


def test_reserved_seams_default_none():
    cm = ContextManager(system_prompt="SYS", query="Q", transcript_store=_FakeStore([]))
    assert cm.token_info is None
    assert cm.checkpoint is None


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


def _checkpoint(run_id: str, replacement_history):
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
    store = ChatRunEventsTranscriptStore(
        records=(
            *_committed("r1", "u1", "a1"),
            _rec("r1", ITEM_KIND_EMITTED_EVENT, {"event": "phase"}),
            *_committed("r2", "u2", "a2"),
        )
    )
    assert store.history_pairs() == [
        ConversationTurn(user="u1", assistant="a1"),
        ConversationTurn(user="u2", assistant="a2"),
    ]


def test_chat_run_events_store_drops_incomplete_and_transient():
    store = ChatRunEventsTranscriptStore(
        records=(
            # complete, user-visible
            *_committed("r1", "u1", "a1"),
            # transient answer -> dropped
            *_committed("r2", "u2", "a2", visibility="transient"),
            # no completion -> dropped (in-flight)
            _started("r3", "u3"),
        )
    )
    assert store.history_pairs() == [ConversationTurn(user="u1", assistant="a1")]


def test_chat_run_events_store_reverse_scans_checkpoint():
    # Records before the newest context_checkpoint are pruned; only the
    # replacement history plus forward-replayed suffix contributes turns.
    replacement = [
        response_item_from_message(role="user", content="kept-u", run_id="ckpt"),
        response_item_from_message(role="assistant", content="kept-a", run_id="ckpt"),
    ]
    store = ChatRunEventsTranscriptStore(
        records=(
            *_committed("r0", "old-u", "old-a"),
            _checkpoint("ckpt", replacement),
            *_committed("r1", "u1", "a1"),
        )
    )
    assert store.history_pairs() == [
        ConversationTurn(user="kept-u", assistant="kept-a"),
        ConversationTurn(user="u1", assistant="a1"),
    ]


def test_chat_run_events_store_prefers_response_item_rollout():
    store = ChatRunEventsTranscriptStore(
        records=(
            _started("r1", "ignored-emitted-user"),
            _response_item("r1", "user", "response-u"),
            _response_item("r1", "assistant", "response-a"),
            _completed("r1", "response-a"),
        )
    )
    assert store.history_pairs() == [
        ConversationTurn(user="response-u", assistant="response-a")
    ]


def test_chat_run_events_store_ignores_uncommitted_response_items():
    store = ChatRunEventsTranscriptStore(
        records=(
            _response_item("orphan", "user", "response-u"),
            _response_item("orphan", "assistant", "response-a"),
        )
    )

    assert store.history_pairs() == []


def test_chat_run_events_store_drops_legacy_runs_without_typed_items():
    store = ChatRunEventsTranscriptStore(
        records=(
            _started("legacy-run", "legacy-u"),
            _rec(
                "legacy-run",
                ITEM_KIND_EMITTED_EVENT,
                {
                    "event": "run_completed",
                    "output": {
                        "answer": {"text": "legacy-a", "visibility": "user"}
                    },
                },
            ),
            *_committed("new-run", "response-u", "response-a"),
        )
    )

    assert store.history_pairs() == [
        ConversationTurn(user="response-u", assistant="response-a"),
    ]


def test_chat_run_events_store_drops_typed_answer_that_disagrees_with_document():
    store = ChatRunEventsTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "fabricated answer"),
            _completed("r1", "canonical answer"),
        )
    )

    assert store.history_messages() == []


def test_chat_run_events_store_drops_malformed_typed_item_as_a_whole_run():
    store = ChatRunEventsTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _rec("r1", ITEM_KIND_RESPONSE_ITEM, {"type": "message"}),
            _response_item("r1", "assistant", "a1"),
            _completed("r1", "a1"),
        )
    )

    assert store.history_messages() == []


def test_context_manager_keeps_financial_anxiety_context_for_budget_follow_up():
    store = ChatRunEventsTranscriptStore(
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
    cm = ContextManager(
        system_prompt="SYS",
        query="很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
        transcript_store=store,
    )

    assert cm.build_loop_input() == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "那我最近有点财务焦虑怎么办"},
        {
            "role": "assistant",
            "content": "先把财务焦虑拆成现金流、固定支出、缓冲金和可控消费。",
            "phase": "final_answer",
        },
        {
            "role": "user",
            "content": "很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
        },
    ]


def test_context_manager_replays_typed_tool_history_in_provider_order() -> None:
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
    store = ChatRunEventsTranscriptStore(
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

    loop_input = ContextManager(
        system_prompt="SYS",
        query="继续",
        transcript_store=store,
    ).build_loop_input()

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
        {"role": "user", "content": "继续"},
    ]


def test_chat_run_events_store_dedups_when_completion_precedes_start():
    # Defensive: even if rows arrive out of order (completion before its
    # start), a run must yield exactly one turn, not a duplicate.
    store = ChatRunEventsTranscriptStore(
        records=(
            _completed("r1", "a1"),
            _started("r1", "u1"),
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "a1"),
        )
    )
    assert store.history_pairs() == [ConversationTurn(user="u1", assistant="a1")]


def test_chat_run_events_store_replays_typed_run_without_emitted_start():
    store = ChatRunEventsTranscriptStore(
        records=(
            _response_item("r1", "user", "u1"),
            _response_item("r1", "assistant", "a1"),
            _completed("r1", "a1"),
        )
    )
    assert store.history_pairs() == [ConversationTurn(user="u1", assistant="a1")]


def test_chat_run_events_store_drops_completion_without_typed_items():
    store = ChatRunEventsTranscriptStore(records=(_completed("r1", "a1"),))
    assert store.history_pairs() == []


def test_chat_run_events_store_empty_and_malformed_are_safe():
    store = ChatRunEventsTranscriptStore(
        records=(
            _rec("r1", ITEM_KIND_EMITTED_EVENT, None),
            _rec("r1", ITEM_KIND_EMITTED_EVENT, {"event": "run_completed"}),
            _rec("", ITEM_KIND_EMITTED_EVENT, {"event": "run_started", "input": "x"}),
        )
    )
    assert store.history_pairs() == []
    assert ChatRunEventsTranscriptStore().history_pairs() == []


class _FakeEventStore:
    def __init__(self, records):
        self._records = records
        self.calls: list[dict] = []

    async def read_session_rollout(self, session_id, *, after_seq=0, user_id=None):
        self.calls.append(
            {"session_id": session_id, "after_seq": after_seq, "user_id": user_id}
        )
        return list(self._records)


@pytest.mark.asyncio
async def test_from_event_store_excludes_in_flight_run():
    fake = _FakeEventStore(
        [
            *_committed("r1", "u1", "a1"),
            # in-flight current run: started persisted, no completion yet
            _started("current", "current-q"),
        ]
    )
    store = await ChatRunEventsTranscriptStore.from_event_store(
        fake, "sess-1", exclude_run_id="current"
    )
    assert fake.calls == [{"session_id": "sess-1", "after_seq": 0, "user_id": None}]
    assert store.history_pairs() == [ConversationTurn(user="u1", assistant="a1")]


@pytest.mark.asyncio
async def test_from_event_store_no_session_id_returns_empty():
    fake = _FakeEventStore(list(_committed("r1", "u1", "a1")))
    store = await ChatRunEventsTranscriptStore.from_event_store(fake, None)
    assert fake.calls == []
    assert store.history_pairs() == []
