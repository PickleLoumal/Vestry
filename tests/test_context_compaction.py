from __future__ import annotations

from contextlib import asynccontextmanager

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop.compaction import (
    ACTIVE_OBJECTIVE_RULE,
    SUMMARIZATION_PROMPT,
    SUMMARY_PREFIX,
    ContextCompactionLimitError,
    ContextCompactionPolicy,
    ContextCompactor,
    build_compacted_history,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    response_item_from_message,
)


def test_build_compacted_history_keeps_only_the_active_user_objective() -> None:
    messages = [
        {"role": "user", "content": "Run the full monthly CFO automation."},
        {"role": "assistant", "content": "The automation is complete."},
        {"role": "user", "content": "Set a sensible Shanghai social budget."},
        {"role": "assistant", "content": "Working on that budget."},
    ]

    history = build_compacted_history(
        messages,
        summary_text="Summary of prior financial anxiety context.",
        max_user_message_tokens=20,
        created_for_run_id="run-compact",
    )

    assert [item.role for item in history] == ["user", "user"]
    assert history[0].content == "Set a sensible Shanghai social budget."
    assert "full monthly CFO automation" not in str(history)
    assert history[-1].content.startswith(SUMMARY_PREFIX)
    assert "financial anxiety" in history[-1].content
    assert ACTIVE_OBJECTIVE_RULE in history[-1].content


def test_compaction_prompt_matches_pinned_codex_source() -> None:
    assert SUMMARIZATION_PROMPT == (
        "You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff "
        "summary for another LLM that will resume the task.\n\n"
        "Include:\n"
        "- Current progress and key decisions made\n"
        "- Important context, constraints, or user preferences\n"
        "- What remains to be done (clear next steps)\n"
        "- Any critical data, examples, or references needed to continue\n\n"
        "Be concise, structured, and focused on helping the next LLM seamlessly "
        "continue the work.\n"
    )
    assert SUMMARY_PREFIX == (
        "Another language model started to solve this problem and produced a "
        "summary of its thinking process. You also have access to the state of "
        "the tools that were used by that language model. Use this to build on "
        "the work that has already been done and avoid duplicating work. Here "
        "is the summary produced by the other language model, use the "
        "information in this summary to assist with your own analysis:"
    )


def test_build_compacted_history_truncates_an_oversized_active_objective() -> None:
    messages = [
        {"role": "user", "content": "older message must not leapfrog the boundary"},
        {"role": "assistant", "content": "older answer"},
        {"role": "user", "content": "boundary-" * 20},
        {"role": "assistant", "content": "recent answer"},
        {"role": "user", "content": "newest-" * 20},
    ]

    history = build_compacted_history(
        messages,
        summary_text="Summary.",
        max_user_message_tokens=4,
        created_for_run_id="run-boundary",
    )

    assert [item.role for item in history] == ["user", "user"]
    assert history[0].content.startswith("ne")
    assert "tokens truncated" in history[0].content
    assert "older message" not in str(history)


def test_build_compacted_history_drops_previous_compaction_summary() -> None:
    messages = [
        {
            "role": "user",
            "content": f"{SUMMARY_PREFIX}\nPrevious summary must not recurse.",
        },
        {"role": "user", "content": "real user intent"},
    ]

    history = build_compacted_history(
        messages,
        summary_text="Fresh summary.",
        max_user_message_tokens=100,
        created_for_run_id="run-recompact",
    )

    assert [item.content for item in history[:-1]] == ["real user intent"]
    assert history[-1].content.count(SUMMARY_PREFIX) == 1
    assert "Previous summary" not in history[-1].content


def test_compacted_summary_carries_runtime_turn_state_digest() -> None:
    """Loaded skills and discovered capabilities must survive compaction.

    Regression: the LLM summary alone loses procedural state, so the model
    reloads the same skills and reruns tool_search after every compaction,
    re-inflating the context in an unbounded loop.
    """

    state = ToolRuntimeState(
        discovered_capabilities={
            "quant_deep_scan@1": DiscoveredCapability(
                tool_ref="quant_deep_scan@1",
                schema_digest="digest-a",
                catalog_revision="rev-1",
                discovered_at_turn=1,
                source="tool_search",
            ),
        },
        active_skills=["pf-financial-analyst", "dream-profile"],
    )
    token = set_active_tool_runtime_state(state)
    try:
        history = build_compacted_history(
            [{"role": "user", "content": "年底财务预测"}],
            summary_text="Forecast work in progress.",
            max_user_message_tokens=40,
            created_for_run_id="run-digest",
        )
    finally:
        reset_active_tool_runtime_state(token)

    summary = history[-1].content
    assert summary.startswith(SUMMARY_PREFIX)
    assert "runtime-authoritative" in summary
    assert "pf-financial-analyst, dream-profile" in summary
    assert "quant_deep_scan@1" in summary
    assert "do NOT run tool_search for them again" in summary


def test_compacted_summary_has_no_digest_without_runtime_state() -> None:
    history = build_compacted_history(
        [{"role": "user", "content": "hello"}],
        summary_text="Plain summary.",
        max_user_message_tokens=40,
        created_for_run_id="run-plain",
    )
    assert "Turn state (runtime-authoritative" not in history[-1].content


@pytest.mark.asyncio
async def test_context_compactor_returns_checkpoint_when_over_threshold() -> None:
    async def summarize(messages):
        assert len(messages) == 4
        return "The user was anxious about spending and wanted a June budget."

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=30,
            compact_at_tokens=20,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [
        {"role": "user", "content": "那我最近有点财务焦虑怎么办"},
        {"role": "assistant", "content": "先把焦虑拆成现金流、固定支出、缓冲金。"},
        {
            "role": "user",
            "content": "很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
        },
        {"role": "assistant", "content": "预算应该控制餐饮和订阅。"},
    ]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=[
            {"role": "system", "content": "SYS"},
            *messages,
            {"role": "user", "content": "继续细化"},
        ],
        run_id="run-compact",
    )

    assert result.checkpoint is not None
    assert result.messages == [
        item.model_dump(mode="json", exclude_none=True)
        for item in result.checkpoint.replacement_history
    ]
    assert result.checkpoint.reason == "token_budget"
    assert result.checkpoint.created_for_run_id == "run-compact"
    assert "真实历史开支" in result.messages[0]["content"]
    assert "财务焦虑怎么办" not in str(result.messages)
    assert result.messages[-1]["content"].startswith(SUMMARY_PREFIX)


@pytest.mark.asyncio
async def test_context_compactor_skips_when_under_threshold() -> None:
    async def summarize(_messages):  # pragma: no cover - should not be called
        raise AssertionError("summarizer should not run")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=1_000,
            compact_at_tokens=900,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [{"role": "user", "content": "short"}]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=[*messages, {"role": "user", "content": "short"}],
        run_id="run-compact",
    )

    assert result.messages == messages
    assert result.checkpoint is None


@pytest.mark.asyncio
async def test_context_compactor_uses_provider_prompt_tokens_when_available() -> None:
    async def summarize(_messages):
        return "Provider usage crossed the active-context limit."

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=120_000,
            compact_at_tokens=80_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [{"role": "user", "content": "short"}]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=messages,
        provider_prompt_tokens=90_000,
        run_id="run-provider-usage",
    )

    assert result.checkpoint is not None


@pytest.mark.asyncio
async def test_context_compactor_fails_closed_on_summary_error() -> None:
    async def summarize(_messages):
        raise RuntimeError("summarizer down")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=1_000,
            compact_at_tokens=10,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [{"role": "user", "content": "expensive month " * 20}]

    with pytest.raises(ContextCompactionLimitError, match="token threshold"):
        await compactor.compact_if_needed(
            messages,
            provider_input=[*messages, {"role": "user", "content": "budget"}],
            run_id="run-compact",
        )


@pytest.mark.asyncio
async def test_compactor_fails_safe_when_summary_error_exceeds_hard_limit() -> None:
    async def summarize(_messages):
        raise RuntimeError("summarizer down")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=20,
            compact_at_tokens=10,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )

    with pytest.raises(ContextCompactionLimitError, match="token threshold"):
        await compactor.compact_if_needed(
            [{"role": "user", "content": "expensive month " * 20}],
            provider_input=[
                {"role": "user", "content": "expensive month " * 20},
                {"role": "user", "content": "budget"},
            ],
            run_id="run-over-limit",
        )


@pytest.mark.asyncio
async def test_large_tool_output_triggers_from_exact_provider_input() -> None:
    summarized: list[list[dict]] = []

    async def summarize(messages):
        summarized.append(messages)
        return (
            "The ledger search found many rows; the final answer retained the result."
        )

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=10_000,
            compact_at_tokens=1_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [
        {"role": "user", "content": "查全部交易"},
        {
            "type": "function_call",
            "call_id": "call-large",
            "name": "ledger_search",
            "arguments": "{}",
        },
        {
            "type": "function_call_output",
            "call_id": "call-large",
            "output": '{"rows":"' + ("x" * 8_000) + '"}',
        },
        {"role": "assistant", "content": "已汇总。"},
    ]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=[
            {"role": "system", "content": "SYS"},
            *messages,
            {"role": "user", "content": "继续"},
        ],
        run_id="run-tool-budget",
    )

    assert result.checkpoint is not None
    assert result.input_budget.estimated_tokens > 1_000
    assert summarized == [messages]


@pytest.mark.asyncio
async def test_durable_frontier_and_context_checkpoint_share_one_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []

    class _Transaction:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *_args):
            return None

    class _Connection:
        def transaction(self):
            return _Transaction()

        async def fetchrow(self, _query, *_args):
            order.append("durable_frontier")
            return {"frontier_index": 1}

    connection = _Connection()

    class _Memory:
        @asynccontextmanager
        async def _connection(self):
            yield connection

    async def _append_checkpoint(_self, conn, **_kwargs):
        assert conn is connection
        order.append("context_checkpoint")
        return [object()]

    from vestry.runtime import chat_run_events

    monkeypatch.setattr(
        chat_run_events.ChatRunEventStore,
        "append_context_checkpoint_on_connection",
        _append_checkpoint,
    )

    checkpoint = IntentFrontierCheckpoint(
        run_id="run-atomic",
        session_id="session-atomic",
        user_id="user-atomic",
        actor="user-atomic",
        query="continue",
        provider="xai",
        provider_model="grok-test",
        runtime_metadata={},
        frontier_index=1,
        next_input=[{"role": "user", "content": "continue"}],
    )
    context_checkpoint = ContextCheckpointItem(
        message="summary",
        replacement_history=[
            response_item_from_message(
                role="user",
                content="summary",
                run_id="run-atomic",
            )
        ],
        original_item_count=2,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-atomic",
    )

    saved = await DurableIntentCheckpointStore(memory=_Memory()).save(
        checkpoint,
        lease_id="00000000-0000-0000-0000-000000000001",
        context_checkpoint=context_checkpoint,
    )

    assert saved is True
    assert order == ["durable_frontier", "context_checkpoint"]
