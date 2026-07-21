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
async def test_opening_policy_can_select_direct_route() -> None:
    from vestry.orchestrator.langgraph.turn_opening import classify_opening_route

    client = _FakeClassifierClient('{"opening_route":"direct"}')

    route = await classify_opening_route(
        "hi",
        client=client,
        model="glm-4.7-flash",
    )

    assert route == "direct"
    assert client.create_calls[0]["stream"] is False
    assert client.create_calls[0]["temperature"] == 0.0


@pytest.mark.asyncio
async def test_opening_policy_defaults_agentic_for_agentic_or_invalid_output() -> None:
    from vestry.orchestrator.langgraph.turn_opening import classify_opening_route

    agentic_client = _FakeClassifierClient('{"opening_route":"agentic"}')
    invalid_client = _FakeClassifierClient("not-json")

    assert await classify_opening_route(
        "记一笔晚餐 128",
        client=agentic_client,
        model="glm-4.7-flash",
    ) == "agentic"
    assert await classify_opening_route(
        "ambiguous",
        client=invalid_client,
        model="glm-4.7-flash",
    ) == "agentic"


@pytest.mark.asyncio
async def test_opening_policy_prefetch_uses_unified_model_slot(monkeypatch) -> None:
    from types import SimpleNamespace

    from vestry.orchestrator.langgraph.turn_opening import (
        collect_turn_opening_route,
        start_turn_opening_policy,
    )
    from vestry.runtime import model_routing

    client = _FakeClassifierClient('{"opening_route":"direct"}')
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
    assert await collect_turn_opening_route("run-opening-prefetch") == "direct"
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
        collect_turn_opening_route,
    )
    from vestry.runtime import model_routing

    client = _FakeClassifierClient(
        '{"skills":[],"opening_route":"direct"}'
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
    assert await collect_turn_opening_route("run-combined-prefetch") == "direct"
    assert len(client.create_calls) == 1
