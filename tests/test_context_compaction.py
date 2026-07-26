from __future__ import annotations

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.runtime.loop.compaction import (
    ContextCompactionLimitError,
    ContextCompactionPolicy,
    ContextCompactor,
    build_compacted_history,
)


def test_build_compacted_history_keeps_recent_user_tail_and_summary() -> None:
    messages = [
        {"role": "user", "content": "old user " * 20},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "recent budget question"},
        {"role": "assistant", "content": "recent answer"},
    ]

    history = build_compacted_history(
        messages,
        summary_text="Summary of prior financial anxiety context.",
        max_user_message_tokens=20,
        created_for_run_id="run-compact",
    )

    assert [item.role for item in history] == ["user", "user"]
    assert history[0].content == "recent budget question"
    assert history[-1].content.startswith("Conversation summary:")
    assert "financial anxiety" in history[-1].content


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
    assert summary.startswith("Conversation summary:")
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
    assert "runtime-authoritative" not in history[-1].content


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
    assert "财务焦虑" in result.messages[0]["content"]
    assert "Conversation summary:" in result.messages[-1]["content"]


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
async def test_context_compactor_falls_back_on_summary_error() -> None:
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

    result = await compactor.compact_if_needed(
        messages,
        provider_input=[*messages, {"role": "user", "content": "budget"}],
        run_id="run-compact",
    )

    assert result.messages == messages
    assert result.checkpoint is None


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

    with pytest.raises(ContextCompactionLimitError, match="hard prompt limit"):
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
