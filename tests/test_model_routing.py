"""Unified model routing: catalog defaults, prefs overrides, resolve()."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import pytest

from vestry.config import Settings
from vestry.presentation.dependencies.auth import CurrentUser
from vestry.presentation.routers.agents import _model_preferences_response
from vestry.presentation.schemas.model_preferences import ModelPreferencesUpdate
from vestry.runtime.model_routing import (
    MODEL_OPTIONS,
    SLOT_DEFINITIONS,
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    load_user_model_preferences,
    preferences_scope,
    resolve,
    resolve_all,
)


def _install_settings(
    monkeypatch: pytest.MonkeyPatch,
    **values: Any,
) -> Settings:
    """Install isolated settings with only the supplied fields marked explicit."""

    from vestry import config as config_module

    configured = Settings.model_construct(_fields_set=set(values), **values)
    monkeypatch.setattr(config_module, "get_settings", lambda: configured)
    return configured


def test_catalog_covers_every_product_slot() -> None:
    slots = {definition.slot for definition in SLOT_DEFINITIONS}
    assert ModelSlot.TURN_OPENING in slots
    assert ModelSlot.SKILL_DISCOVERY in slots
    assert ModelSlot.TRANSACTION_PARSE in slots
    assert ModelSlot.TRANSACTION_DEFAULTS in slots
    assert ModelSlot.ATTRIBUTION_EVALUATOR in slots
    assert ModelSlot.CSV_IMPORT in slots
    assert len(MODEL_OPTIONS) >= 5


@pytest.fixture(autouse=True)
def _isolate_model_settings(monkeypatch):
    # Catalog tests must not inherit the developer's local deployment choices.
    _install_settings(monkeypatch)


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
    assert binding.provider == "qwen"
    assert binding.model == "Qwen3.6-27B"
    assert binding.enabled is True
    assert binding.mode == "qwen3.6-27b-thinking"
    assert binding.source in {"settings", "catalog"}


def test_product_defaults_match_settings_ui_baseline() -> None:
    """Empty prefs should surface the shipping AI-models page defaults."""

    prefs = UserModelPreferences()
    expected = {
        ModelSlot.SKILL_DISCOVERY: (
            "qwen",
            "Qwen3.6-27B",
            True,
            "qwen3.6-27b-thinking",
        ),
        ModelSlot.SESSION_TITLE: ("qwen", "Qwen3.6-27B", True, "qwen3.6-27b"),
        ModelSlot.MEMORY_EXTRACTION: ("deepseek", "deepseek-v4-flash-vision-exp", True, "deepseek-v4-flash-vision-exp-effort-low"),
        ModelSlot.TRANSACTION_PARSE: (
            "deepseek",
            "deepseek-v4-flash-vision-exp",
            True,
            "deepseek-v4-flash-vision-exp-effort-low",
        ),
        ModelSlot.TRANSACTION_DEFAULTS: (
            "typesafe",
            "jev-1.13.0",
            True,
            None,
        ),
        ModelSlot.CSV_IMPORT: ("glm", "glm-4.7-flash", True, "glm-4.7-flash"),
    }
    for slot, (provider, model, enabled, mode) in expected.items():
        binding = resolve(slot, prefs=prefs)
        assert binding.provider == provider, slot
        assert binding.model == model, slot
        assert binding.enabled is enabled, slot
        assert binding.mode == mode, slot

    response = _model_preferences_response(prefs)
    by_slot = {item.slot: item for item in response.slots}
    assert by_slot["session_title"].mode == "qwen3.6-27b"
    assert by_slot["skill_discovery"].enabled is True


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
                model="deepseek-v4-flash-vision-exp",
                enabled=True,
                mode="deepseek-v4-flash-vision-exp-effort-high",
            )
        }
    )

    binding = resolve(ModelSlot.SKILL_DISCOVERY, prefs=prefs)
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-v4-flash-vision-exp"
    assert binding.mode == "deepseek-v4-flash-vision-exp-effort-high"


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


@pytest.mark.asyncio
async def test_mode_bound_provider_allows_call_specific_option_override() -> None:
    from vestry.runtime.model_routing.clients import _ModeBoundProviderClient
    from vestry.runtime.providers.contracts import ProviderGenerationPolicy

    captured: dict[str, Any] = {}

    class RecordingProvider:
        async def create(self, **kwargs: Any) -> str:
            captured.update(kwargs)
            return "ok"

    client = _ModeBoundProviderClient(
        RecordingProvider(),
        {"thinking": True, "reasoning_effort": "high"},
        ProviderGenerationPolicy(),
    )

    result = await client.create(extra_body={"provider_options": {"thinking": False}})

    assert result == "ok"
    assert captured["extra_body"]["provider_options"] == {
        "thinking": False,
        "reasoning_effort": "high",
    }


@pytest.mark.parametrize(
    ("slot", "expected_options"),
    [
        (
            ModelSlot.CSV_IMPORT,
            {"thinking": False},
        ),
    ],
)
def test_open_llm_carries_catalog_mode_into_the_client(
    monkeypatch: pytest.MonkeyPatch,
    slot: ModelSlot,
    expected_options: dict[str, Any],
) -> None:
    from vestry.runtime.model_routing import clients as clients_module

    _install_settings(monkeypatch)
    observed: dict[str, Any] = {}

    class RecordingClient:
        def __init__(self, **kwargs: Any) -> None:
            observed.update(kwargs)

    monkeypatch.setattr(clients_module, "AsyncLLMClient", RecordingClient)
    _client, binding = clients_module.open_llm(slot)

    assert binding.source == "catalog"
    assert observed["provider_options"].items() >= expected_options.items()


def test_transaction_parse_model_only_override_infers_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(monkeypatch, transaction_parse_model="glm-5.1")

    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=UserModelPreferences())

    assert (binding.provider, binding.model) == ("glm", "glm-5.1")
    assert binding.mode == "glm-5.1"
    assert binding.source == "settings"


def test_transaction_parse_environment_model_infers_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry import config as config_module

    monkeypatch.delenv("TRANSACTION_PARSE_PROVIDER", raising=False)
    monkeypatch.delenv("transaction_parse_provider", raising=False)
    monkeypatch.setenv("TRANSACTION_PARSE_MODEL", "deepseek-v4-flash-vision-exp")
    configured = Settings(_env_file=None)
    monkeypatch.setattr(config_module, "get_settings", lambda: configured)

    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=UserModelPreferences())

    assert "transaction_parse_model" in configured.model_fields_set
    assert (binding.provider, binding.model) == (
        "deepseek",
        "deepseek-v4-flash-vision-exp",
    )
    assert binding.source == "settings"


def test_invalid_transaction_parse_setting_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(monkeypatch, transaction_parse_model="unknown-model")

    with pytest.raises(
        ValueError,
        match="invalid configured model binding for transaction_parse",
    ):
        resolve(ModelSlot.TRANSACTION_PARSE, prefs=UserModelPreferences())


def test_invalid_deployment_binding_is_scoped_and_valid_actor_override_wins(
    monkeypatch,
):
    _install_settings(monkeypatch, transaction_parse_model="unknown-model")
    assert (
        resolve(ModelSlot.SESSION_TITLE, prefs=UserModelPreferences()).source
        == "catalog"
    )
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_PARSE: SlotOverride(provider="glm", model="glm-5.1"),
        }
    )
    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=prefs)
    assert (binding.provider, binding.model, binding.source) == (
        "glm",
        "glm-5.1",
        "override",
    )


def test_csv_import_preserves_its_supported_legacy_environment_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(monkeypatch, glm_model="glm-5.1")

    csv_binding = resolve(ModelSlot.CSV_IMPORT, prefs=UserModelPreferences())

    assert (csv_binding.provider, csv_binding.model, csv_binding.source) == (
        "glm",
        "glm-5.1",
        "settings",
    )


@pytest.mark.asyncio
async def test_model_preference_repository_failure_is_not_replaced_by_defaults() -> (
    None
):
    class UnavailableRepository:
        async def get_user_model_preferences(self, _actor: str):
            raise ConnectionError("preference store unavailable")

    with pytest.raises(ConnectionError, match="preference store unavailable"):
        await load_user_model_preferences(
            UnavailableRepository(),  # type: ignore[arg-type]
            actor="owner-1",
        )


def test_glm_provider_default_does_not_override_attribution_evaluator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(
        monkeypatch,
        glm_model="glm-5.1",
        attribution_evaluator_enabled=True,
    )

    binding = resolve(
        ModelSlot.ATTRIBUTION_EVALUATOR,
        prefs=UserModelPreferences(),
    )

    assert (binding.provider, binding.model) == ("glm", "glm-5.2")
    assert binding.enabled is True
    assert binding.source == "settings"


@pytest.mark.parametrize(
    ("slot", "settings_values", "expected_enabled"),
    [
        (
            ModelSlot.CSV_IMPORT,
            {"csv_import_ai_enabled": False},
            False,
        ),
    ],
)
def test_enable_only_environment_settings_report_settings_source(
    monkeypatch: pytest.MonkeyPatch,
    slot: ModelSlot,
    settings_values: dict[str, Any],
    expected_enabled: bool,
) -> None:
    _install_settings(monkeypatch, **settings_values)

    binding = resolve(slot, prefs=UserModelPreferences())

    assert binding.enabled is expected_enabled
    assert binding.source == "settings"


def test_dedicated_csv_settings_are_independent_of_glm_provider_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(
        monkeypatch,
        glm_model="glm-5.1",
        csv_import_model="Qwen3.6-27B",
    )

    csv_binding = resolve(ModelSlot.CSV_IMPORT, prefs=UserModelPreferences())

    assert (csv_binding.provider, csv_binding.model, csv_binding.source) == (
        "qwen",
        "Qwen3.6-27B",
        "settings",
    )


def test_disallowed_override_is_rejected_without_selecting_another_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(monkeypatch)
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_PARSE: SlotOverride(
                provider="xai",
                model="grok-4.3-latest",
                mode="fast",
            )
        }
    )

    with pytest.raises(
        ValueError, match="invalid override model binding for transaction_parse"
    ):
        resolve(ModelSlot.TRANSACTION_PARSE, prefs=prefs)


@pytest.mark.asyncio
async def test_resolve_provider_client_injects_effective_mode_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from vestry.runtime.model_routing.clients import resolve_provider_client
    from vestry.runtime.providers.contracts import ProviderGenerationPolicy

    _install_settings(monkeypatch)
    observed: dict[str, Any] = {}

    class RecordingNativeClient:
        enabled = True

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            observed.update(kwargs)
            return {}

    native = RecordingNativeClient()

    class Registry:
        def resolve(self, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                client=native, generation_policy=ProviderGenerationPolicy()
            )

    client, binding = resolve_provider_client(
        ModelSlot.MEMORY_EXTRACTION,
        provider_registry=Registry(),
    )
    await client.create(model=binding.model, input=[], extra_body={"trace": "kept"})

    assert observed["extra_body"] == {
        "trace": "kept",
        "provider_options": {
            "thinking": True,
            "reasoning_effort": "low",
        },
    }


def test_preferences_scope_binds_contextvar() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.CSV_IMPORT: SlotOverride(
                provider="glm",
                model="glm-5.1",
            )
        }
    )
    with preferences_scope(prefs):
        binding = resolve(ModelSlot.CSV_IMPORT)
    assert binding.model == "glm-5.1"
    assert binding.source == "override"


@pytest.mark.asyncio
async def test_preferences_scope_isolated_between_concurrent_tasks() -> None:
    release = asyncio.Event()

    async def resolve_in_scope(model: str) -> str:
        prefs = UserModelPreferences(
            overrides={
                ModelSlot.CSV_IMPORT: SlotOverride(
                    provider="glm",
                    model=model,
                )
            }
        )
        with preferences_scope(prefs):
            await release.wait()
            await asyncio.sleep(0)
            return resolve(ModelSlot.CSV_IMPORT).model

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


def test_unknown_persisted_slots_are_ignored() -> None:
    restored = UserModelPreferences.from_payload(
        {
            "slots": {
                "retired_slot": {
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
    assert len(restored.overrides) == 1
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


def test_empty_preferences_response_has_no_override_sources() -> None:
    """Reset-to-default (PUT empty slots) must surface catalog/settings bindings."""

    response = _model_preferences_response(UserModelPreferences())
    assert response.slots
    assert all(slot.source != "override" for slot in response.slots)
    assert {slot.slot for slot in response.slots} >= {
        "skill_discovery",
        "session_title",
        "csv_import",
    }


@pytest.mark.asyncio
async def test_empty_put_persists_reset_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.routers.agents import put_model_preferences

    _install_settings(monkeypatch)

    class RecordingMemory:
        payload: dict[str, Any] | None = None

        async def upsert_user_model_preferences(
            self,
            _actor: str,
            payload: dict[str, Any],
        ) -> None:
            self.payload = payload

    memory = RecordingMemory()
    response = await put_model_preferences(
        ModelPreferencesUpdate(slots=[]),
        CurrentUser(
            id=uuid4(),
            username="model-routing-test",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        ),
        memory,  # type: ignore[arg-type]
    )

    assert memory.payload == {"version": 1, "slots": {}}
    assert response.slots
    assert all(slot.source != "override" for slot in response.slots)


def test_screenshot_parse_uses_deepseek_while_preserving_text_override(monkeypatch):
    _install_settings(monkeypatch, transaction_parse_model="glm-5.1")
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_PARSE: SlotOverride(
                provider="qwen",
                model="Qwen3.6-27B",
                mode="qwen3.6-27b-thinking",
            )
        }
    )
    text_binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=prefs)
    image_binding = resolve(
        ModelSlot.TRANSACTION_PARSE, prefs=prefs, input_modality="image"
    )
    assert text_binding.provider == "qwen"
    assert image_binding.provider == "deepseek"
    assert image_binding.model == "deepseek-v4-flash-vision-exp"
    assert image_binding.mode == "deepseek-v4-flash-vision-exp-effort-low"


def test_visual_binding_is_shared_across_consumers(monkeypatch):
    _install_settings(monkeypatch)
    for slot in (ModelSlot.TRANSACTION_PARSE, ModelSlot.CSV_IMPORT):
        binding = resolve(slot, prefs=UserModelPreferences(), input_modality="image")
        assert binding.provider == "deepseek"
        assert binding.model == "deepseek-v4-flash-vision-exp"


def test_quick_suggestions_migrates_old_chat_overrides_to_native_jev():
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "transaction_defaults": {
                    "provider": "qwen",
                    "model": "Qwen3.6-27B",
                    "mode": "qwen3.6-27b",
                }
            }
        }
    )
    binding = resolve(ModelSlot.TRANSACTION_DEFAULTS, prefs=prefs)
    assert (binding.provider, binding.model, binding.mode) == (
        "typesafe",
        "jev-1.13.0",
        None,
    )
    from vestry.runtime.model_routing.clients import open_llm

    with pytest.raises(RuntimeError, match="native System One"):
        open_llm(ModelSlot.TRANSACTION_DEFAULTS)
    with pytest.raises(ValueError, match="text only"):
        resolve(ModelSlot.TRANSACTION_DEFAULTS, input_modality="image")


def test_jev_preference_round_trip_and_slot_isolation():
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "transaction_defaults": {
                    "provider": "typesafe",
                    "model": "jev-1.13.0",
                    "mode": None,
                },
                "csv_import": {"provider": "typesafe", "model": "jev-1.13.0"},
            }
        }
    )
    assert ModelSlot.CSV_IMPORT not in prefs.overrides
    assert resolve(ModelSlot.TRANSACTION_DEFAULTS, prefs=prefs).source == "override"
    assert UserModelPreferences.from_payload(prefs.to_payload()) == prefs
