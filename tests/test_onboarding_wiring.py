from __future__ import annotations

from dataclasses import dataclass

import pytest

from vestry.onboarding.service import build_onboarding_service
from vestry.presentation.dependencies import providers
from vestry.runtime import RunError, RunFailedEvent
from vestry.runtime.json_types import thaw_json_object
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.model_routing import ModelSlot, resolve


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


class _RecordingLoop(VestryLoop):
    request: TurnRequest | None = None

    def __init__(self) -> None:
        self.request = None

    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
    ) -> TurnOutcome:
        assert emit_started is False
        self.request = request
        error = RunError(
            code="TEST_LOOP_STOP",
            message="Onboarding wiring captured the canonical request.",
            retryable=False,
        )
        emitter.emit(RunFailedEvent, node="test_loop", error=error)
        return TurnOutcome(
            request=request,
            provider=None,
            status=TurnStatus.FAILED,
            events=emitter.events,
            error=error,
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

    async def _provider_credentials(_actor: str) -> dict[str, str]:
        return {}

    async def _timezone(_self: object, _user_id: str) -> str:
        return "UTC"

    loop = _RecordingLoop()
    facade = _OnboardingFacade()
    providers.get_turn_coordinator.cache_clear()
    monkeypatch.setattr(providers, "get_vestry_loop", lambda: loop)
    monkeypatch.setattr(providers, "get_memory_service", lambda: None)
    monkeypatch.setattr(providers, "get_memory_extractor", lambda: None)
    monkeypatch.setattr(providers, "get_tool_permission_store", object)
    monkeypatch.setattr(providers, "get_tool_result_store", object)
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        _provider_credentials,
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        _timezone,
    )
    monkeypatch.setattr(
        onboarding_runtime,
        "build_onboarding_runtime_facade",
        lambda: facade,
    )

    try:
        coordinator = providers.get_turn_coordinator()
        events = [
            event
            async for event in coordinator.stream(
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
        providers.get_turn_coordinator.cache_clear()

    assert events[-1].event == "run_failed"
    assert loop.request is not None
    onboarding_binding = resolve(ModelSlot.ONBOARDING)
    assert loop.request.provider.value == onboarding_binding.provider
    assert loop.request.provider_model == onboarding_binding.model
    metadata = thaw_json_object(loop.request.metadata)
    expected_options = {"thinking": False}
    if (
        onboarding_binding.provider == "xai"
        and onboarding_binding.model == "grok-4.5"
    ):
        expected_options["reasoning_effort"] = "low"
    assert metadata["provider_options"] == expected_options
    assert metadata["current_route"] == "/onboarding"
    assert metadata["onboarding_active"] is True
    assert metadata["onboarding_state"]["current_step"] == "baseline"
    assert "onboarding_context_error" not in metadata
