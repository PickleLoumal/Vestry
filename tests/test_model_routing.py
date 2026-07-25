"""Unified model routing: catalog defaults, prefs overrides, resolve()."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from vestry.runtime.model_routing import (
    MODEL_OPTIONS,
    SLOT_DEFINITIONS,
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    preferences_scope,
    resolve,
    resolve_all,
)


def test_catalog_covers_every_product_slot() -> None:
    slots = {definition.slot for definition in SLOT_DEFINITIONS}
    assert ModelSlot.TURN_OPENING in slots
    assert ModelSlot.SKILL_DISCOVERY in slots
    assert ModelSlot.TRANSACTION_PARSE in slots
    assert ModelSlot.TRANSACTION_DEFAULTS in slots
    assert ModelSlot.ATTRIBUTION_EVALUATOR in slots
    assert ModelSlot.CSV_IMPORT in slots
    # Chat turn model is owned by ChatInput, not settings.
    assert ModelSlot.CHAT_DEFAULT not in slots
    assert len(MODEL_OPTIONS) >= 5


def test_attribution_evaluator_is_internal_and_not_user_configurable() -> None:
    definition = next(
        item
        for item in SLOT_DEFINITIONS
        if item.slot is ModelSlot.ATTRIBUTION_EVALUATOR
    )
    assert definition.default_enabled is False
    assert definition.user_configurable is False


def test_model_preferences_response_omits_attribution_evaluator() -> None:
    from vestry.presentation.routers.agents import _model_preferences_response

    response = _model_preferences_response(UserModelPreferences())
    assert ModelSlot.ATTRIBUTION_EVALUATOR.value not in {
        slot.slot for slot in response.slots
    }


def test_resolve_falls_back_to_settings_defaults() -> None:
    binding = resolve(ModelSlot.SKILL_DISCOVERY, prefs=UserModelPreferences())
    assert binding.provider == "glm"
    assert binding.model == "glm-4.7-flash"
    assert binding.source in {"settings", "catalog"}
    assert isinstance(binding.enabled, bool)


def test_resolve_honors_actor_override() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SKILL_DISCOVERY: SlotOverride(
                provider="glm",
                model="glm-5.1",
                enabled=True,
            )
        }
    )
    binding = resolve(ModelSlot.SKILL_DISCOVERY, prefs=prefs)
    assert binding.provider == "glm"
    assert binding.model == "glm-5.1"
    assert binding.enabled is True
    assert binding.source == "override"


def test_resolve_accepts_deepseek_v4_actor_override() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SKILL_DISCOVERY: SlotOverride(
                provider="deepseek",
                model="deepseek-v4-flash",
                enabled=True,
                mode="deepseek-v4-flash-effort-high",
            )
        }
    )

    binding = resolve(ModelSlot.SKILL_DISCOVERY, prefs=prefs)
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-v4-flash"
    assert binding.mode == "deepseek-v4-flash-effort-high"


def test_open_llm_carries_deepseek_effort_into_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.runtime.model_routing import clients as clients_module

    observed: dict[str, Any] = {}

    class RecordingClient:
        def __init__(self, **kwargs: Any) -> None:
            observed.update(kwargs)

    monkeypatch.setattr(clients_module, "AsyncLLMClient", RecordingClient)
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SKILL_DISCOVERY: SlotOverride(
                provider="deepseek",
                model="deepseek-v4-pro",
                enabled=True,
                mode="deepseek-v4-pro-effort-max",
            )
        }
    )

    _client, binding = clients_module.open_llm(
        ModelSlot.SKILL_DISCOVERY,
        prefs=prefs,
    )

    assert binding.mode == "deepseek-v4-pro-effort-max"
    assert observed["provider_options"] == {
        "thinking": True,
        "reasoning_effort": "max",
    }


def test_preferences_scope_binds_contextvar() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_DEFAULTS: SlotOverride(
                provider="glm",
                model="glm-5.1",
            )
        }
    )
    with preferences_scope(prefs):
        binding = resolve(ModelSlot.TRANSACTION_DEFAULTS)
    assert binding.model == "glm-5.1"
    assert binding.source == "override"


@pytest.mark.asyncio
async def test_preferences_scope_isolated_between_concurrent_tasks() -> None:
    release = asyncio.Event()

    async def resolve_in_scope(model: str) -> str:
        prefs = UserModelPreferences(
            overrides={
                ModelSlot.TRANSACTION_DEFAULTS: SlotOverride(
                    provider="glm",
                    model=model,
                )
            }
        )
        with preferences_scope(prefs):
            await release.wait()
            await asyncio.sleep(0)
            return resolve(ModelSlot.TRANSACTION_DEFAULTS).model

    first = asyncio.create_task(resolve_in_scope("glm-5.1"))
    second = asyncio.create_task(resolve_in_scope("glm-4.7-flash"))
    await asyncio.sleep(0)
    release.set()

    assert await asyncio.gather(first, second) == ["glm-5.1", "glm-4.7-flash"]


def test_resolve_all_returns_every_slot() -> None:
    bindings = resolve_all(prefs=UserModelPreferences())
    assert {binding.slot for binding in bindings} == {
        definition.slot for definition in SLOT_DEFINITIONS
    }


def test_user_preferences_round_trip_payload() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SESSION_TITLE: SlotOverride(
                provider="glm",
                model="glm-5.1",
            )
        }
    )
    restored = UserModelPreferences.from_payload(prefs.to_payload())
    override = restored.override_for(ModelSlot.SESSION_TITLE)
    assert override is not None
    assert override.provider == "glm"
    assert override.model == "glm-5.1"


def test_legacy_chat_default_prefs_are_ignored() -> None:
    restored = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_default": {
                    "provider": "xai",
                    "model": "grok-4.3-latest",
                },
                "session_title": {
                    "provider": "glm",
                    "model": "glm-5.2",
                },
            }
        }
    )
    assert restored.override_for(ModelSlot.CHAT_DEFAULT) is None
    assert restored.override_for(ModelSlot.SESSION_TITLE) is not None


def test_persisted_attribution_evaluator_override_is_ignored() -> None:
    restored = UserModelPreferences.from_payload(
        {
            "slots": {
                "attribution_evaluator": {
                    "provider": "glm",
                    "model": "glm-5.2",
                    "enabled": True,
                },
                "session_title": {
                    "provider": "glm",
                    "model": "glm-5.2",
                },
            }
        }
    )
    assert restored.override_for(ModelSlot.ATTRIBUTION_EVALUATOR) is None
    assert restored.override_for(ModelSlot.SESSION_TITLE) is not None


def test_rejects_disallowed_option_in_payload() -> None:
    restored = UserModelPreferences.from_payload(
        {
            "slots": {
                "skill_discovery": {
                    "provider": "xai",
                    "model": "not-a-real-model",
                    "enabled": True,
                }
            }
        }
    )
    assert restored.override_for(ModelSlot.SKILL_DISCOVERY) is None
