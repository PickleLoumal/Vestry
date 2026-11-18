from __future__ import annotations

from contextlib import asynccontextmanager

import pytest

from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    tool_pool_request_payload,
)
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop.compaction import (
    SUMMARIZATION_PROMPT,
    SUMMARY_PREFIX,
    AutoCompactTokenLimitScope,
    ContextCompactionLimitError,
    ContextCompactionPolicy,
    ContextCompactor,
    build_compacted_history,
    insert_initial_context_before_last_real_user_or_summary,
    normalize_codex_provider_history,
    policy_from_model_info,
    prepare_compaction_input,
)
from vestry.runtime.loop.context_assembly import ContextBudget
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.providers.contracts import ProviderModelInfo
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    contextual_user_message,
    response_item_from_message,
)


def test_compaction_prompt_history_matches_codex_call_pair_normalization() -> None:
    normalized = normalize_codex_provider_history(
        [
            {
                "type": "function_call",
                "call_id": "missing-output",
                "name": "lookup",
                "arguments": "{}",
            },
            {
                "type": "function_call_output",
                "call_id": "orphan-output",
                "output": "orphan",
            },
        ]
    )

    assert normalized == [
        {
            "type": "function_call",
            "call_id": "missing-output",
            "name": "lookup",
            "arguments": "{}",
        },
        {
            "type": "function_call_output",
            "call_id": "missing-output",
            "output": "aborted",
        },
    ]


def test_compaction_retains_structured_user_text_and_source_identity() -> None:
    history = build_compacted_history(
        [
            {
                "role": "user",
                "run_id": "original-turn",
                "client_user_message_id": "input-1",
                "item_id": "run:user:1",
                "content": [
                    {"type": "input_text", "text": "Keep my constraint."},
                    {"type": "input_image", "image_url": "data:image/png;base64,AA=="},
                    {"type": "input_text", "text": "Use August only."},
                ],
            }
        ],
        summary_text="Progress",
        max_user_message_tokens=20_000,
        created_for_run_id="current-turn",
    )
    assert history[0].content == "Keep my constraint.\nUse August only."
    assert history[0].run_id == "original-turn"
    assert history[0].client_user_message_id == "input-1"
    assert history[0].item_id == "run:user:1"
    assert history[-1].run_id == "current-turn"


@pytest.mark.asyncio
async def test_compaction_trims_only_after_server_context_overflow() -> None:
    import httpx

    calls = []
    source = [
        {"type": "function_call", "call_id": "old", "name": "read", "arguments": "{}"},
        {"type": "function_call", "call_id": "keep", "name": "read", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "old", "output": "old result"},
        {
            "type": "function_call_output",
            "call_id": "keep",
            "output": "important result",
        },
        {"role": "user", "content": "Current question."},
    ]

    async def summarize(items):
        calls.append(items)
        if len(calls) == 1:
            request = httpx.Request("POST", "https://contract.invalid/responses")
            response = httpx.Response(
                400,
                request=request,
                json={"error": {"code": "context_length_exceeded"}},
            )
            raise httpx.HTTPStatusError(
                "Context overflow", request=request, response=response
            )
        return "Summary"

    result = await ContextCompactor(
        policy=ContextCompactionPolicy(True, 10_000, 1, 20_000),
        summarizer=summarize,
    ).compact_if_needed(source, provider_input=source, run_id="r")
    assert calls[0] == source
    assert calls[1] == [source[1], source[3], source[4]]
    assert source[2]["output"] == "old result"
    assert result.checkpoint is not None


@pytest.mark.asyncio
async def test_compaction_recovers_from_actual_deepseek_context_error():
    from vestry.infrastructure.clients.deepseek_responses import _deepseek_http_error

    error = _deepseek_http_error(
        status_code=400,
        headers={},
        body=(
            b'{"error":{"code":"invalid_request_error","message":'
            b'"This model maximum context length is 1048576 tokens. '
            b'However, you requested 1329811 tokens."}}'
        ),
    )
    calls = []

    async def summarize(items):
        calls.append(items)
        if len(calls) == 1:
            raise error
        return "Keep the active task."

    result = await ContextCompactor(
        policy=ContextCompactionPolicy(True, 100, 1, 100),
        summarizer=summarize,
    ).compact_if_needed(
        [{"role": "user", "content": "old"}, {"role": "user", "content": "active"}],
        provider_input=[],
        reported_active_context_tokens=100,
        run_id="deepseek",
    )
    assert error.error_code == "context_length_exceeded"
    assert [len(items) for items in calls] == [2, 1]
    assert result.checkpoint is not None


@pytest.mark.asyncio
async def test_compaction_estimate_alone_never_discards_history() -> None:
    history = [
        {"role": "user", "content": "read"},
        {
            "type": "function_call",
            "call_id": "large",
            "name": "read",
            "arguments": "{}",
        },
        {"type": "function_call_output", "call_id": "large", "output": "x" * 80_000},
    ]
    seen = []

    async def summarize(items):
        seen.append(items)
        return "Summary"

    await ContextCompactor(
        policy=ContextCompactionPolicy(True, 1_000, 100, 20_000), summarizer=summarize
    ).compact_if_needed(history, provider_input=history, run_id="r")
    assert seen == [history]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["overflow", "permission", "cancelled"])
async def test_compaction_failure_never_installs_a_partial_history(reason):
    import asyncio

    import httpx

    seen = []
    history = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "second"},
    ]

    async def summarize(items):
        seen.append(items)
        if reason == "cancelled":
            raise asyncio.CancelledError
        request = httpx.Request("POST", "https://contract.invalid/responses")
        response = httpx.Response(
            400,
            request=request,
            json={
                "error": {
                    "code": "context_length_exceeded"
                    if reason == "overflow"
                    else "permission_denied"
                }
            },
        )
        raise httpx.HTTPStatusError(
            "request failed", request=request, response=response
        )

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(True, 10_000, 1, 20_000), summarizer=summarize
    )
    with pytest.raises(
        asyncio.CancelledError if reason == "cancelled" else ContextCompactionLimitError
    ):
        await compactor.compact_if_needed(history, provider_input=history, run_id="r")
    assert [len(items) for items in seen] == (
        [2, 1, 0] if reason == "overflow" else [2]
    )
    assert history == [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "second"},
    ]


def test_compaction_request_budget_includes_its_fixed_prefix() -> None:
    prefix = [{"role": "system", "content": "Financial system contract."}]
    history = [{"role": "user", "content": "Analyze my cash flow."}]

    projection = prepare_compaction_input(
        history,
        request_prefix=prefix,
    )

    assert projection.input_budget == ContextBudget.capture(
        [
            *prefix,
            *history,
            {"role": "user", "content": SUMMARIZATION_PROMPT},
        ]
    )


def test_build_compacted_history_retains_recent_real_user_messages() -> None:
    messages = [
        {"role": "user", "content": "Run the full monthly CFO automation."},
        {"role": "assistant", "content": "The automation is complete."},
        {"role": "user", "content": "Set a sensible Shanghai social budget."},
        {"role": "assistant", "content": "Working on that budget."},
    ]

    history = build_compacted_history(
        messages,
        summary_text="Summary of prior financial anxiety context.",
        max_user_message_tokens=100,
        created_for_run_id="run-compact",
    )

    assert [item.role for item in history] == ["user", "user", "user"]
    assert [item.content for item in history[:-1]] == [
        "Run the full monthly CFO automation.",
        "Set a sensible Shanghai social budget.",
    ]
    assert history[-1].content.startswith(SUMMARY_PREFIX)
    assert "financial anxiety" in history[-1].content


def test_build_compacted_history_preserves_real_user_text_exactly() -> None:
    original_request = "  Rank merchants over the last 90 days.\n"

    history = build_compacted_history(
        [{"role": "user", "content": original_request}],
        summary_text="Merchant aggregation is in progress.",
        max_user_message_tokens=100,
        created_for_run_id="run-exact-intent",
    )

    assert history[0].content == original_request


def test_build_compacted_history_retains_real_users_and_drops_runtime_context() -> None:
    history = build_compacted_history(
        [
            {
                "role": "user",
                "content": "Use my Shanghai ledger and answer in Chinese.",
            },
            {
                "role": "user",
                "content": "Which merchants drove my spending over the last 90 days?",
            },
            contextual_user_message(
                source="runtime_evidence_update", content="Evidence catalog."
            ),
            contextual_user_message(
                source="runtime_progress_closeout",
                content="Deliver the answer now.",
            ),
            contextual_user_message(
                source="runtime_discovered_tools",
                content='{"results":[]}',
            ),
        ],
        summary_text="Merchant queries are complete.",
        max_user_message_tokens=100,
        created_for_run_id="run-merchant-analysis",
    )

    assert [item.role for item in history] == ["user", "user", "user"]
    assert [item.content for item in history[:-1]] == [
        "Use my Shanghai ledger and answer in Chinese.",
        "Which merchants drove my spending over the last 90 days?",
    ]
    assert "Runtime evidence update" not in str(history)


def test_compaction_policy_is_derived_from_current_model_metadata() -> None:
    policy = policy_from_model_info(
        ProviderModelInfo(
            context_window=1_000_000,
            effective_context_window_percent=95,
            source_url="https://provider.example/models/current",
        ),
        enabled=True,
    )

    assert policy == ContextCompactionPolicy(
        enabled=True,
        max_prompt_tokens=950_000,
        compact_at_tokens=900_000,
        retained_user_message_tokens=20_000,
    )
    assert SUMMARY_PREFIX == (
        "Another language model started to solve this problem and produced a "
        "summary of its thinking process. You also have access to the state of "
        "the tools that were used by that language model. Use this to build on "
        "the work that has already been done and avoid duplicating work. Here "
        "is the summary produced by the other language model, use the "
        "information in this summary to assist with your own analysis:"
    )


def test_compaction_uses_the_larger_of_output_reserve_and_estimation_margin() -> None:
    policy = policy_from_model_info(
        ProviderModelInfo(
            context_window=262_144,
            effective_context_window_percent=95,
            source_url="https://provider.example/models/qwen36",
        ),
        enabled=True,
        reserved_output_tokens=81_920,
    )

    assert policy.max_prompt_tokens == 180_224
    assert policy.compact_at_tokens == 180_224
    assert policy.reserved_output_tokens == 81_920


def test_build_compacted_history_truncates_the_newest_oversized_user_message() -> None:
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


def test_compacted_summary_contains_only_summarizer_output() -> None:
    history = build_compacted_history(
        [{"role": "user", "content": "年底财务预测"}],
        summary_text="Forecast work in progress.",
        max_user_message_tokens=40,
        created_for_run_id="run-digest",
    )

    summary = history[-1].content
    assert summary == f"{SUMMARY_PREFIX}\nForecast work in progress."
    assert "runtime-authoritative" not in summary


def test_mid_turn_compaction_inserts_context_before_last_real_message() -> None:
    history = build_compacted_history(
        [
            {"role": "user", "content": "Older user request."},
            {"role": "user", "content": "Current user request."},
        ],
        summary_text="Work is in progress.",
        max_user_message_tokens=100,
        created_for_run_id="run-insertion",
    )
    history.insert(
        -1,
        response_item_from_message(
            role="assistant",
            content="Latest completed assistant work.",
            run_id="run-insertion",
        ),
    )

    replacement = insert_initial_context_before_last_real_user_or_summary(
        history,
        [
            response_item_from_message(
                role="system",
                content="Canonical current context.",
                run_id="run-insertion",
            )
        ],
    )

    assert [item.content for item in replacement] == [
        "Older user request.",
        "Current user request.",
        "Canonical current context.",
        "Latest completed assistant work.",
        f"{SUMMARY_PREFIX}\nWork is in progress.",
    ]


@pytest.mark.asyncio
async def test_context_compactor_returns_checkpoint_when_over_threshold() -> None:
    started = []

    async def summarize(messages):
        assert len(messages) == 4
        return "The user was anxious about spending and wanted a June budget."

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=300,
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
        on_compaction_started=started.append,
    )

    assert result.checkpoint is not None
    assert result.messages == [
        item.model_dump(mode="json", exclude_none=True)
        for item in result.checkpoint.replacement_history
    ]
    assert result.checkpoint.reason == "token_budget"
    assert result.checkpoint.created_for_run_id == "run-compact"
    assert [item["role"] for item in result.messages] == ["user", "user", "user"]
    assert "财务焦虑怎么办" in result.messages[0]["content"]
    assert "真实历史开支" in result.messages[1]["content"]
    assert result.messages[-1]["content"].startswith(SUMMARY_PREFIX)
    assert started == [result.projection]


@pytest.mark.asyncio
async def test_context_compactor_skips_when_under_threshold() -> None:
    started = []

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
        on_compaction_started=started.append,
    )

    assert result.messages == messages
    assert result.checkpoint is None
    assert started == []


@pytest.mark.asyncio
async def test_context_compactor_uses_reported_active_tokens_when_available() -> None:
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
        reported_active_context_tokens=90_000,
        run_id="run-provider-usage",
    )

    assert result.checkpoint is not None


@pytest.mark.asyncio
async def test_reported_active_tokens_replace_local_estimate() -> None:
    async def summarize(_messages):  # pragma: no cover - should not be called
        raise AssertionError("server-observed usage is authoritative")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=120_000,
            compact_at_tokens=1_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )

    result = await compactor.compact_if_needed(
        [{"role": "user", "content": "short"}],
        provider_input=[{"role": "user", "content": "x" * 20_000}],
        reported_active_context_tokens=100,
        run_id="run-server-authoritative",
    )

    assert result.checkpoint is None


@pytest.mark.asyncio
async def test_body_after_prefix_without_prefill_counts_no_soft_growth() -> None:
    async def summarize(_messages):  # pragma: no cover - should not be called
        raise AssertionError("missing prefill must not charge the fixed prefix")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=120_000,
            compact_at_tokens=80_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )

    result = await compactor.compact_if_needed(
        [{"role": "user", "content": "small growth"}],
        provider_input=[{"role": "user", "content": "small growth"}],
        reported_active_context_tokens=90_000,
        token_limit_scope=AutoCompactTokenLimitScope.BODY_AFTER_PREFIX,
        run_id="run-body-after-prefix-no-prefill",
    )

    assert result.checkpoint is None


@pytest.mark.asyncio
async def test_context_compactor_scopes_soft_limit_after_prefill() -> None:
    async def summarize(_messages):  # pragma: no cover - should not be called
        raise AssertionError("fixed prefill must not trigger soft compaction")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=120_000,
            compact_at_tokens=80_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [{"role": "user", "content": "small growth"}]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=messages,
        reported_active_context_tokens=90_000,
        prefill_input_tokens=85_000,
        token_limit_scope=AutoCompactTokenLimitScope.BODY_AFTER_PREFIX,
        run_id="run-body-after-prefix",
    )

    assert result.checkpoint is None


@pytest.mark.asyncio
async def test_context_compactor_still_enforces_full_window_with_prefill() -> None:
    async def summarize(_messages):
        return "Hard context cap reached."

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=120_000,
            compact_at_tokens=80_000,
            retained_user_message_tokens=40,
        ),
        summarizer=summarize,
    )
    messages = [{"role": "user", "content": "small growth"}]

    result = await compactor.compact_if_needed(
        messages,
        provider_input=messages,
        reported_active_context_tokens=120_000,
        prefill_input_tokens=119_000,
        token_limit_scope=AutoCompactTokenLimitScope.BODY_AFTER_PREFIX,
        run_id="run-full-window",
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
async def test_context_compactor_rejects_empty_summary() -> None:
    async def summarize(_messages):
        return " \n"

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
            run_id="run-empty-summary",
        )


@pytest.mark.asyncio
async def test_compactor_fails_safe_when_summary_error_exceeds_hard_limit() -> None:
    async def summarize(_messages):
        raise RuntimeError("summarizer down")

    compactor = ContextCompactor(
        policy=ContextCompactionPolicy(
            enabled=True,
            max_prompt_tokens=300,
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


def test_local_compaction_projection_keeps_parallel_tool_frontier_intact() -> None:
    recent = {"role": "user", "content": "current financial request"}
    projection = prepare_compaction_input(
        [
            {
                "type": "function_call",
                "call_id": "call-1",
                "name": "ledger_query",
                "arguments": "x" * 8_000,
            },
            {
                "type": "function_call",
                "call_id": "call-2",
                "name": "budget_query",
                "arguments": "y" * 8_000,
            },
            {
                "type": "function_call_output",
                "call_id": "call-1",
                "output": "first",
            },
            {
                "type": "function_call_output",
                "call_id": "call-2",
                "output": "second",
            },
            recent,
        ],
    )

    assert len(projection.messages) == 5
    assert projection.messages[-1] == recent
    assert projection.removed_history_groups == 0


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
            order.append("begin")
            return None

        async def __aexit__(self, *_args):
            order.append("commit")
            return None

    class _Connection:
        def transaction(self):
            return _Transaction()

        async def fetch(self, query, *_args):
            assert "rag_response_history_records" in query
            order.append("history_tail")
            return []

        async def execute(self, query, *args):
            if "pg_advisory_xact_lock" in query:
                assert args == ("chat-run-lifecycle:run-atomic",)
                order.append("lock_run")
                return
            assert "INSERT INTO rag_response_history_records" in query
            order.append("history_append")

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
        tool_pool_request=tool_pool_request_payload(
            ToolPoolRequest(provider="xai", model="grok-test")
        ),
        frontier_index=1,
        loop_state=ResponsesLoopState.create(
            compaction_initial_input=({"role": "user", "content": "continue"},),
        ),
        next_input=[{"role": "user", "content": "continue"}],
        contract_snapshot=IntentContractSnapshot(
            system_prompt="system",
            active_user_request="continue",
            tool_snapshot_id="sha256:" + "1" * 64,
            provider="xai",
            provider_model="grok-test",
        ),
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
    assert order == [
        "begin",
        "lock_run",
        "history_tail",
        "durable_frontier",
        "history_append",
        "context_checkpoint",
        "commit",
    ]


@pytest.mark.parametrize("scope", list(AutoCompactTokenLimitScope))
@pytest.mark.parametrize("prefix", [0, 598_000, 929_873])
def test_reported_deepseek_input_crosses_the_hard_cap_with_any_prefix(scope, prefix):
    from vestry.runtime.providers.model_info import resolve_provider_model_info

    info = resolve_provider_model_info(provider="deepseek", model="deepseek-flash")
    policy = policy_from_model_info(info, enabled=True, reserved_output_tokens=131_072)
    assert policy.max_prompt_tokens == 917_504
    assert ContextCompactor.needs_compaction(
        policy, 929_873, prefill_input_tokens=prefix, token_limit_scope=scope
    )
    assert not ContextCompactor.needs_compaction(
        policy, 917_503, prefill_input_tokens=prefix, token_limit_scope=scope
    )
    assert info.effective_context_window(reserved_output_tokens=8192) == 996_147
    with pytest.raises(ContextCompactionLimitError):
        policy_from_model_info(info, enabled=True, reserved_output_tokens=1_048_576)
