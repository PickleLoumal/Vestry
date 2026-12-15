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
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeCompleted,
    RuntimeTextDelta,
)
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
        tool_pool_request=TurnContextSnapshot.from_turn_request(
            request
        ).tool_pool_request(),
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
        lambda: SimpleNamespace(
            automation_root=tmp_path, financial_missions_enabled=False
        ),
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
        lambda: SimpleNamespace(
            automation_root=tmp_path, financial_missions_enabled=False
        ),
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
        lambda: SimpleNamespace(
            automation_root=tmp_path, financial_missions_enabled=False
        ),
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
    assert query not in prompt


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
    assert section == ""
    assert "Available skills (discovery only)" not in section
    assert "### Blocking rules" not in section


@pytest.mark.asyncio
@pytest.mark.parametrize("unlimited", [False, True])
async def test_available_skill_catalog_reaches_the_executor_in_each_approval_mode(
    unlimited,
) -> None:
    from vestry.runtime.loop import execution

    async def load(_arguments):
        return {}

    snapshot = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="Skill",
                    handler=load,
                    input_schema={
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                    description_builder="Load a runtime skill.",
                    display=ToolDisplaySpec(capability_kind="query"),
                ),
            )
        ),
        request=ToolPoolRequest(unlimited=unlimited),
    )
    captured = {}

    def build(**kwargs):
        captured.update(kwargs)
        return "system"

    executor = execution.AgentTurnExecutor(
        tool_registry=snapshot, system_prompt_builder=build
    )
    await executor._build_system_prompt(
        _execution_context(query="全面分析我的财务状况")
    )
    assert "`fs-financial-plan`" in captured["skill_runtime_section"]
    assert 'action="search"' in captured["skill_runtime_section"]
    assert "- `citation`:" in captured["skill_runtime_section"]
    assert "- `bookkeeping`:" in captured["skill_runtime_section"]

    assigned = _execution_context(
        extra_metadata={
            "automation_id": "budget-review",
            "automation_skill_ids": ["budget-reallocation"],
        }
    )
    section = execution._skill_prompt_section(
        turn_context=TurnContextSnapshot.from_turn_request(assigned.request),
        execution_snapshot=snapshot,
        recommended_skill_ids=(),
    )
    assert "`budget-reallocation`" in section
    assert "citation" not in section


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "surface",
    [None, "agents.ws.turn_start", "agents.ws.tool_permission", "chat_suggestions"],
)
async def test_direct_route_skips_dynamic_context_and_full_tool_schema(
    monkeypatch: pytest.MonkeyPatch,
    surface: str | None,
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
                        name="goal_portfolio_read",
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
        memory_service=object(),  # type: ignore[arg-type]
    )
    context = _execution_context(
        route=TurnRoute.DIRECT,
        provider=ProviderName.DEEPSEEK,
        provider_model="deepseek-test",
        extra_metadata={"surface": surface} if surface else None,
    )

    outcome = await executor(context)

    assert outcome.draft_markdown == "你好!"
    assert captured["constructor"]["tool_registry"].provider_tools() == []
    assert "custom_tool_handlers" not in captured["constructor"]
    assert "tools" not in captured["run"]
    assert "opening_route" not in captured["run"]
    assert "enable_verified_publication" not in captured["run"]
    assert captured["run"]["input"] == [
        {"role": "system", "content": execution._DIRECT_SYSTEM_PROMPT},
        {"role": "user", "content": "你好"},
    ]
    sequences = [event.sequence for event in context.emitter.events]
    assert sequences == list(range(7, 7 + len(sequences)))


@pytest.mark.asyncio
async def test_restored_skill_revision_is_active_before_first_tool_call(monkeypatch):
    from vestry.orchestrator.tool_runtime_context import (
        reset_active_tool_runtime_state,
        set_active_tool_runtime_state,
    )
    from vestry.runtime.loop import execution
    from vestry.runtime.skills.context import skill_invocation_scope
    from vestry.runtime.skills.registry import get_skill_registry
    from vestry.runtime.skills.skill_tool import skill_tool_handler

    manifest = get_skill_registry(builtin_only=True).get("pf-savings-goals")
    assert manifest is not None
    results = []

    class Loop(ModelToolLoop):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.state = kwargs["tool_runtime_state"]

        async def run(self, **_kwargs):
            token = set_active_tool_runtime_state(self.state)
            try:
                with skill_invocation_scope(actor="test-actor"):
                    results.append(await skill_tool_handler({"skill": manifest.id}))
                    results.append(
                        await skill_tool_handler(
                            {"skill": manifest.id, "args": "reload"}
                        )
                    )
            finally:
                reset_active_tool_runtime_state(token)
            yield RuntimeTextDelta(text="完成")
            yield RuntimeCompleted(
                response_id="response-1",
                usage={},
                final_response_identity=_final_identity(),
            )

    monkeypatch.setattr(execution, "ModelToolLoop", Loop)
    executor = execution.AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
    )
    from dataclasses import replace

    await executor(
        replace(
            _execution_context(),
            tool_runtime_state={
                "active_skills": [manifest.id],
                "invoked_skills": [
                    {"skill_id": manifest.id, "version": manifest.version}
                ],
            },
        )
    )
    assert results[0]["already_active"] is True
    assert "protocol_markdown" not in results[0]
    assert results[1]["protocol_markdown"]


@pytest.mark.asyncio
async def test_reporting_currency_is_not_inferred_from_user_text() -> None:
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

    assert money_dependencies.reporting_context is None
    assert count_dependencies.reporting_context is None
    assert calls == []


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

    assert captured["run"]["max_output_tokens"] is None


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
        validate=lambda _answer, **_kwargs: SimpleNamespace(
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
            "Observed count: [3](value:v999",
            None,
        ),
    ),
)
async def test_answer_verifier_preserves_invalid_annotation_labels_claim_locally(
    draft: str,
    expected_text: str,
    expected_issue: str | None,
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
        *([expected_issue] if expected_issue else []),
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
    assert result.answer.document.plain_text == "Observed count: 3 value unavailable."
    assert "…" not in result.answer.document.plain_text
    assert {issue.code for issue in result.answer.attribution.issues} == {
        "BARE_QUANTITY",
        "UNKNOWN_EVIDENCE_ALIAS",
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
                answer = "已完成"
                for event in assistant_message_events(answer, phase="final_answer"):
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


@pytest.mark.asyncio
async def test_internal_context_survives_admission_without_user_quantity_provenance():
    from vestry.runtime.loop.execution import (
        AgentTurnExecutor,
        _frontier_canonical_initial_context,
    )
    from vestry.runtime.loop.source_evidence import current_turn_evidence_sources

    internal = (
        '{"memory":"rollout_summaries/AHH7.md","historical_amount":"47,330.06 HKD"}'
    )
    context = _execution_context(
        route=TurnRoute.DIRECT,
        query="My budget is 800 HKD.",
        extra_metadata={"context_data": internal},
    )
    snapshot = TurnContextSnapshot.from_turn_request(context.request)
    restored = TurnContextSnapshot.from_turn_request(snapshot.to_turn_request())
    assert restored.extra_metadata["context_data"] == internal
    executor = AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(), system_prompt_builder=lambda **_: "system"
    )
    admitted = await executor._prepare_admitted_turn(
        context=context, turn_context=restored
    )
    assert len(admitted.developer_context) == 1
    assert admitted.developer_context[0]["role"] == "developer"
    assert internal in admitted.developer_context[0]["content"]
    initial = _frontier_canonical_initial_context(
        system_prompt=admitted.system_prompt,
        evidence_catalog="",
        developer_context=admitted.developer_context,
    )
    assert admitted.developer_context[0] in initial
    sources = current_turn_evidence_sources(
        query=context.request.query,
        reporting_currency="HKD",
        ledger_id="ledger-1",
        automation_trigger_evidence=(),
    )
    drafts = [draft for source in sources for draft in source.drafts]
    assert len(drafts) == 1
    assert str(drafts[0].quantity.decimal_value) == "800"
    assert drafts[0].metadata["input_kind"] == "user_query"
    assert drafts[0].metadata["source_quote"] == "800 HKD"


@pytest.mark.asyncio
@pytest.mark.parametrize("route", [TurnRoute.DIRECT, TurnRoute.AGENTIC])
@pytest.mark.parametrize("ephemeral", [True, False])
async def test_personal_wiki_admission_respects_temporary_conversations(
    route, ephemeral
):
    from vestry.runtime.loop.execution import AgentTurnExecutor

    async def handler(_arguments):
        return {}

    tool = ToolDef(
        name="memories_search",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=handler,
        description_builder="Search personal wiki",
        display=ToolDisplaySpec(capability_kind="read"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.READ),
        catalog=ToolCatalogSpec(namespace="memories", permission_class="read"),
    )
    snapshot = compile_tool_execution_snapshot(ToolRegistry(tool_defs=(tool,)))
    reads = []

    def context_for(user_id):
        reads.append(user_id)
        return [{"role": "developer", "content": "Knowledge index"}]

    executor = AgentTurnExecutor(
        tool_registry=snapshot,
        system_prompt_builder=lambda **_: "system",
        memories=SimpleNamespace(context=context_for),
    )
    context = _execution_context(route=route, extra_metadata={"ephemeral": ephemeral})
    admitted = await executor._prepare_admitted_turn(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    assert bool(reads) is not ephemeral
    assert bool(admitted.developer_context) is not ephemeral
    names = {tool.get("name") for tool in admitted.tool_registry.provider_tools()}
    assert ("memories_search" in names) is not ephemeral


@pytest.mark.asyncio
async def test_followup_receives_current_approval_summary():
    from unittest.mock import AsyncMock

    from vestry.runtime.loop.execution import AgentTurnExecutor

    service = SimpleNamespace(
        get_session_summary=AsyncMock(
            return_value=[
                {
                    "group_id": "approved-group",
                    "kind": "account_change",
                    "status": "approved",
                    "items": 1,
                    "approved": 1,
                }
            ]
        )
    )
    from vestry.application.services.proposal_models import ProposalApprovalPreferences

    service.get_approval_preferences = AsyncMock(
        return_value=ProposalApprovalPreferences()
    )
    executor = AgentTurnExecutor(
        tool_registry=_empty_tool_snapshot(),
        system_prompt_builder=lambda **_: "system",
        proposal_service=service,
    )
    context = _execution_context(query="好了", route=TurnRoute.AGENTIC)
    admitted = await executor._prepare_admitted_turn(
        context=context,
        turn_context=TurnContextSnapshot.from_turn_request(context.request),
    )
    service.get_session_summary.assert_awaited_once_with(
        "session-loop-execution", actor="user-1"
    )
    assert admitted.is_direct is False
    assert admitted.transcript_store is not None
    assert '"status": "approved"' in admitted.developer_context[-1]["content"]
    assert (
        "after account setup, ask continue/later"
        in admitted.developer_context[-1]["content"]
    )


@pytest.mark.asyncio
async def test_answer_verifier_publishes_worker_progress_on_run_emitter() -> None:
    import asyncio
    import threading

    from vestry.runtime.loop.execution import AnswerVerifier

    context = _execution_context()
    snapshot = AttributionRun.open(
        run_id=context.request.run_id, session_id=context.request.session_id
    ).freeze()
    agent = AgentOutcome(
        draft_markdown="Hello",
        draft_visibility="user",
        final_response_identity=_final_identity(),
        attribution_snapshot=snapshot,
    )
    event_loop_thread = threading.get_ident()
    worker_threads = []

    def validate(_answer, *, on_progress):
        worker_threads.append(threading.get_ident())
        on_progress(0, 2)
        on_progress(1, 2)
        on_progress(2, 2)
        return SimpleNamespace(
            is_valid=True,
            issues=(),
            checked_claim_count=1,
            checked_mention_count=2,
            checked_formula_count=0,
            checked_citation_group_count=0,
        )

    result = await AnswerVerifier(guardian_agent=SimpleNamespace(validate=validate))(
        context, agent
    )
    await asyncio.sleep(0)
    events = context.emitter.events
    assert worker_threads[0] != event_loop_thread
    assert result.record.checked_mention_count == 2
    assert events[0].metadata["checked_mention_count"] == 0
    assert events[-1].metadata["checked_mention_count"] == 2
    assert all(event.metadata["total_mention_count"] == 2 for event in events)
    assert len({event.item_id for event in events}) == 1
    assert all(event.activity_key == "checking_evidence" for event in events)


@pytest.mark.asyncio
@pytest.mark.parametrize("reject_second", [False, True])
async def test_history_import_is_one_atomic_batch(monkeypatch, reject_second):
    from unittest.mock import AsyncMock

    from tests.vql.test_domain_protocol import engine, materialize
    from vestry.runtime.loop.execution import AgentTurnExecutor

    service, _ = engine(n=2)
    payload = await service.execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    original = materialize(payload)[0]
    second = (
        original.model_copy(update={"session_id": "other-session"})
        if reject_second
        else original
    )
    target = AttributionRun.open(run_id="next", session_id=original.session_id)
    monkeypatch.setattr(
        AttributionRun, "open", classmethod(lambda _cls, **_kwargs: target)
    )
    executor = SimpleNamespace(_ingest_current_turn_evidence=AsyncMock())
    admitted = SimpleNamespace(
        resume=SimpleNamespace(is_resume=False),
        is_direct=False,
        transcript_store=SimpleNamespace(
            attribution_snapshots_for_replay=lambda: (original, second)
        ),
    )
    request = SimpleNamespace(run_id="next", query="Continue")

    async def prepare():
        return await AgentTurnExecutor._prepare_attribution_run(
            executor,
            context=SimpleNamespace(request=request),
            admitted=admitted,
            session_id=original.session_id,
            proof_owner_id="owner",
            source_snapshots=None,
        )

    if reject_second:
        with pytest.raises(ValueError, match="Cross-session"):
            await prepare()
        # A later failed import must not leave any earlier run partially applied.
        assert (
            target.freeze()
            == AttributionRun(run_id="next", session_id=original.session_id).freeze()
        )
        executor._ingest_current_turn_evidence.assert_not_awaited()
    else:
        result = await prepare()
        assert result.freeze().evidence == original.evidence
        assert result.freeze().sources == original.sources
        executor._ingest_current_turn_evidence.assert_awaited_once()


@pytest.mark.asyncio
async def test_tool_protocol_belongs_to_the_exposed_snapshot():
    from vestry.application.services.vql import build_domain_engine
    from vestry.orchestrator.tools.vql import make_vql_read_tools
    from vestry.runtime.loop.execution import AgentTurnExecutor

    query, _ = make_vql_read_tools(build_domain_engine(None), None)
    snapshot = compile_tool_execution_snapshot(ToolRegistry(tool_defs=(query,)))
    executor = AgentTurnExecutor(
        tool_registry=snapshot, system_prompt_builder=lambda **_: "system"
    )
    context = _execution_context(query="Compare two scenarios.")
    section = query.render_prompt()
    assert section
    assert (await executor._build_system_prompt(context)).count(section) == 1
    hidden = await executor._build_system_prompt(
        context, tool_registry=_empty_tool_snapshot()
    )
    assert section not in hidden
