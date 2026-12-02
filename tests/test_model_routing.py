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
    assert ModelSlot.CHAT_SUGGESTIONS in slots
    assert ModelSlot.TRANSACTION_PARSE in slots
    assert ModelSlot.TRANSACTION_DEFAULTS in slots
    assert ModelSlot.ATTRIBUTION_EVALUATOR in slots
    assert ModelSlot.CSV_IMPORT in slots
    assert {option.provider for option in MODEL_OPTIONS} == {
        "deepseek",
        "typesafe",
        "openai",
        "chatgpt",
    }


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
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=UserModelPreferences())
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-flash"
    assert binding.enabled is True
    assert binding.mode == "deepseek-flash-effort-low"
    assert binding.source in {"settings", "catalog"}


def test_product_defaults_match_settings_ui_baseline() -> None:
    """Empty prefs should surface the shipping AI-models page defaults."""

    prefs = UserModelPreferences()
    expected = {
        ModelSlot.CHAT_SUGGESTIONS: (
            "deepseek",
            "deepseek-flash",
            True,
            "deepseek-flash-effort-low",
        ),
        ModelSlot.SESSION_TITLE: (
            "deepseek",
            "deepseek-flash",
            True,
            "deepseek-flash-effort-low",
        ),
        ModelSlot.MEMORY_EXTRACTION: (
            "deepseek",
            "deepseek-flash",
            True,
            "deepseek-flash-effort-low",
        ),
        ModelSlot.TRANSACTION_PARSE: (
            "deepseek",
            "deepseek-flash",
            True,
            "deepseek-flash-effort-low",
        ),
        ModelSlot.TRANSACTION_DEFAULTS: (
            "typesafe",
            "jev-1.13.0",
            True,
            None,
        ),
        ModelSlot.CSV_IMPORT: (
            "deepseek",
            "deepseek-flash",
            True,
            "deepseek-flash-effort-low",
        ),
    }
    for slot, (provider, model, enabled, mode) in expected.items():
        binding = resolve(slot, prefs=prefs)
        assert binding.provider == provider, slot
        assert binding.model == model, slot
        assert binding.enabled is enabled, slot
        assert binding.mode == mode, slot

    response = _model_preferences_response(prefs)
    by_slot = {item.slot: item for item in response.slots}
    assert by_slot["session_title"].mode == "deepseek-flash-effort-low"
    assert by_slot["chat_suggestions"].enabled is True


def test_resolve_honors_actor_override() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.CHAT_SUGGESTIONS: SlotOverride(
                provider="deepseek",
                model="deepseek-flash",
                enabled=True,
            )
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-flash"
    assert binding.enabled is True
    assert binding.source == "override"


def test_resolve_accepts_deepseek_v4_actor_override() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.CHAT_SUGGESTIONS: SlotOverride(
                provider="deepseek",
                model="deepseek-flash",
                enabled=True,
                mode="deepseek-flash-effort-high",
            )
        }
    )

    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-flash"
    assert binding.mode == "deepseek-flash-effort-high"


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
            ModelSlot.CHAT_SUGGESTIONS: SlotOverride(
                provider="deepseek",
                model="deepseek-flash",
                enabled=True,
                mode="deepseek-flash-effort-max",
            )
        }
    )

    _client, binding = clients_module.open_llm(
        ModelSlot.CHAT_SUGGESTIONS,
        prefs=prefs,
    )

    assert binding.mode == "deepseek-flash-effort-max"
    assert observed["provider_options"] == {
        "thinking": True,
        "reasoning_effort": "max",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("selected_model", "deployment_model"),
    [
        ("deepseek-v4-pro", "deepseek-flash"),
        ("deepseek-flash", "deepseek-v4-pro"),
    ],
)
async def test_open_llm_csv_requests_use_resolved_model(
    monkeypatch: pytest.MonkeyPatch,
    selected_model: str,
    deployment_model: str,
) -> None:
    from vestry.imports.ai_mapping import AsyncLLMJsonAdapter
    from vestry.infrastructure.clients import llm as llm_module
    from vestry.runtime.model_routing import open_llm

    requests: list[dict[str, Any]] = []

    class RecordingResponsesClient:
        enabled = True

        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def create(self, **kwargs: Any) -> dict[str, str]:
            requests.append(kwargs)
            return {"output_text": '{"ok": true}'}

        async def close(self) -> None:
            pass

    monkeypatch.setattr(llm_module.settings, "deepseek_model", deployment_model)
    monkeypatch.setattr(
        "vestry.infrastructure.clients.deepseek_responses.DeepSeekResponsesClient",
        RecordingResponsesClient,
    )
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.CSV_IMPORT: SlotOverride(
                provider="deepseek",
                model=selected_model,
                mode=f"{selected_model}-effort-high",
            )
        }
    )
    with preferences_scope(prefs):
        client, binding = open_llm(ModelSlot.CSV_IMPORT)
    try:
        result = await AsyncLLMJsonAdapter(client).complete_json(
            system_prompt="Return JSON", user_prompt="{}", response_schema={}
        )
        assert result == {"ok": True}
        assert requests[0]["model"] == binding.model == selected_model
        assert requests[0]["extra_body"]["provider_options"] == {
            "thinking": True,
            "reasoning_effort": "high",
        }
        await client.chat(messages=[], model=deployment_model)
        await client.chat(messages=[])
        assert [request["model"] for request in requests] == [
            selected_model,
            deployment_model,
            selected_model,
        ]
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_mode_bound_provider_allows_call_specific_option_override() -> None:
    from vestry.runtime.model_routing.clients import _SlotProviderClient
    from vestry.runtime.providers.contracts import ProviderGenerationPolicy

    captured: dict[str, Any] = {}

    class RecordingProvider:
        async def create(self, **kwargs: Any) -> str:
            captured.update(kwargs)
            return "ok"

    client = _SlotProviderClient(
        RecordingProvider(),
        {"thinking": True, "reasoning_effort": "high"},
        ProviderGenerationPolicy(),
        output_token_limit=None,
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
            {"thinking": True, "reasoning_effort": "low"},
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
    _install_settings(monkeypatch, transaction_parse_model="deepseek-flash")

    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=UserModelPreferences())

    assert (binding.provider, binding.model) == ("deepseek", "deepseek-flash")
    assert binding.mode == "deepseek-flash-effort-low"
    assert binding.source == "settings"


def test_transaction_parse_environment_model_infers_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry import config as config_module

    monkeypatch.delenv("TRANSACTION_PARSE_PROVIDER", raising=False)
    monkeypatch.delenv("transaction_parse_provider", raising=False)
    monkeypatch.setenv("TRANSACTION_PARSE_MODEL", "deepseek-flash")
    configured = Settings(_env_file=None)
    monkeypatch.setattr(config_module, "get_settings", lambda: configured)

    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=UserModelPreferences())

    assert "transaction_parse_model" in configured.model_fields_set
    assert (binding.provider, binding.model) == (
        "deepseek",
        "deepseek-flash",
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
            ModelSlot.TRANSACTION_PARSE: SlotOverride(
                provider="deepseek", model="deepseek-flash"
            ),
        }
    )
    binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=prefs)
    assert (binding.provider, binding.model, binding.source) == (
        "deepseek",
        "deepseek-flash",
        "override",
    )


def test_csv_import_retires_legacy_glm_environment_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_settings(monkeypatch, glm_model="glm-5.1")

    csv_binding = resolve(ModelSlot.CSV_IMPORT, prefs=UserModelPreferences())

    assert (csv_binding.provider, csv_binding.model, csv_binding.source) == (
        "deepseek",
        "deepseek-flash",
        "catalog",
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

    assert (binding.provider, binding.model) == (
        "deepseek",
        "deepseek-flash",
    )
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
        csv_import_model="deepseek-flash",
    )

    csv_binding = resolve(ModelSlot.CSV_IMPORT, prefs=UserModelPreferences())

    assert (csv_binding.provider, csv_binding.model, csv_binding.source) == (
        "deepseek",
        "deepseek-flash",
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
                provider="deepseek",
                model="deepseek-flash",
            )
        }
    )
    with preferences_scope(prefs):
        binding = resolve(ModelSlot.CSV_IMPORT)
    assert binding.model == "deepseek-flash"
    assert binding.source == "override"


@pytest.mark.asyncio
async def test_preferences_scope_isolated_between_concurrent_tasks() -> None:
    release = asyncio.Event()

    async def resolve_in_scope(model: str) -> str:
        prefs = UserModelPreferences(
            overrides={
                ModelSlot.CSV_IMPORT: SlotOverride(
                    provider="deepseek",
                    model=model,
                )
            }
        )
        with preferences_scope(prefs):
            await release.wait()
            await asyncio.sleep(0)
            return resolve(ModelSlot.CSV_IMPORT).model

    first = asyncio.create_task(resolve_in_scope("deepseek-flash"))
    second = asyncio.create_task(resolve_in_scope("deepseek-v4-pro"))
    await asyncio.sleep(0)
    release.set()

    assert await asyncio.gather(first, second) == [
        "deepseek-flash",
        "deepseek-v4-pro",
    ]


def test_resolve_all_returns_every_slot() -> None:
    bindings = resolve_all(prefs=UserModelPreferences())
    assert {binding.slot for binding in bindings} == {
        definition.slot for definition in SLOT_DEFINITIONS
    }


def test_user_preferences_round_trip_payload() -> None:
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.SESSION_TITLE: SlotOverride(
                provider="deepseek",
                model="deepseek-flash",
            )
        }
    )
    restored = UserModelPreferences.from_payload(prefs.to_payload())
    override = restored.override_for(ModelSlot.SESSION_TITLE)
    assert override is not None
    assert override.provider == "deepseek"
    assert override.model == "deepseek-flash"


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
                "chat_suggestions": {
                    "provider": "xai",
                    "model": "not-a-real-model",
                    "enabled": True,
                }
            }
        }
    )
    assert restored.override_for(ModelSlot.CHAT_SUGGESTIONS) is None


def test_empty_preferences_response_has_no_override_sources() -> None:
    """Reset-to-default (PUT empty slots) must surface catalog/settings bindings."""

    response = _model_preferences_response(UserModelPreferences())
    assert response.slots
    assert all(slot.source != "override" for slot in response.slots)
    assert {slot.slot for slot in response.slots} >= {
        "chat_suggestions",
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
    _install_settings(monkeypatch, transaction_parse_model="deepseek-flash")
    prefs = UserModelPreferences(
        overrides={
            ModelSlot.TRANSACTION_PARSE: SlotOverride(
                provider="deepseek",
                model="deepseek-flash",
                mode="deepseek-flash-effort-high",
            )
        }
    )
    text_binding = resolve(ModelSlot.TRANSACTION_PARSE, prefs=prefs)
    image_binding = resolve(
        ModelSlot.TRANSACTION_PARSE, prefs=prefs, input_modality="image"
    )
    assert text_binding.provider == "deepseek"
    assert image_binding.provider == "deepseek"
    assert image_binding.model == "deepseek-flash"
    assert image_binding.mode == text_binding.mode == "deepseek-flash-effort-high"


def test_visual_binding_is_shared_across_consumers(monkeypatch):
    _install_settings(monkeypatch)
    for slot in (ModelSlot.TRANSACTION_PARSE, ModelSlot.CSV_IMPORT):
        binding = resolve(slot, prefs=UserModelPreferences(), input_modality="image")
        assert binding.provider == "deepseek"
        assert binding.model == "deepseek-flash"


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


def test_retired_saved_provider_preserves_disabled_feature():
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_suggestions": {
                    "provider": "qwen",
                    "model": "Qwen3.6-27B",
                    "mode": "qwen3.6-27b-thinking",
                    "enabled": False,
                }
            }
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.provider == "deepseek"
    assert binding.enabled is False
    assert binding.mode == "deepseek-flash-effort-low"


def test_only_retained_providers_are_exposed_and_used_by_default():
    response = _model_preferences_response(UserModelPreferences())
    assert {option.provider for option in response.options} == {
        "deepseek",
        "typesafe",
        "openai",
        "chatgpt",
    }
    for binding in resolve_all(prefs=UserModelPreferences()):
        assert binding.provider in {"deepseek", "typesafe"}
    for slot in response.slots:
        assert all(
            key.startswith(("deepseek:", "typesafe:", "openai:", "chatgpt:"))
            for key in slot.allowed_keys
        )


@pytest.mark.parametrize(
    "slot,values",
    [
        (
            ModelSlot.SESSION_TITLE,
            {"session_title_provider": "qwen", "session_title_model": "Qwen3.6-27B"},
        ),
        (ModelSlot.TRANSACTION_PARSE, {"transaction_parse_model": "glm-5.1"}),
        (ModelSlot.ATTRIBUTION_EVALUATOR, {"attribution_evaluator_model": "glm-5.2"}),
    ],
)
def test_retired_deployment_choices_use_retained_default(monkeypatch, slot, values):
    _install_settings(monkeypatch, **values)
    binding = resolve(slot, prefs=UserModelPreferences())
    assert binding.provider == "deepseek"
    assert binding.model == "deepseek-flash"


@pytest.mark.parametrize("model", ["deepseek-v4-flash", "deepseek-v4-flash-vision-exp"])
@pytest.mark.parametrize("effort", ["low", "high", "max"])
def test_retired_deepseek_preferences_keep_effort_and_feature_flag(model, effort):
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_suggestions": {
                    "provider": "deepseek",
                    "model": model,
                    "mode": f"{model}-effort-{effort}",
                    "enabled": False,
                }
            }
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.model == "deepseek-flash"
    assert binding.mode == f"deepseek-flash-effort-{effort}"
    assert binding.enabled is False


@pytest.mark.parametrize("provider", ["openai", "chatgpt"])
@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("gpt-6.1-terra", "none"),
        ("gpt-6.1-terra", "max"),
        ("gpt-6.1-sol", "high"),
        ("gpt-6.1-sol", "max"),
    ],
)
def test_gpt6_preferences_preserve_model_effort_and_credential_identity(
    provider, model, effort
):
    mode = f"{provider}:{model}:effort:{effort}"
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_suggestions": {
                    "provider": provider,
                    "model": model,
                    "mode": mode,
                    "enabled": True,
                }
            }
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.provider == provider
    assert binding.model == model
    assert binding.mode == mode
    assert binding.enabled is True


def test_supported_pro_preference_is_not_migrated():
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_suggestions": {
                    "provider": "deepseek",
                    "model": "deepseek-v4-pro",
                    "mode": "deepseek-v4-pro-effort-max",
                    "enabled": False,
                }
            }
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert binding.model == "deepseek-v4-pro"
    assert binding.mode == "deepseek-v4-pro-effort-max"
    assert binding.enabled is False


@pytest.mark.parametrize(
    "slot", [ModelSlot.MEMORY_EXTRACTION, ModelSlot.MEMORY_CONSOLIDATION]
)
def test_memory_binding_does_not_depend_on_persisted_user_preferences(slot):
    from vestry.runtime.model_routing.catalog import get_slot_definition

    assert not get_slot_definition(slot).user_configurable
    preferences = UserModelPreferences.from_payload(
        {
            "version": 1,
            "slots": {
                slot.value: {
                    "provider": "deepseek",
                    "model": "deepseek-flash",
                    "mode": "deepseek-flash-effort-high",
                }
            },
        }
    )
    with preferences_scope(None):
        assert preferences.override_for(slot) is None
        assert resolve(slot, prefs=preferences) == resolve(slot)


@pytest.mark.parametrize("model", ["gpt-6-luna", "account-model"])
def test_subscription_preferences_preserve_models_outside_api_allowlist(model):
    mode = f"chatgpt:{model}:effort:low"
    prefs = UserModelPreferences.from_payload(
        {
            "slots": {
                "chat_suggestions": {
                    "provider": "chatgpt",
                    "model": model,
                    "mode": mode,
                    "enabled": False,
                }
            }
        }
    )
    binding = resolve(ModelSlot.CHAT_SUGGESTIONS, prefs=prefs)
    assert (binding.provider, binding.model, binding.mode) == ("chatgpt", model, mode)
    assert binding.enabled is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "slot", [ModelSlot.MEMORY_EXTRACTION, ModelSlot.MEMORY_CONSOLIDATION]
)
async def test_memory_ceiling_survives_the_model_modes_thinking_floor(
    monkeypatch, slot
):
    from unittest.mock import AsyncMock

    from vestry.runtime.model_routing.clients import resolve_provider_client
    from vestry.runtime.providers.base import ProviderRegistry

    _install_settings(monkeypatch)
    native = AsyncMock(enabled=True)
    client, binding = resolve_provider_client(
        slot,
        provider_registry=ProviderRegistry(deepseek_factory=lambda: native),
        output_token_limit=8192,
    )
    await client.create(model=binding.model, input=[])
    wire = native.create.await_args.kwargs
    assert wire["extra_body"]["provider_options"]["thinking"] is True
    assert wire["max_output_tokens"] == 8192
