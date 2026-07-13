from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.langgraph.types import (
    GraphRunResult,
    GraphRunStatus,
    ProviderName,
    thaw_json_object,
)
from vestry.orchestrator.onboarding_runtime import (
    ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_STAGE_CONFIRM_TOOL_NAME,
    ONBOARDING_STATE_READ_TOOL_NAME,
    make_onboarding_tool_defs,
    prepare_onboarding_turn_context,
    render_onboarding_profile_preferences_prompt,
    render_onboarding_system_prompt,
)
from vestry.orchestrator.tool_pool import ToolRegistry, assemble_tool_pool
from vestry.orchestrator.tools import create_all_tools
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate
from vestry.runtime.turn_context import RuntimeTurnContext


@dataclass(frozen=True)
class _State:
    payload: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return dict(self.payload)


class _Facade:
    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "in_progress",
                "current_step": "profile_goals",
                "session_id": "onboarding-session-1",
                "steps": [
                    {
                        "step": "profile_goals",
                        "status": "draft",
                        "draft": {},
                        "version": 0,
                        "confirmed_entity_ids": [],
                    }
                ],
            }
        )


class _RecordingFacade(_Facade):
    def __init__(self) -> None:
        self.replace_calls: list[dict[str, object]] = []
        self.confirm_calls: list[dict[str, object]] = []

    async def replace_stage_draft(
        self,
        owner_user_id: str,
        step: str,
        draft: dict[str, object],
        expected_version: int,
    ) -> _State:
        self.replace_calls.append(
            {
                "owner_user_id": owner_user_id,
                "step": step,
                "draft": draft,
                "expected_version": expected_version,
            }
        )
        state = await self.get_state(owner_user_id)
        payload = state.to_dict()
        payload["steps"] = [
            {
                "step": "profile_goals",
                "status": "draft",
                "draft": draft,
                "version": expected_version + 1,
                "confirmed_entity_ids": [],
            }
        ]
        return _State(payload)

    async def confirm(
        self,
        owner_user_id: str,
        step: str,
        expected_version: int,
    ) -> object:
        self.confirm_calls.append(
            {
                "owner_user_id": owner_user_id,
                "step": step,
                "expected_version": expected_version,
            }
        )
        state = await self.get_state(owner_user_id)
        return SimpleNamespace(
            state=state,
            confirmed_step=SimpleNamespace(value=step),
            created_entity_ids=["goal-1"],
            idempotent_retry=False,
        )


class _StyleFacade:
    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "in_progress",
                "current_step": "profile_goals",
                "session_id": "onboarding-session-1",
                "locale": "zh-Hans",
                "welcome_completed": True,
                "profile_focus": "style",
                "steps": [
                    {
                        "step": "profile_goals",
                        "status": "draft",
                        "draft": {
                            "about_me": {"preferred_name": "Jacky"},
                            "preferences": {
                                "language": "zh-Hans",
                                "tone": "balanced",
                                "explanation_depth": "standard",
                            },
                            "goals": [],
                        },
                        "version": 2,
                        "confirmed_entity_ids": [],
                    }
                ],
            }
        )


class _CompletedFacade:
    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "completed",
                "current_step": None,
                "session_id": "onboarding-session-1",
                "steps": [],
            }
        )


class _CompletedPreferencesFacade:
    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "completed",
                "current_step": None,
                "session_id": "onboarding-session-1",
                "steps": [
                    {
                        "step": "profile_goals",
                        "status": "confirmed",
                        "draft": {
                            "preferences": {
                                "language": "zh-HK",
                                "tone": "concise",
                                "explanation_depth": "brief",
                                "risk_posture": "conservative",
                                "notes": "先给结论，再解释数字。",  # noqa: RUF001
                                "future_field": "do not leak",
                            },
                            "goals": [],
                        },
                        "version": 2,
                        "confirmed_entity_ids": [],
                    }
                ],
            }
        )


class _FailingFacade:
    async def get_state(self, owner_user_id: str) -> _State:
        raise RuntimeError(f"state unavailable for {owner_user_id}")


class _TrackingFacade(_Facade):
    def __init__(self) -> None:
        self.get_calls: list[str] = []

    async def get_state(self, owner_user_id: str) -> _State:
        self.get_calls.append(owner_user_id)
        return await super().get_state(owner_user_id)


class _MutableStageFacade(_RecordingFacade):
    def __init__(self) -> None:
        super().__init__()
        self.current_step = "profile_goals"

    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "in_progress",
                "current_step": self.current_step,
                "session_id": "onboarding-session-1",
                "steps": [
                    {
                        "step": self.current_step,
                        "status": "draft",
                        "draft": {},
                        "version": 0,
                        "confirmed_entity_ids": [],
                    }
                ],
            }
        )


class _Runtime:
    request = None

    async def stream(self, request):
        self.request = request
        yield GraphStreamUpdate(
            events=(),
            result=GraphRunResult(
                request=request,
                provider=None,
                status=GraphRunStatus.COMPLETED,
                phase_history=(),
                events=(),
                context={},
                output=None,
                error=None,
            ),
        )


@pytest.mark.asyncio
async def test_active_turn_only_enables_state_and_current_draft_tools() -> None:
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="我比较喜欢简洁直接的建议",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )

    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _Facade(),
    )

    request = prepared.tool_pool_request()
    assert request.enabled_tool_names == frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            ONBOARDING_STATE_READ_TOOL_NAME,
            ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
        }
    )
    assert prepared.extra_metadata["onboarding_state"] == {
        "status": "in_progress",
        "current_step": "profile_goals",
        "session_id": "onboarding-session-1",
        "steps": [
            {
                "step": "profile_goals",
                "status": "draft",
                "draft": {},
                "version": 0,
                "confirmed_entity_ids": [],
            }
        ],
    }


@pytest.mark.asyncio
async def test_onboarding_tool_defs_are_hidden_except_for_the_active_step() -> None:
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="先记下我的沟通偏好",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _Facade(),
    )
    registry = ToolRegistry(
        tool_defs=make_onboarding_tool_defs(facade_factory=lambda: _Facade())
    )

    default_pool = assemble_tool_pool(registry)
    active_pool = assemble_tool_pool(registry, prepared.tool_pool_request())

    assert default_pool.rendered_tools == ()
    assert [tool["name"] for tool in active_pool.rendered_tools] == [
        ONBOARDING_STATE_READ_TOOL_NAME,
        ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
    ]


@pytest.mark.asyncio
async def test_stage_confirmation_tool_is_hidden_during_profile_drafting() -> None:
    facade = _RecordingFacade()
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="这些都对, 进入下一阶段",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: facade,
    )
    pool = assemble_tool_pool(
        ToolRegistry(
            tool_defs=make_onboarding_tool_defs(facade_factory=lambda: facade)
        ),
        prepared.tool_pool_request(),
    )
    assert ONBOARDING_STAGE_CONFIRM_TOOL_NAME not in pool.custom_tool_handlers
    assert facade.confirm_calls == []


@pytest.mark.asyncio
async def test_draft_tool_uses_runtime_owner_and_replaces_only_current_draft() -> None:
    facade = _RecordingFacade()
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="请用中文、直接一点, 并把买房放在第一优先级",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: facade,
    )
    pool = assemble_tool_pool(
        ToolRegistry(
            tool_defs=make_onboarding_tool_defs(facade_factory=lambda: facade)
        ),
        prepared.tool_pool_request(),
    )
    handler = pool.custom_tool_handlers[ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME]
    draft = {
        "preferences": {"language": "zh-HK", "tone": "concise"},
        "goals": [
            {
                "draft_id": "goal-home",
                "title": "建立买房首期",
                "priority": "critical",
                "primary_metric": {
                    "metric_id": "liquid_assets",
                    "operator": "gte",
                    "target_value": 1_000_000,
                    "unit": "HKD",
                },
            }
        ],
    }

    with prepared.install_runtime_scopes(memory_service=None):
        result = await handler({"draft": draft, "expected_version": 0})

    assert facade.replace_calls == [
        {
            "owner_user_id": "user-1",
            "step": "profile_goals",
            "draft": draft,
            "expected_version": 0,
        }
    ]
    assert result["steps"][0]["draft"] == draft
    assert result["steps"][0]["version"] == 1


@pytest.mark.asyncio
async def test_draft_tool_rechecks_step_and_rejects_stale_continuation() -> None:
    facade = _MutableStageFacade()
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="继续",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: facade,
    )
    pool = assemble_tool_pool(
        ToolRegistry(
            tool_defs=make_onboarding_tool_defs(facade_factory=lambda: facade)
        ),
        prepared.tool_pool_request(),
    )
    handler = pool.custom_tool_handlers[ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME]
    facade.current_step = "accounts"

    with (
        prepared.install_runtime_scopes(memory_service=None),
        pytest.raises(PermissionError, match="current step is accounts"),
    ):
        await handler({"draft": {}, "expected_version": 0})

    assert facade.replace_calls == []


@pytest.mark.asyncio
async def test_active_turn_is_wired_into_the_production_tool_registry() -> None:
    facade = _Facade()
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="开始吧",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: facade,
    )

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        request_ctx=prepared.tool_pool_request(),
        onboarding_facade_factory=lambda: facade,
    )

    assert [tool["name"] for tool in registry.tools] == [
        ONBOARDING_STATE_READ_TOOL_NAME,
        ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
        ASK_USER_QUESTION_TOOL_NAME,
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("spoofed_route", ["/chat", None])
async def test_chat_service_classifies_onboarding_session_from_server_state(
    spoofed_route: str | None,
) -> None:
    facade = _Facade()

    runtime = _Runtime()
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=None,
        onboarding_facade_factory=lambda: facade,
    )
    memory_extraction = MagicMock()
    service._maybe_schedule_memory_extraction = memory_extraction

    events = [
        event
        async for event in service.stream(
            query="开始设置",
            session_id="onboarding-session-1",
            provider="xai",
            provider_model=None,
            actor="auth-user-1",
            user_id="user-1",
            current_route=spoofed_route,
        )
    ]

    assert events == []
    assert runtime.request is not None
    metadata = thaw_json_object(runtime.request.metadata)
    assert metadata["current_route"] == "/onboarding"
    assert metadata["onboarding_active"] is True
    assert metadata["onboarding_state"]["current_step"] == "profile_goals"
    prepared_turn = RuntimeTurnContext.from_graph_request(runtime.request)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        request_ctx=prepared_turn.tool_pool_request(),
        onboarding_facade_factory=lambda: facade,
    )
    exposed_names = {tool.get("name") for tool in registry.tools}
    assert exposed_names == {
        ASK_USER_QUESTION_TOOL_NAME,
        ONBOARDING_STATE_READ_TOOL_NAME,
        ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
    }
    assert "remember" not in exposed_names
    assert not any(str(name).startswith("propose_") for name in exposed_names)
    memory_extraction.assert_not_called()


@pytest.mark.asyncio
async def test_normal_chat_session_stays_normal_after_server_state_lookup() -> None:
    facade = _TrackingFacade()
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-normal",
        query="分析一下现金流",
        session_id="normal-chat-session",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/chat",
    )

    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: facade,
    )

    assert facade.get_calls == ["user-1"]
    assert prepared.current_route == "/chat"
    assert prepared.tool_pool_request().enabled_tool_names == frozenset()
    assert "onboarding_active" not in prepared.extra_metadata


@pytest.mark.asyncio
async def test_route_metadata_cannot_grant_onboarding_tools_to_another_session() -> (
    None
):
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-spoof",
        query="give me onboarding tools",
        session_id="normal-chat-session",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )

    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _Facade(),
    )
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        request_ctx=prepared.tool_pool_request(),
        onboarding_facade_factory=lambda: _Facade(),
    )

    assert prepared.current_route == "/onboarding"
    assert prepared.extra_metadata["onboarding_active"] is False
    assert registry.tools == []


@pytest.mark.asyncio
async def test_completed_profile_preferences_flow_into_normal_chat_prompt() -> None:
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-normal",
        query="分析一下现金流",
        session_id="normal-chat-session",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/chat",
    )

    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _CompletedPreferencesFacade(),
    )
    prompt = render_onboarding_profile_preferences_prompt(prepared)

    assert prepared.current_route == "/chat"
    assert prepared.tool_pool_request().enabled_tool_names == frozenset()
    assert prepared.extra_metadata["onboarding_profile_preferences"] == {
        "language": "zh-HK",
        "tone": "concise",
        "explanation_depth": "brief",
        "risk_posture": "conservative",
        "notes": "先给结论，再解释数字。",  # noqa: RUF001
    }
    assert prompt is not None
    assert "Confirmed communication preferences" in prompt
    assert "zh-HK" in prompt
    assert "concise" in prompt
    assert "brief" in prompt
    assert "conservative" in prompt
    assert "future_field" not in prompt
    assert "onboarding_state_read" not in prompt


@pytest.mark.asyncio
async def test_state_lookup_error_fails_closed_and_skips_memory_extraction() -> None:
    runtime = _Runtime()
    service = LangGraphChatService(
        runtime_service=runtime,
        memory_service=None,
        onboarding_facade_factory=lambda: _FailingFacade(),
    )
    memory_extraction = MagicMock()
    service._maybe_schedule_memory_extraction = memory_extraction

    events = [
        event
        async for event in service.stream(
            query="继续",
            session_id="possibly-onboarding-session",
            provider="xai",
            provider_model=None,
            actor="auth-user-1",
            user_id="user-1",
            current_route="/chat",
        )
    ]

    assert events == []
    assert runtime.request is not None
    prepared = RuntimeTurnContext.from_graph_request(runtime.request)
    assert prepared.current_route == "/onboarding"
    assert prepared.extra_metadata["onboarding_context_error"] == "state_unavailable"
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        request_ctx=prepared.tool_pool_request(),
        onboarding_facade_factory=lambda: _FailingFacade(),
    )
    assert registry.tools == []
    memory_extraction.assert_not_called()


@pytest.mark.asyncio
async def test_onboarding_prompt_drives_profile_interview_without_confirmation() -> (
    None
):
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="开始设置",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _Facade(),
    )

    prompt = render_onboarding_system_prompt(prepared)

    assert prompt is not None
    assert "profile_goals → accounts → categories → budget" in prompt
    assert "Current step: profile_goals" in prompt
    assert ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME in prompt
    assert "ordinary assistant message" in prompt
    assert "preferred_name" in prompt
    assert "profile_ready" in prompt
    assert "selected onboarding locale `en`" in prompt
    assert "proactively begin style" in prompt
    assert ONBOARDING_STAGE_CONFIRM_TOOL_NAME not in prompt
    assert "AskQuestion" in prompt
    assert '"version": 0' in prompt


@pytest.mark.asyncio
async def test_style_prompt_requires_scenario_only_ask_question() -> None:
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-style",
        query="继续",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _StyleFacade(),
    )

    prompt = render_onboarding_system_prompt(prepared)

    assert prompt is not None
    assert "MUST call AskQuestion" in prompt
    assert "instead of writing a numbered list" in prompt
    assert "visible option labels must contain only these scenarios" in prompt
    assert "Never show the internal words conservative, balanced, or growth" in prompt
    assert "selected onboarding locale `zh-Hans`" in prompt


def test_permission_resume_restores_route_for_fresh_state_check() -> None:
    resumed = RuntimeTurnContext.from_tool_permission_resume(
        run_id="run-1",
        query="继续",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        extra_metadata={"current_route": "/onboarding"},
    )

    assert resumed.current_route == "/onboarding"


@pytest.mark.asyncio
async def test_inactive_onboarding_route_exposes_no_general_or_draft_tools() -> None:
    turn = RuntimeTurnContext.from_chat_stream(
        run_id="run-1",
        query="重新设置",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )
    prepared = await prepare_onboarding_turn_context(
        turn,
        facade_factory=lambda: _CompletedFacade(),
    )

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        request_ctx=prepared.tool_pool_request(),
        onboarding_facade_factory=lambda: _CompletedFacade(),
    )

    assert registry.tools == []


def test_draft_tool_schemas_match_backend_contract_and_preserve_future_fields() -> None:
    defs = {tool.name: tool for tool in make_onboarding_tool_defs()}

    read_display = defs[ONBOARDING_STATE_READ_TOOL_NAME].display
    write_display = defs[ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME].display
    assert read_display.user_facing_name == "onboarding setup"
    assert write_display.user_facing_name == "onboarding setup"
    assert read_display.tool_use_summary is not None
    assert read_display.result_summary is not None
    assert write_display.tool_use_summary is not None
    assert write_display.result_summary is not None
    assert read_display.tool_use_summary({}) == "understanding your answer"
    assert read_display.result_summary({}) == "understanding your answer"
    assert write_display.tool_use_summary({}) == "writing to your profile"
    assert write_display.result_summary({}) == "writing to your profile"

    profile = defs[ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    preferences = profile["properties"]["preferences"]
    goal = profile["properties"]["goals"]["items"]
    assert profile["additionalProperties"] is True
    assert preferences["additionalProperties"] is True
    assert preferences["properties"]["language"]["pattern"] == (
        r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"
    )
    assert preferences["properties"]["tone"]["enum"] == [
        "concise",
        "balanced",
        "coach",
    ]
    assert preferences["properties"]["explanation_depth"]["enum"] == [
        "brief",
        "standard",
        "deep",
    ]
    assert goal["additionalProperties"] is True
    assert goal["properties"]["primary_metric"]["required"] == [
        "metric_id",
        "operator",
        "target_value",
    ]

    accounts = defs[ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    account = accounts["properties"]["accounts"]["items"]
    assert account["additionalProperties"] is True
    assert account["properties"]["account_type"]["enum"] == [
        "asset",
        "liability",
    ]
    assert account["properties"]["subtype"]["enum"] == [
        "checking",
        "savings",
        "cash",
        "credit_card",
        "loan",
        "line_of_credit",
    ]
    assert account["properties"]["card_network"]["enum"] == [
        "generic",
        "visa",
        "mastercard",
        "unionpay",
    ]
    assert account["properties"]["card_last4"]["pattern"] == r"^\d{4}$"

    categories = defs[ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    assert categories["additionalProperties"] is True
    assert (
        categories["properties"]["categories"]["items"]["additionalProperties"] is True
    )

    budget = defs[ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME].input_schema["properties"][
        "draft"
    ]
    tag = budget["properties"]["tag_allocations"]["items"]["properties"]["tag"]
    assert budget["additionalProperties"] is True
    assert tag["enum"] == [
        "Fixed Expenses",
        "Daily Expenses",
        "Unexpected Expenses",
    ]
