from __future__ import annotations

from dataclasses import dataclass

import pytest

from vestry.onboarding.service import build_onboarding_service
from vestry.orchestrator.langgraph.types import (
    GraphRunResult,
    GraphRunStatus,
    thaw_json_object,
)
from vestry.presentation.dependencies import providers
from vestry.runtime.graph_service import GraphStreamUpdate


@dataclass(frozen=True)
class _OnboardingState:
    def to_dict(self) -> dict[str, object]:
        return {
            "status": "in_progress",
            "current_step": "baseline",
            "session_id": "onboarding-session-1",
            "steps": [],
        }


class _OnboardingFacade:
    async def get_state(self, owner_user_id: str) -> _OnboardingState:
        assert owner_user_id == "user-1"
        return _OnboardingState()


class _RecordingRuntime:
    request = None

    async def stream(self, request):
        self.request = request
        yield GraphStreamUpdate(
            result=GraphRunResult(
                request=request,
                provider=None,
                status=GraphRunStatus.COMPLETED,
                phase_history=(),
                events=(),
                context={},
                output=None,
                error=None,
            )
        )


def test_default_service_injects_the_curated_memory_provider(monkeypatch) -> None:
    curated = object()
    monkeypatch.setattr(providers, "get_curated_memory_service", lambda: curated)

    service = build_onboarding_service()

    assert service._stage_applier._curated_memory is curated
    assert service._completion_applier._curated_memory is curated


@pytest.mark.asyncio
async def test_production_chat_provider_prepares_an_active_onboarding_turn(
    monkeypatch,
) -> None:
    import vestry.orchestrator.onboarding_runtime as onboarding_runtime

    runtime = _RecordingRuntime()
    facade = _OnboardingFacade()
    providers.get_langgraph_chat_service.cache_clear()
    monkeypatch.setattr(providers, "get_graph_runtime_service", lambda: runtime)
    monkeypatch.setattr(providers, "get_memory_service", lambda: None)
    monkeypatch.setattr(providers, "get_memory_extractor", lambda: None)
    monkeypatch.setattr(providers, "get_tool_permission_store", object)
    monkeypatch.setattr(providers, "get_tool_result_store", object)
    monkeypatch.setattr(
        onboarding_runtime,
        "build_onboarding_runtime_facade",
        lambda: facade,
    )

    try:
        service = providers.get_langgraph_chat_service()
        events = [
            event
            async for event in service.stream(
                query="开始设置",
                session_id="onboarding-session-1",
                provider="xai",
                provider_model=None,
                actor="auth-user-1",
                user_id="user-1",
                current_route="/onboarding",
            )
        ]
    finally:
        providers.get_langgraph_chat_service.cache_clear()

    assert events == []
    assert runtime.request is not None
    assert runtime.request.provider.value == "xai"
    assert runtime.request.provider_model == "grok-4.5"
    metadata = thaw_json_object(runtime.request.metadata)
    assert metadata["provider_options"] == {
        "thinking": False,
        "reasoning_effort": "low",
    }
    assert metadata["current_route"] == "/onboarding"
    assert metadata["onboarding_active"] is True
    assert metadata["onboarding_state"]["current_step"] == "baseline"
    assert "onboarding_context_error" not in metadata
