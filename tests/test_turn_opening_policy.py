from __future__ import annotations

import pytest


class _FakeClassifierClient:
    enabled = True

    def __init__(self, output_text: str) -> None:
        self.output_text = output_text
        self.create_calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> dict[str, object]:
        self.create_calls.append(kwargs)
        return {"output_text": self.output_text}


@pytest.mark.asyncio
async def test_opening_policy_can_select_direct_high_without_removing_tools() -> None:
    from vestry.orchestrator.langgraph.turn_opening import classify_opening_effort

    client = _FakeClassifierClient('{"initial_turn_effort":"high"}')

    effort = await classify_opening_effort(
        "hi",
        client=client,
        model="glm-4.7-flash",
    )

    assert effort == "high"
    assert client.create_calls[0]["stream"] is False
    assert client.create_calls[0]["temperature"] == 0.0


@pytest.mark.asyncio
async def test_opening_policy_defaults_medium_for_agentic_or_invalid_output() -> None:
    from vestry.orchestrator.langgraph.turn_opening import classify_opening_effort

    agentic_client = _FakeClassifierClient('{"initial_turn_effort":"medium"}')
    invalid_client = _FakeClassifierClient("not-json")

    assert await classify_opening_effort(
        "记一笔晚餐 128",
        client=agentic_client,
        model="glm-4.7-flash",
    ) == "medium"
    assert await classify_opening_effort(
        "ambiguous",
        client=invalid_client,
        model="glm-4.7-flash",
    ) == "medium"


@pytest.mark.asyncio
async def test_opening_policy_prefetch_uses_unified_model_slot(monkeypatch) -> None:
    from types import SimpleNamespace

    from vestry.orchestrator.langgraph.turn_opening import (
        collect_turn_opening_effort,
        start_turn_opening_policy,
    )
    from vestry.runtime import model_routing

    client = _FakeClassifierClient('{"initial_turn_effort":"high"}')
    resolved_slots: list[object] = []

    def _resolve(slot: object, *, provider_registry: object):
        del provider_registry
        resolved_slots.append(slot)
        return client, SimpleNamespace(model="glm-4.7-flash")

    monkeypatch.setattr(model_routing, "resolve_provider_client", _resolve)

    task = start_turn_opening_policy(
        run_id="run-opening-prefetch",
        query="hi",
        provider_registry=object(),
    )

    assert task is not None
    assert await collect_turn_opening_effort("run-opening-prefetch") == "high"
    assert resolved_slots == [model_routing.ModelSlot.TURN_OPENING]


@pytest.mark.asyncio
async def test_skill_discovery_and_opening_policy_share_one_provider_request(
    monkeypatch,
) -> None:
    from types import SimpleNamespace

    from vestry.orchestrator.langgraph.skill_discovery import (
        collect_recommendations,
        start_skill_discovery,
    )
    from vestry.orchestrator.langgraph.turn_opening import (
        collect_turn_opening_effort,
    )
    from vestry.runtime import model_routing

    client = _FakeClassifierClient(
        '{"skills":[],"initial_turn_effort":"high"}'
    )
    binding = SimpleNamespace(
        enabled=True,
        model="glm-4.7-flash",
        provider="glm",
    )
    monkeypatch.setattr(model_routing, "resolve", lambda _slot: binding)
    monkeypatch.setattr(
        model_routing,
        "resolve_provider_client",
        lambda _slot, *, provider_registry: (client, binding),  # noqa: ARG005
    )

    task = start_skill_discovery(
        run_id="run-combined-prefetch",
        query="hi",
        provider_registry=object(),
    )

    assert task is not None
    assert await collect_recommendations("run-combined-prefetch") == []
    assert await collect_turn_opening_effort("run-combined-prefetch") == "high"
    assert len(client.create_calls) == 1
