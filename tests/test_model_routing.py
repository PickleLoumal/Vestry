"""Unified model routing: catalog defaults, prefs overrides, resolve()."""

from __future__ import annotations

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
    assert ModelSlot.SKILL_DISCOVERY in slots
    assert ModelSlot.TRANSACTION_PARSE in slots
    assert ModelSlot.TRANSACTION_DEFAULTS in slots
    assert ModelSlot.AI_CRITIC in slots
    assert ModelSlot.CSV_IMPORT in slots
    assert len(MODEL_OPTIONS) >= 5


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
                provider="xai",
                model="grok-4-1-fast-reasoning",
                enabled=True,
            )
        }
    )
    binding = resolve(ModelSlot.SKILL_DISCOVERY, prefs=prefs)
    assert binding.provider == "xai"
    assert binding.model == "grok-4-1-fast-reasoning"
    assert binding.enabled is True
    assert binding.source == "override"


def test_preferences_scope_binds_contextvar() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_DEFAULTS: SlotOverride(
                provider="glm",
                model="glm-4.7-flash",
            )
        }
    )
    with preferences_scope(prefs):
        binding = resolve(ModelSlot.TRANSACTION_DEFAULTS)
    assert binding.model == "glm-4.7-flash"
    assert binding.source == "override"


def test_resolve_all_returns_every_slot() -> None:
    bindings = resolve_all(prefs=UserModelPreferences())
    assert {binding.slot for binding in bindings} == {
        definition.slot for definition in SLOT_DEFINITIONS
    }


def test_user_preferences_round_trip_payload() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SESSION_TITLE: SlotOverride(
                provider="gemini",
                model="gemini-3.5-flash",
            )
        }
    )
    restored = UserModelPreferences.from_payload(prefs.to_payload())
    override = restored.override_for(ModelSlot.SESSION_TITLE)
    assert override is not None
    assert override.provider == "gemini"
    assert override.model == "gemini-3.5-flash"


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
