from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from vestry.attribution.run import AttributionRun
from vestry.ledger.repositories.ledger import LedgerReportingContext
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolResultSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted, RuntimeTextDelta
from vestry.runtime.loop.models import (
    AgentOutcome,
    TurnExecutionContext,
    TurnRequest,
    TurnRoute,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderGenerationPolicy,
    ProviderName,
    ResolvedProvider,
)


class _Client:
    enabled = True

    async def prewarm_transport(self) -> None:  # pragma: no cover - protocol shape
        return None

    async def close(self) -> None:  # pragma: no cover - protocol shape
        return None

    async def create(
        self,
        **kwargs: Any,
    ) -> Any:  # pragma: no cover - fake loop owns IO
        raise AssertionError(f"unexpected provider call: {kwargs}")


def _final_identity() -> dict[str, object]:
    return {
        "response_id": None,
        "item_id": "test-final-answer",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def _empty_tool_snapshot(*, automation_id: str | None = None):
    return compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=()),
        request=(
            ToolPoolRequest(mode="automation", automation_id=automation_id)
            if automation_id is not None
            else None
        ),
    )


def _terminal_tool_snapshot(*, automation_id: str):
    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"decision": "no_change"}

    async def resolve(_output: dict[str, object]) -> object:
        return None

    def validate(output: object) -> object:
        return output

    tool = ToolDef(
        name="dream_profile_commit",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="Commit the Dream profile.",
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=validate,
            automation_completion_resolver=resolve,
        ),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("dream_profile", "*", "write"),),
        ),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    return compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=(tool,)),
        request=ToolPoolRequest(
            mode="automation",
            automation_id=automation_id,
            enabled_tool_names=frozenset({tool.name}),
        ),
    )


def _execution_context(
    *,
    route: TurnRoute = TurnRoute.AGENTIC,
    query: str = "你好",
    provider: ProviderName = ProviderName.GLM,
    provider_model: str = "glm-test",
    provider_options: dict[str, Any] | None = None,
    extra_metadata: dict[str, Any] | None = None,
    requires_tool_free_finalization_for_unphased_text: bool = False,
    generation_policy: ProviderGenerationPolicy | None = None,
) -> TurnExecutionContext:
    metadata: dict[str, Any] = {
        "actor": "user-1",
        "user_id": "user-1",
        "intent_lease_id": "lease-1",
    }
    if provider_options is not None:
        metadata["provider_options"] = provider_options
    if extra_metadata is not None:
        metadata.update(extra_metadata)
    request = TurnRequest(
        run_id="run-loop-execution",
        query=query,
        provider=provider,
        provider_model=provider_model,
        session_id="session-loop-execution",
        metadata=metadata,
    )
    return TurnExecutionContext(
        request=request,
        provider=ResolvedProvider(
            name=provider,
            model=provider_model,
            client=_Client(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
            generation_policy=generation_policy or ProviderGenerationPolicy(),
        ),
        emitter=RunEventEmitter(run_id=request.run_id, start_sequence=7),
        route=route,
    )


@pytest.mark.asyncio
async def test_automation_prompt_requires_final_publication_after_all_tools(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    from vestry.runtime.loop import execution

    automation_id = UUID("00000000-0000-0000-0000-000000000123")
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(automation_root=tmp_path),
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(automation_id=str(automation_id)),
        system_prompt_builder=lambda **_: "system",
    )
    context = _execution_context(
        query="生成今晚的完整 CFO 每日简报。",
        extra_metadata={
            "automation_name": "CFO daily brief",
        },
    )

    prompt = await executor._build_system_prompt(context)

    assert "after all research, calculations, other tool calls" in prompt
    assert "the only tool call in that provider turn" in prompt
    assert "the final tool call of the attempt" in prompt
    assert "Report the finding, not the Automation's activity" in prompt
    assert "add information instead of repeating it" in prompt
    assert "do not add an H1 or standfirst to `body_markdown`" in prompt
    assert "runtime publishes its `body_markdown` verbatim" in prompt
    assert prompt.index("## Automation memory.md") < prompt.index(
        "## Automation publication protocol"
    )


@pytest.mark.asyncio
async def test_automation_prompt_fails_when_durable_memory_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    from vestry.runtime.loop import execution

    def _fail_memory_read(*_args: Any, **_kwargs: Any) -> str:
        raise OSError("memory unavailable")

    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(automation_root=tmp_path),
    )
    monkeypatch.setattr(
        "vestry.automation.memory_store.AutomationMemoryStore.read",
        _fail_memory_read,
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )

    with pytest.raises(OSError, match="memory unavailable"):
        await executor._build_system_prompt(
            _execution_context(
                query="Prepare the complete brief.",
                extra_metadata={
                    "automation_id": "00000000-0000-0000-0000-000000000124",
                    "automation_name": "Daily brief",
                },
            ),
        )


@pytest.mark.asyncio
async def test_terminal_tool_replaces_model_authored_publication_protocol(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    from vestry.runtime.loop import execution

    automation_id = "00000000-0000-0000-0000-000000000125"
    monkeypatch.setattr(
        execution,
        "get_settings",
        lambda: SimpleNamespace(automation_root=tmp_path),
    )
    executor = execution.AgentTurnExecutor(
        tool_registry=_terminal_tool_snapshot(automation_id=automation_id),
        system_prompt_builder=lambda **_: "system",
    )

    prompt = await executor._build_system_prompt(
        _execution_context(
            query="Consolidate the Dream profile.",
            extra_metadata={
                "automation_id": automation_id,
                "automation_name": "Dream profile consolidation",
            },
        ),
    )

    assert "## Automation terminal tool protocol" in prompt
    assert "`dream_profile_commit` owns" in prompt
    assert "without another model turn" in prompt
    assert "## Automation publication protocol" not in prompt
    assert "MUST call `automation_finalize`" not in prompt


@pytest.mark.asyncio
async def test_system_prompt_does_not_duplicate_active_intent_contract() -> None:
    from vestry.runtime.loop import execution

    query = "请用中文排名过去 90 天商户, 找小额重复扣款并给削减顺序。"
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )

    prompt = await executor._build_system_prompt(_execution_context(query=query))

    assert prompt == "system"


@pytest.mark.asyncio
async def test_system_prompt_omits_skill_discovery_when_skill_is_unavailable() -> None:
    from vestry.runtime.loop import execution

    captured: dict[str, Any] = {}

    def build_prompt(**kwargs: Any) -> str:
        captured.update(kwargs)
        return "system"

    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=build_prompt,
    )

    await executor._build_system_prompt(_execution_context(query="Analyze my budget."))

    section = str(captured["skill_runtime_section"])
    assert "Always-loaded internal protocols" in section
    assert "Available skills (discovery only)" not in section
    assert "### Blocking rules" not in section


@pytest.mark.asyncio
async def test_direct_route_skips_dynamic_context_and_full_tool_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    captured: dict[str, Any] = {}

    class _FakeLoop(ModelToolLoop):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            captured["constructor"] = kwargs

        async def run(self, **kwargs: Any):
            captured["run"] = kwargs
            yield RuntimeTextDelta(text="你好!")
            yield RuntimeCompleted(
                response_id="response-1",
                usage={},
                final_response_identity=_final_identity(),
            )

    async def _unexpected_dependency() -> Any:
        raise AssertionError("direct route loaded a dynamic dependency")

    def _unexpected_prompt(**_: Any) -> str:
        raise AssertionError("direct route built the full system prompt")

    monkeypatch.setattr(execution, "ModelToolLoop", _FakeLoop)
    executor = execution.AgentTurnExecutor(
        tool_registry=compile_tool_execution_snapshot(
            ToolRegistry(
                tool_defs=(
                    ToolDef(
                        name="expensive_tool",
                        input_schema={
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                        handler=_unexpected_dependency,
                        display=ToolDisplaySpec(capability_kind="read"),
                    ),
                )
            )
        ),
        system_prompt_builder=_unexpected_prompt,
        bookkeeping_schema_provider=_unexpected_dependency,
        active_goal_provider=_unexpected_dependency,
        memory_service=object(),  # type: ignore[arg-type]
    )
    context = _execution_context(
        route=TurnRoute.DIRECT,
        provider=ProviderName.DEEPSEEK,
        provider_model="deepseek-test",
    )

    outcome = await executor(context)

    assert outcome.draft_markdown == "你好!"
    assert captured["constructor"]["tool_registry"].provider_tools() == []
    assert "custom_tool_handlers" not in captured["constructor"]
    assert "tools" not in captured["run"]
    assert "opening_route" not in captured["run"]
    assert captured["run"]["input"] == [
        {"role": "system", "content": execution._DIRECT_SYSTEM_PROMPT},
        {"role": "user", "content": "你好"},
    ]
    sequences = [event.sequence for event in context.emitter.events]
    assert sequences == list(range(7, 7 + len(sequences)))


@pytest.mark.asyncio
async def test_reporting_currency_dependency_is_conditional_and_injected() -> None:
    from vestry.runtime.loop import execution

    calls: list[tuple[str | None, str | None]] = []

    async def _reporting_context(
        ledger_id: str | None,
        owner_user_id: str | None,
    ) -> LedgerReportingContext:
        calls.append((ledger_id, owner_user_id))
        return LedgerReportingContext(
            ledger_id="ledger-1",
            reporting_currency="HKD",
        )

    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
        reporting_currency_provider=_reporting_context,
    )
    money_context = _execution_context(query="我预估这个月预算16000")
    count_context = _execution_context(query="本月支出有10笔")

    money_dependencies = await executor._prepare_dependencies(
        context=money_context,
        turn_context=TurnContextSnapshot.from_turn_request(money_context.request),
    )
    count_dependencies = await executor._prepare_dependencies(
        context=count_context,
        turn_context=TurnContextSnapshot.from_turn_request(count_context.request),
    )

    assert money_dependencies.reporting_context == LedgerReportingContext(
        ledger_id="ledger-1",
        reporting_currency="HKD",
    )
    assert count_dependencies.reporting_context is None
    assert calls == [(None, "user-1")]


@pytest.mark.asyncio
async def test_deepseek_thinking_uses_resolved_provider_output_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    captured: dict[str, Any] = {}

    class _FakeLoop(ModelToolLoop):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)

        async def run(self, **kwargs: Any):
            captured["run"] = kwargs
            yield RuntimeTextDelta(text="完成")
            yield RuntimeCompleted(
                response_id="response-1",
                usage={},
                final_response_identity=_final_identity(),
            )

    monkeypatch.setattr(execution, "ModelToolLoop", _FakeLoop)
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )

    await executor(
        _execution_context(
            provider=ProviderName.DEEPSEEK,
            provider_model="deepseek-v4-pro",
            provider_options={"thinking": True, "reasoning_effort": "high"},
            generation_policy=ProviderGenerationPolicy(
                thinking_output_token_floor=32_768
            ),
        )
    )

    assert captured["run"]["max_output_tokens"] == 32_768


def test_fresh_chain_fallback_comes_from_resolved_provider_policy() -> None:
    from vestry.runtime.loop import execution

    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )
    context = _execution_context(
        provider=ProviderName.GLM,
        provider_model="glm-5.2",
        provider_options={"allow_model_fallback": True},
        generation_policy=ProviderGenerationPolicy(
            fresh_chain_fallback_models=("glm-5.1",)
        ),
    )

    assert executor._fresh_chain_fallback_models(
        context,
        TurnContextSnapshot.from_turn_request(context.request),
    ) == ("glm-5.1",)




@pytest.mark.asyncio
async def test_agentic_chat_query_tool_names_do_not_mutate_request_capabilities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    captured: dict[str, Any] = {}

    async def _handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return arguments

    def _tool(name: str) -> ToolDef:
        return ToolDef(
            name=name,
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=_handler,
            description_builder=f"Execute {name}.",
            display=ToolDisplaySpec(capability_kind="read"),
        )

    class _FakeLoop(ModelToolLoop):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            captured["constructor"] = kwargs

        async def run(self, **kwargs: Any):
            captured["run"] = kwargs
            yield RuntimeTextDelta(text="HKD 7,500")
            yield RuntimeCompleted(
                response_id="response-1",
                usage={},
                final_response_identity=_final_identity(),
            )

    async def _system_prompt(*_: Any, **kwargs: Any) -> str:
        captured["prompt_tool_names"] = {
            tool["name"] for tool in kwargs["tool_registry"].provider_tools()
        }
        return "system"

    tool_names = (
        "Skill",
        "quant_get_balance",
        "quant_get_expenses",
        "ledger_transactions_query",
        "tool_result_fetch",
        "tool_search",
    )
    tool_defs = tuple(_tool(name) for name in tool_names)
    registry = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=tool_defs),
    )
    monkeypatch.setattr(execution, "ModelToolLoop", _FakeLoop)
    executor = execution.AgentTurnExecutor(
        tool_registry=registry,
        system_prompt_builder=lambda **_: "unused",
    )
    monkeypatch.setattr(executor, "_build_system_prompt", _system_prompt)

    await executor(
        _execution_context(
            query=(
                "我最近3个月花了哪些不该花的钱, 我要怎么控制, 加载必要的skill。"
                "只调用 quant_get_balance(include_breakdown=false)。"
            )
        )
    )

    expected = set(tool_names)
    assert {
        tool["name"]
        for tool in captured["constructor"]["tool_registry"].provider_tools()
    } == expected
    assert captured["prompt_tool_names"] == expected
    assert "admitted_tool_names" not in captured["run"]["runtime_metadata"]


@pytest.mark.asyncio
async def test_transcript_replay_reads_the_thread_owned_canonical_sequence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.loop import execution

    captured: dict[str, Any] = {}

    class _TurnControl:
        pass

    class _Transcript:
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)

        @classmethod
        async def from_turn_control(cls, *args: Any, **kwargs: Any) -> _Transcript:
            captured["transcript_args"] = args
            captured["transcript"] = kwargs
            return cls()

    monkeypatch.setattr(execution, "CanonicalChatTranscriptStore", _Transcript)
    turn_control = _TurnControl()

    await execution._build_transcript_store(
        turn_control=turn_control,  # type: ignore[arg-type]
        session_id="session-1",
        user_id="user-1",
        exclude_run_id="run-current",
    )

    assert captured["transcript_args"] == (
        turn_control,
        "session-1",
    )
    assert captured["transcript"]["user_id"] == "user-1"
    assert captured["transcript"]["exclude_run_id"] == "run-current"


@pytest.mark.asyncio
async def test_answer_verifier_returns_outcome_without_emitting_events() -> None:
    from vestry.runtime.loop.execution import AnswerVerifier

    context = _execution_context()
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-loop-execution",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="你好!",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )
    guardian = SimpleNamespace(
        validate=lambda _answer: SimpleNamespace(
            is_valid=True,
            issues=(),
            checked_claim_count=0,
            checked_mention_count=0,
            checked_formula_count=0,
            checked_citation_group_count=0,
        )
    )

    result = await AnswerVerifier(guardian_agent=guardian)(context, agent)

    assert result.record.status == "passed"
    assert result.answer.document.blocks
    assert context.emitter.events == ()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("draft", "expected_text", "expected_issue"),
    (
        (
            "Observed count: [3](value:v999).",
            "Observed count: 3.",
            "UNKNOWN_EVIDENCE_ALIAS",
        ),
        (
            "Observed count: [3](value:v999",
            "Observed count: 3",
            "MALFORMED_ATTRIBUTION_MARKER",
        ),
    ),
)
async def test_answer_verifier_preserves_invalid_annotation_labels_claim_locally(
    draft: str,
    expected_text: str,
    expected_issue: str,
) -> None:
    from vestry.agents.guardian import GuardianAgent
    from vestry.runtime.loop.execution import AnswerVerifier

    context = _execution_context()
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-loop-execution",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown=draft,
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == expected_text
    assert {issue.code for issue in result.answer.attribution.issues} == {
        expected_issue,
        "BARE_QUANTITY",
        "UNCITED_VERIFIABLE_CLAIM",
    }
    assert result.answer.attribution.assessments[0].status == "unsupported"
    assert context.emitter.events == ()


@pytest.mark.asyncio
async def test_answer_verifier_preserves_explicit_number_when_value_marker_fails() -> (
    None
):
    from vestry.agents.guardian import GuardianAgent
    from vestry.runtime.loop.execution import AnswerVerifier

    context = _execution_context()
    snapshot = AttributionRun.open(
        run_id=context.request.run_id,
        session_id=context.request.session_id or "session-loop-execution",
    ).freeze()
    agent = AgentOutcome(
        draft_markdown=("Observed count: 3 [value:e_00000000000000000000]."),
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )

    result = await AnswerVerifier(guardian_agent=GuardianAgent())(context, agent)

    assert result.record.status == "flagged"
    assert result.answer.document.plain_text == "Observed count: 3 ."
    assert "…" not in result.answer.document.plain_text
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "LEGACY_VALUE_MARKER",
        "UNCITED_VERIFIABLE_CLAIM",
    }
    claim_id = result.answer.attribution.claims[0].claim_id
    assert all(issue.claim_id == claim_id for issue in result.answer.attribution.issues)
    assert result.answer.attribution.assessments[0].status in {
        "unsupported",
        "unverifiable",
    }
    assert context.emitter.events == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", [TurnRoute.DIRECT, TurnRoute.AGENTIC])
async def test_executor_runs_real_model_loop_with_provider_stream(route):
    from dataclasses import replace
    from tests.support.responses import assistant_message_events
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.runtime.loop.execution import AgentTurnExecutor

    class Client(_Client):
        def __init__(self):
            self.calls = []

        async def create(self, **kwargs):
            self.calls.append(kwargs)

            async def stream():
                for event in assistant_message_events("已完成", phase="final_answer"):
                    yield event
                yield ResponseCompleted(response_id="response-integrated", usage={})

            return stream()

    client = Client()
    context = _execution_context(route=route)
    context = replace(context, provider=replace(context.provider, client=client))
    executor = AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )
    outcome = await executor(context)
    assert outcome.draft_markdown == "已完成"
    assert len(client.calls) == 1
    assert outcome.final_response_identity is not None
