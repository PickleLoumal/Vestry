"""Contract tests for the run-owned combined admission/skill prefetch."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from vestry.runtime.loop.models import TurnExecutionKind, TurnRequest, TurnRoute
from vestry.runtime.loop.prefetch import TurnPrefetch
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.skills.models import SkillManifest


class _FakeClassifierClient:
    def __init__(
        self,
        payload: object,
        *,
        enabled: bool = True,
        error: BaseException | None = None,
    ) -> None:
        self.enabled = enabled
        self._payload = payload
        self._error = error
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> dict[str, object]:
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        text = (
            self._payload
            if isinstance(self._payload, str)
            else json.dumps(self._payload)
        )
        return {"output_text": text}


class _BlockingClassifierClient:
    enabled = True

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> dict[str, object]:
        self.calls.append(kwargs)
        self.started.set()
        try:
            await asyncio.Future()
        finally:
            self.cancelled.set()
        raise AssertionError("unreachable")


class _FakeSkillRegistry:
    def __init__(self, manifests: list[SkillManifest]) -> None:
        self._manifests = tuple(manifests)

    def manifests_in_listing_order(self) -> tuple[SkillManifest, ...]:
        return self._manifests


def _manifest(
    skill_id: str,
    *,
    when_to_use: str | None = None,
) -> SkillManifest:
    return SkillManifest(
        id=skill_id,
        display_name=skill_id,
        description=f"Description for {skill_id}.",
        when_to_use=when_to_use or f"Use for {skill_id} requests.",
    )


def _request(
    query: str,
    *,
    run_id: str = "run-prefetch",
    metadata: dict[str, object] | None = None,
) -> TurnRequest:
    return TurnRequest(
        run_id=run_id,
        query=query,
        provider=ProviderName.XAI,
        metadata=metadata or {},  # type: ignore[arg-type]
    )


def _wire_classifier(
    monkeypatch: pytest.MonkeyPatch,
    client: object,
    *,
    manifests: list[SkillManifest] | None = None,
    discovery_enabled: bool = True,
    missions_enabled: bool = False,
) -> list[object]:
    from vestry.runtime import model_routing
    from vestry.runtime.loop import prefetch as prefetch_module
    from vestry.runtime.skills import registry as skill_registry_module

    resolved_slots: list[object] = []
    binding = SimpleNamespace(model="classifier-model", source="catalog")

    def _resolve(slot: object, *, provider_registry: object):
        del provider_registry
        resolved_slots.append(slot)
        return client, binding

    monkeypatch.setattr(model_routing, "resolve_provider_client", _resolve)
    monkeypatch.setattr(
        skill_registry_module,
        "get_skill_registry",
        lambda: _FakeSkillRegistry(manifests or []),
    )
    monkeypatch.setattr(
        prefetch_module,
        "get_settings",
        lambda: SimpleNamespace(
            skill_discovery_enabled=discovery_enabled,
            financial_missions_enabled=missions_enabled,
        ),
    )
    return resolved_slots


@pytest.mark.asyncio
async def test_combined_prefetch_returns_route_and_skills_from_one_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.model_routing import ModelSlot

    manifests = [
        _manifest("inv-stock-eval"),
        _manifest("fs-dcf-model"),
        _manifest("budget-reallocation"),
    ]
    client = _FakeClassifierClient(
        {
            "route": "agentic",
            "skills": ["inv-stock-eval", "fs-dcf-model"],
        }
    )
    slots = _wire_classifier(monkeypatch, client, manifests=manifests)

    prefetch = TurnPrefetch.start(
        request=_request("评估苹果, 并建立一个 DCF 模型"),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is TurnExecutionKind.CHAT
    assert plan.recommended_skill_ids == ("inv-stock-eval", "fs-dcf-model")
    assert plan.classifier_used is True
    assert plan.classifier_error is None
    assert plan.classifier_latency_ms is not None
    assert slots == [ModelSlot.SKILL_DISCOVERY]
    assert len(client.calls) == 1
    request = client.calls[0]
    assert request["stream"] is False
    assert request["temperature"] == 0.0
    assert "max_output_tokens" not in request
    assert request["text"]["format"]["type"] == "json_schema"
    assert request["text"]["format"]["schema"]["required"] == ["route", "skills"]
    system_prompt = request["input"][0]["content"]
    assert '"skills":["skill-id"],"route":"agentic"' in system_prompt
    user_prompt = request["input"][1]["content"]
    assert "评估苹果, 并建立一个 DCF 模型" in user_prompt
    assert "inv-stock-eval" in user_prompt
    assert "fs-dcf-model" in user_prompt


@pytest.mark.asyncio
async def test_prefetch_filters_unknown_duplicates_and_caps_at_five(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifests = [_manifest(f"skill-{index}") for index in range(7)]
    client = _FakeClassifierClient(
        {
            "route": "agentic",
            "skills": [
                "unknown",
                "skill-0",
                "skill-0",
                "skill-1",
                "skill-2",
                "skill-3",
                "skill-4",
                "skill-5",
            ],
        }
    )
    _wire_classifier(monkeypatch, client, manifests=manifests)

    prefetch = TurnPrefetch.start(
        request=_request("Plan several parts of my finances"),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.recommended_skill_ids == (
        "skill-0",
        "skill-1",
        "skill-2",
        "skill-3",
        "skill-4",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ("not-json", None),
        (None, RuntimeError("provider unavailable")),
    ],
)
async def test_invalid_or_failed_classifier_fails_closed_to_agentic(
    monkeypatch: pytest.MonkeyPatch,
    payload: object,
    error: BaseException | None,
) -> None:
    client = _FakeClassifierClient(payload, error=error)
    _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
    )

    prefetch = TurnPrefetch.start(
        request=_request("Help me think about something ambiguous"),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is TurnExecutionKind.CHAT
    assert plan.recommended_skill_ids == ()
    assert plan.classifier_used is True
    assert len(client.calls) == 1
    assert plan.classifier_error == (
        type(error).__name__ if error is not None else "JSONDecodeError"
    )


@pytest.mark.asyncio
async def test_disabled_classifier_fails_closed_without_provider_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeClassifierClient(
        {"route": "direct", "skills": []},
        enabled=False,
    )
    _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
    )

    prefetch = TurnPrefetch.start(
        request=_request("Could you help with an ambiguous request?"),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is TurnExecutionKind.CHAT
    assert plan.recommended_skill_ids == ()
    assert client.calls == []
    assert plan.classifier_error == "ProviderUnavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["好了", "done", "okay", "Just checking in with you"])
async def test_context_dependent_small_talk_retains_agentic_history(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
) -> None:
    client = _FakeClassifierClient(
        {"route": "direct", "skills": ["budget-reallocation"]}
    )
    _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
    )

    prefetch = TurnPrefetch.start(
        request=_request(query),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.recommended_skill_ids == ()
    assert len(client.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    ("你好!", "你好，谢谢。", "Hello, thank you!"),  # noqa: RUF001
)
async def test_narrow_greeting_is_direct_without_model_request(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
) -> None:
    client = _FakeClassifierClient({"route": "agentic", "skills": []})
    slots = _wire_classifier(
        monkeypatch, client, manifests=[_manifest("budget-reallocation")]
    )

    prefetch = TurnPrefetch.start(
        request=_request(query),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.DIRECT
    assert plan.recommended_skill_ids == ()
    assert plan.classifier_used is False
    assert plan.classifier_latency_ms == 0
    assert slots == []
    assert client.calls == []


@pytest.mark.asyncio
async def test_retired_conversational_onboarding_flag_does_not_override_chat_admission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeClassifierClient({"route": "direct", "skills": []})
    slots = _wire_classifier(
        monkeypatch, client, manifests=[_manifest("budget-reallocation")]
    )

    prefetch = TurnPrefetch.start(
        request=_request("hello", metadata={"onboarding_active": True}),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.DIRECT
    assert plan.recommended_skill_ids == ()
    assert slots == []
    assert client.calls == []


@pytest.mark.asyncio
async def test_discovery_disabled_still_uses_one_opening_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.model_routing import ModelSlot

    client = _FakeClassifierClient({"route": "agentic", "skills": []})
    slots = _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
        discovery_enabled=False,
    )

    prefetch = TurnPrefetch.start(
        request=_request("Please explain how this works"),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.recommended_skill_ids == ()
    assert slots == [ModelSlot.TURN_OPENING]
    assert len(client.calls) == 1
    assert "Skill catalog:\n" in client.calls[0]["input"][1]["content"]


@pytest.mark.asyncio
async def test_prefetch_filters_hidden_and_always_loaded_catalog_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifests = [
        _manifest("always-visible"),
        _manifest("budget-only"),
        _manifest("fact-citation"),
    ]
    client = _FakeClassifierClient(
        {
            "route": "agentic",
            "skills": ["fact-citation", "budget-only", "always-visible"],
        }
    )
    _wire_classifier(monkeypatch, client, manifests=manifests)

    prefetch = TurnPrefetch.start(
        request=_request("Review my finances"),
        provider_registry=object(),
        allowed_skill_ids=("always-visible", "fact-citation"),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.recommended_skill_ids == ("always-visible",)
    prompt = client.calls[0]["input"][1]["content"]
    assert "always-visible" in prompt
    assert "budget-only" not in prompt
    assert "fact-citation" not in prompt


@pytest.mark.asyncio
async def test_collect_timeout_cancels_owned_classifier_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _BlockingClassifierClient()
    _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
    )

    prefetch = TurnPrefetch.start(
        request=_request("Build a detailed budget reallocation plan"),
        provider_registry=object(),
    )
    plan = await prefetch.collect(timeout=0.01)

    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is TurnExecutionKind.CHAT
    assert plan.recommended_skill_ids == ()
    assert plan.classifier_used is True
    assert client.started.is_set()
    assert client.cancelled.is_set()
    assert plan.classifier_error == "TimeoutError"
    await prefetch.close()


@pytest.mark.asyncio
async def test_explicit_financial_mission_mode_bypasses_classifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeClassifierClient(
        {"route": "agentic", "skills": [], "execution_kind": "chat"}
    )
    slots = _wire_classifier(monkeypatch, client, missions_enabled=True)

    prefetch = TurnPrefetch.start(
        request=_request(
            "Assess my cash safety for the next 45 days.",
            metadata={"financial_mission_mode": "required"},
        ),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()

    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is TurnExecutionKind.FINANCIAL_MISSION
    assert plan.classifier_used is False
    assert slots == []
    assert client.calls == []


@pytest.mark.asyncio
async def test_close_cancels_owned_task_and_rejects_future_collect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _BlockingClassifierClient()
    _wire_classifier(
        monkeypatch,
        client,
        manifests=[_manifest("budget-reallocation")],
    )

    prefetch = TurnPrefetch.start(
        request=_request("Build a detailed investment plan"),
        provider_registry=object(),
    )
    await client.started.wait()
    await prefetch.close()

    assert client.cancelled.is_set()
    with pytest.raises(RuntimeError, match="closed"):
        await prefetch.collect()


@pytest.mark.asyncio
async def test_disabled_mission_preserves_skill_preparation(monkeypatch):
    client = _FakeClassifierClient({"route": "agentic", "skills": ["cashflow"]})
    _wire_classifier(monkeypatch, client, manifests=[_manifest("cashflow")])
    prefetch = TurnPrefetch.start(
        request=_request(
            "Analyse the ledger", metadata={"financial_mission_mode": "required"}
        ),
        provider_registry=object(),
    )
    plan = await prefetch.collect()
    await prefetch.close()
    assert plan.execution_kind is TurnExecutionKind.CHAT
    assert plan.recommended_skill_ids == ("cashflow",)
    assert plan.classifier_used


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["全面分析我的财物状况", "帮我还信用卡", "好了"])
async def test_unlimited_enters_agent_without_unused_classifier(monkeypatch, query):
    client = _FakeClassifierClient({"route": "agentic", "skills": ["budget"]})
    _wire_classifier(monkeypatch, client, manifests=[_manifest("budget")])
    prefetch = TurnPrefetch.start(
        request=_request(query), provider_registry=object(), unlimited=True
    )
    plan = await prefetch.collect()
    await prefetch.close()
    assert plan.route is TurnRoute.AGENTIC
    assert plan.recommended_skill_ids == ()
    assert plan.classifier_used is False
    assert plan.classifier_latency_ms == 0
    assert client.calls == []
