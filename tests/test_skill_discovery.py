"""Tests for the Layer 3 background skill-discovery classifier + registry."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from vestry.orchestrator.langgraph.skill_discovery import (
    build_skill_discovery_reminder,
    build_skill_retrieval_event,
    classify_skills,
    collect_recommendations,
    discard,
    pop_task,
    register_task,
    start_skill_discovery,
)
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    preferences_scope,
)
from vestry.runtime.skills.models import SkillManifest


def _discovery_prefs(*, enabled: bool, model: str = "glm-4.7-flash") -> UserModelPreferences:
    provider = "glm" if model.startswith("glm") else "xai"
    if model.startswith("gemini"):
        provider = "gemini"
    return UserModelPreferences(
        overrides={
            ModelSlot.SKILL_DISCOVERY: SlotOverride(
                provider=provider,  # type: ignore[arg-type]
                model=model,
                enabled=enabled,
            )
        }
    )


class _FakeProviderRegistry:
    def __init__(self, client: Any) -> None:
        self._client = client
        self.resolve_calls: list[Any] = []

    def resolve(self, *, provider: Any, provider_model: Any = None, **_kwargs: Any):
        self.resolve_calls.append(provider)
        return type(
            "_Resolved",
            (),
            {"client": self._client, "model": provider_model},
        )()


class _FakeXaiClient:
    """xAI-style client returning a pre-canned JSON-encoded payload."""

    def __init__(
        self,
        payload: Any,
        *,
        enabled: bool = True,
        raise_exc: BaseException | None = None,
    ) -> None:
        self.enabled = enabled
        self._payload = payload
        self._raise = raise_exc
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self._raise is not None:
            raise self._raise
        text = (
            self._payload
            if isinstance(self._payload, str)
            else json.dumps(self._payload)
        )
        return {
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": text}],
                }
            ]
        }


def _manifests() -> list[SkillManifest]:
    return [
        SkillManifest(
            id="inv-stock-eval",
            display_name="Stock Eval",
            description="Evaluate a single stock.",
            when_to_use="When the user asks to evaluate a stock.",
        ),
        SkillManifest(
            id="fs-dcf-model",
            display_name="DCF",
            description="Build a DCF model.",
            when_to_use="When the user asks for a discounted cash flow valuation.",
        ),
        SkillManifest(
            id="travel-budget",
            display_name="Travel Budget",
            description="Plan a trip budget.",
            when_to_use="When the user plans travel spending.",
        ),
    ]


class _FakeSkillRegistry:
    """Registry stub exposing only `.get(skill_id)` used by the reminder."""

    def __init__(self, manifests: list[SkillManifest]) -> None:
        self._manifests = tuple(manifests)
        self._by_id = {m.id: m for m in manifests}

    def get(self, skill_id: str) -> SkillManifest | None:
        return self._by_id.get(skill_id)

    def manifests_in_listing_order(self) -> tuple[SkillManifest, ...]:
        return self._manifests


@pytest.mark.asyncio
async def test_classify_skills_happy_path() -> None:
    client = _FakeXaiClient(["inv-stock-eval", "fs-dcf-model"])
    out = await classify_skills(
        "评估一下苹果这只股票",
        _manifests(),
        client=client,
        model="grok-test",
    )
    assert out == ["inv-stock-eval", "fs-dcf-model"]
    assert client.calls, "classifier must call the LLM client"


@pytest.mark.asyncio
async def test_classify_skills_filters_unknown_and_caps() -> None:
    client = _FakeXaiClient(
        [
            "bogus-id",
            "inv-stock-eval",
            "inv-stock-eval",
            "fs-dcf-model",
            "travel-budget",
        ]
    )
    out = await classify_skills(
        "q",
        _manifests(),
        client=client,
        model="m",
        max_recommendations=2,
    )
    # Unknown dropped, duplicates collapsed, capped at 2.
    assert out == ["inv-stock-eval", "fs-dcf-model"]


@pytest.mark.asyncio
async def test_classify_skills_accepts_object_payload() -> None:
    client = _FakeXaiClient({"skills": ["fs-dcf-model"]})
    out = await classify_skills("q", _manifests(), client=client, model="m")
    assert out == ["fs-dcf-model"]


@pytest.mark.asyncio
async def test_classify_skills_invalid_json_degrades_to_empty() -> None:
    client = _FakeXaiClient("this is not json")
    out = await classify_skills("q", _manifests(), client=client, model="m")
    assert out == []


@pytest.mark.asyncio
async def test_classify_skills_client_error_degrades_to_empty() -> None:
    client = _FakeXaiClient(None, raise_exc=RuntimeError("boom"))
    out = await classify_skills("q", _manifests(), client=client, model="m")
    assert out == []


@pytest.mark.asyncio
async def test_classify_skills_disabled_client_degrades_to_empty() -> None:
    client = _FakeXaiClient(["inv-stock-eval"], enabled=False)
    out = await classify_skills("q", _manifests(), client=client, model="m")
    assert out == []
    assert not client.calls


@pytest.mark.asyncio
async def test_classify_skills_empty_query_or_manifests() -> None:
    client = _FakeXaiClient(["inv-stock-eval"])
    assert await classify_skills("", _manifests(), client=client, model="m") == []
    assert await classify_skills("q", [], client=client, model="m") == []


@pytest.mark.asyncio
async def test_registry_set_pop_isolation() -> None:
    async def _result(value: list[str]) -> list[str]:
        return value

    t1 = asyncio.create_task(_result(["a"]))
    t2 = asyncio.create_task(_result(["b"]))
    register_task("run-1", t1)
    register_task("run-2", t2)

    # Popping one run does not affect the other.
    popped = pop_task("run-1")
    assert popped is t1
    assert pop_task("run-1") is None
    assert await popped == ["a"]

    other = pop_task("run-2")
    assert other is t2
    assert await other == ["b"]


@pytest.mark.asyncio
async def test_registry_discard_removes_task() -> None:
    async def _noop() -> list[str]:
        return []

    t = asyncio.create_task(_noop())
    register_task("run-x", t)
    discard("run-x")
    assert pop_task("run-x") is None
    await t  # avoid "never retrieved" warnings


@pytest.mark.asyncio
async def test_collect_recommendations_returns_task_result() -> None:
    async def _result() -> list[str]:
        return ["inv-stock-eval"]

    register_task("run-c", asyncio.create_task(_result()))
    out = await collect_recommendations("run-c", timeout=1.0)
    assert out == ["inv-stock-eval"]
    # Collecting consumes (cleans up) the task.
    assert pop_task("run-c") is None


@pytest.mark.asyncio
async def test_collect_recommendations_missing_run_returns_empty() -> None:
    assert await collect_recommendations("never-registered", timeout=1.0) == []


@pytest.mark.asyncio
async def test_collect_recommendations_timeout_retreats_to_empty() -> None:
    async def _slow() -> list[str]:
        await asyncio.sleep(5)
        return ["inv-stock-eval"]

    register_task("run-slow", asyncio.create_task(_slow()))
    out = await collect_recommendations("run-slow", timeout=0.05)
    assert out == []
    # Task was popped (consumed) so a later collect finds nothing.
    assert pop_task("run-slow") is None


@pytest.mark.asyncio
async def test_start_skill_discovery_disabled_returns_none() -> None:
    client = _FakeXaiClient(["inv-stock-eval"])
    with preferences_scope(_discovery_prefs(enabled=False)):
        task = start_skill_discovery(
            run_id="run-d",
            query="q",
            provider_registry=_FakeProviderRegistry(client),
        )
    assert task is None
    assert pop_task("run-d") is None
    assert not client.calls


@pytest.mark.asyncio
async def test_start_skill_discovery_registers_and_classifies() -> None:
    from vestry.orchestrator.langgraph.types import ProviderName

    client = _FakeXaiClient(["inv-stock-eval"])
    registry = _FakeProviderRegistry(client)
    with preferences_scope(_discovery_prefs(enabled=True, model="glm-4.7-flash")):
        task = start_skill_discovery(
            run_id="run-e",
            query="评估苹果这只股票",
            provider_registry=registry,
        )
    assert task is not None
    # Registered under run_id, collectable by the synthesis side.
    out = await collect_recommendations("run-e", timeout=2.0)
    assert out == ["inv-stock-eval"]
    # Used the GLM provider + configured discovery model.
    assert registry.resolve_calls == [ProviderName.GLM]
    assert client.calls and client.calls[0]["model"] == "glm-4.7-flash"


@pytest.mark.asyncio
async def test_start_skill_discovery_filters_path_hidden_manifests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.skills import registry as registry_mod

    always = SkillManifest(
        id="always-visible",
        display_name="Always",
        description="General skill.",
        when_to_use="General requests.",
    )
    budget_only = SkillManifest(
        id="budget-only",
        display_name="Budget only",
        description="Budget route skill.",
        when_to_use="Budget route requests.",
        paths=("/budgets/**",),
    )
    fact_citation = SkillManifest(
        id="fact-citation",
        display_name="Claim attribution",
        description="Internal always-loaded protocol.",
        when_to_use="Tool-backed claims.",
    )
    monkeypatch.setattr(
        registry_mod,
        "get_skill_registry",
        lambda: _FakeSkillRegistry([always, budget_only, fact_citation]),
    )
    client = _FakeXaiClient(["fact-citation", "budget-only", "always-visible"])
    with preferences_scope(_discovery_prefs(enabled=True)):
        task = start_skill_discovery(
            run_id="run-path",
            query="q",
            provider_registry=_FakeProviderRegistry(client),
            activation_ctx={"current_route": "/quant"},
        )
    assert task is not None

    out = await collect_recommendations("run-path", timeout=2.0)
    assert out == ["always-visible"]
    user_prompt = client.calls[0]["input"][1]["content"]
    assert "always-visible" in user_prompt
    assert "budget-only" not in user_prompt
    assert "fact-citation" not in user_prompt


@pytest.mark.asyncio
async def test_start_skill_discovery_empty_query_returns_none() -> None:
    client = _FakeXaiClient(["inv-stock-eval"])
    with preferences_scope(_discovery_prefs(enabled=True)):
        task = start_skill_discovery(
            run_id="run-f",
            query="",
            provider_registry=_FakeProviderRegistry(client),
        )
    assert task is None


@pytest.mark.asyncio
async def test_classify_skills_default_cap_keeps_signal_tight() -> None:
    # The default recommendation cap stays small (Claude Code-style top
    # matches); a long list dilutes the activation signal until the model
    # treats it as background noise.
    many = [
        SkillManifest(
            id=f"skill-{i}",
            display_name=f"Skill {i}",
            description="desc",
            when_to_use="wtu",
        )
        for i in range(8)
    ]
    client = _FakeXaiClient([m.id for m in many])
    out = await classify_skills("q", many, client=client, model="m")
    assert len(out) <= 5


def test_build_skill_discovery_reminder_renders_matched_skills() -> None:
    registry = _FakeSkillRegistry(_manifests())
    reminder = build_skill_discovery_reminder(
        ["inv-stock-eval", "bogus-id", "inv-stock-eval", "fs-dcf-model"],
        registry=registry,
    )
    assert reminder.startswith("<system-reminder>")
    assert reminder.rstrip().endswith("</system-reminder>")
    # Known ids render one listing line each (deduped); unknown ids drop out.
    assert reminder.count("- inv-stock-eval:") == 1
    assert "- fs-dcf-model:" in reminder
    assert "bogus-id" not in reminder
    # Activation mandate mirrors the SkillTool prompt's blocking language.
    assert "BLOCKING REQUIREMENT" in reminder
    assert "`Skill`" in reminder


def test_build_skill_discovery_reminder_empty_or_unknown_returns_blank() -> None:
    registry = _FakeSkillRegistry(_manifests())
    assert build_skill_discovery_reminder([], registry=registry) == ""
    assert build_skill_discovery_reminder(["unknown-id"], registry=registry) == ""


def test_build_skill_discovery_reminder_filters_hidden_context() -> None:
    from vestry.runtime.skills.models import UserSkillPreferences

    visible = SkillManifest(
        id="always-visible",
        display_name="Always",
        description="General skill.",
        when_to_use="General requests.",
    )
    hidden = SkillManifest(
        id="budget-only",
        display_name="Budget only",
        description="Budget route skill.",
        when_to_use="Budget route requests.",
        paths=("/budgets/**",),
    )
    reminder = build_skill_discovery_reminder(
        ["budget-only", "always-visible"],
        registry=_FakeSkillRegistry([visible, hidden]),
        activation_ctx={"current_route": "/quant"},
        prefs=UserSkillPreferences(),
    )
    assert "always-visible" in reminder
    assert "budget-only" not in reminder


def test_build_skill_retrieval_event_shape() -> None:
    event = build_skill_retrieval_event(
        run_id="run-1",
        sequence=7,
        query="评估苹果",
        skill_ids=["inv-stock-eval", "fs-dcf-model"],
        node="synthesis",
    )
    assert event.event == "retrieval"
    assert event.source == "skill"
    assert event.run_id == "run-1"
    assert event.sequence == 7
    assert event.node == "synthesis"
    assert len(event.items) == 2
    titles = [item.provenance.title for item in event.items]
    assert titles == ["inv-stock-eval", "fs-dcf-model"]


def test_build_skill_retrieval_event_blank_query_falls_back() -> None:
    # RetrievalEvent.query has min_length=1, so an empty query must not crash.
    event = build_skill_retrieval_event(
        run_id="run-2",
        sequence=0,
        query="   ",
        skill_ids=["inv-stock-eval"],
    )
    assert event.query.strip() != ""
    assert len(event.items) == 1


@pytest.mark.asyncio
async def test_bootstrap_node_launches_skill_discovery(monkeypatch) -> None:
    # Wiring check: the bootstrap node fires the (patched) discovery launcher
    # with the run's id + query, fire-and-forget.
    from vestry.orchestrator.langgraph import graph as graph_mod
    from vestry.orchestrator.langgraph.graph import GraphNodeServices, LangGraphApp
    from vestry.orchestrator.langgraph.types import GraphRunRequest, ProviderName

    calls: list[tuple[str, str]] = []

    def _fake_start(*, run_id: str, query: str, **_kwargs: Any):
        calls.append((run_id, query))
        return None

    monkeypatch.setattr(graph_mod, "start_skill_discovery", _fake_start)

    async def _noop(_ctx: Any) -> Any:  # pragma: no cover - never executed here
        return {}

    services = GraphNodeServices(
        planning=_noop,
        retrieval=_noop,
        tool_execution=_noop,
        synthesis=_noop,
        verification=_noop,
    )
    app = LangGraphApp(node_services=services)
    request = GraphRunRequest(
        run_id="run-boot",
        query="evaluate AAPL",
        provider=ProviderName.XAI,
    )
    result = await app._bootstrap_node({"request": request, "sequence": 0})

    assert calls == [("run-boot", "evaluate AAPL")]
    # Bootstrap still returns a healthy running state regardless of discovery.
    assert result["status"].value == "running"


@pytest.mark.asyncio
async def test_bootstrap_node_skips_skill_discovery_during_onboarding(
    monkeypatch,
) -> None:
    from vestry.orchestrator.langgraph import graph as graph_mod
    from vestry.orchestrator.langgraph.graph import GraphNodeServices, LangGraphApp
    from vestry.orchestrator.langgraph.types import GraphRunRequest, ProviderName

    calls: list[tuple[str, str]] = []

    def _fake_start(*, run_id: str, query: str, **_kwargs: Any):
        calls.append((run_id, query))
        return None

    monkeypatch.setattr(graph_mod, "start_skill_discovery", _fake_start)

    async def _noop(_ctx: Any) -> Any:  # pragma: no cover - never executed here
        return {}

    services = GraphNodeServices(
        planning=_noop,
        retrieval=_noop,
        tool_execution=_noop,
        synthesis=_noop,
        verification=_noop,
    )
    app = LangGraphApp(node_services=services)
    request = GraphRunRequest(
        run_id="run-onboarding",
        query="My name is Jacky",
        provider=ProviderName.XAI,
        metadata={"onboarding_active": True},
    )

    result = await app._bootstrap_node({"request": request, "sequence": 0})

    assert result["status"].value == "running"
    assert calls == []
