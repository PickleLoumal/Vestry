"""Resolve ModelSlot → concrete provider/model/enabled binding.

Resolution order (unified, no call-site patches):
1. Actor prefs bound on the current ContextVar (request/turn scope)
2. Env/settings defaults from ``defaults_from_settings``
3. Static catalog defaults on the SlotDefinition

Every product LLM call site should call ``resolve(slot)`` (or
``open_llm(slot)``) and never read ``settings.*_model`` directly.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Literal

from vestry.config import settings
from vestry.runtime.model_routing.catalog import (
    DEFAULT_VISION_MODE,
    DEFAULT_VISION_MODEL,
    ModelSlot,
    ProviderId,
    defaults_from_settings,
    get_option,
    get_slot_definition,
    model_allowed_for_slot,
)
from vestry.runtime.model_routing.preferences import UserModelPreferences

_bound_prefs: ContextVar[UserModelPreferences | None] = ContextVar(
    "vestry_model_preferences",
    default=None,
)

BindingSource = Literal["override", "settings", "catalog"]


@dataclass(frozen=True, slots=True)
class ResolvedModelBinding:
    slot: ModelSlot
    provider: ProviderId
    model: str
    enabled: bool
    label: str
    source: BindingSource
    mode: str | None = None
    """Canonical model profile id when the actor selected an effort mode."""


def get_bound_preferences() -> UserModelPreferences | None:
    return _bound_prefs.get()


def bind_preferences(prefs: UserModelPreferences | None) -> Token:
    """Bind actor prefs for the current async task / request."""
    return _bound_prefs.set(prefs)


def reset_preferences(token: Token) -> None:
    _bound_prefs.reset(token)


@contextmanager
def preferences_scope(prefs: UserModelPreferences | None) -> Iterator[None]:
    token = bind_preferences(prefs)
    try:
        yield
    finally:
        reset_preferences(token)


def _default_mode_for_binding(provider: ProviderId, model: str) -> str | None:
    """Choose a concrete direct/off mode when a binding omits an effort mode."""

    from vestry.orchestrator.chat_model_modes import CHAT_MODEL_MODES
    from vestry.runtime.providers.contracts import ProviderName

    if provider == "typesafe":
        return None
    if provider == "chatgpt":
        return f"chatgpt:{model}:effort:default"
    provider_name = ProviderName(provider)
    matches = [
        profile
        for profile in CHAT_MODEL_MODES
        if profile.provider is provider_name and profile.provider_model == model
    ]
    if provider in {"openai", "chatgpt"}:
        return next(
            (profile.id for profile in matches if profile.reasoning_effort == "medium"),
            None,
        )
    direct = next((profile for profile in matches if not profile.thinking), None)
    selected = direct or (matches[0] if matches else None)
    return selected.id if selected is not None else None


def _validated_mode(
    mode: str | None,
    *,
    provider: ProviderId,
    model: str,
) -> str | None:
    if mode is None:
        return _default_mode_for_binding(provider, model)

    from vestry.orchestrator.chat_model_modes import (
        resolve_chat_model_mode_strict,
    )

    profile = resolve_chat_model_mode_strict(mode)
    if profile.provider.value != provider or profile.provider_model != model:
        raise ValueError("Model mode does not match its provider/model binding")
    return profile.id


def resolve(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
    input_modality: Literal["text", "image"] = "text",
) -> ResolvedModelBinding:
    """Resolve a slot against bound prefs (or an explicit prefs argument)."""

    slot_id = ModelSlot(slot) if not isinstance(slot, ModelSlot) else slot
    definition = get_slot_definition(slot_id)
    effective_prefs = prefs if prefs is not None else get_bound_preferences()
    override = effective_prefs.override_for(slot_id) if effective_prefs else None
    settings_defaults = defaults_from_settings(slot=slot_id)
    settings_default = settings_defaults.get(slot_id)
    if settings_default is None:
        provider = definition.default_provider
        model = definition.default_model
        enabled = definition.default_enabled
        source: BindingSource = "catalog"
    else:
        provider = settings_default.provider
        model = settings_default.model
        enabled = settings_default.enabled
        source = settings_default.source
    if not definition.has_enable_flag:
        enabled = True
    mode = (
        definition.default_mode
        if provider == definition.default_provider and model == definition.default_model
        else _default_mode_for_binding(provider, model)
    )

    if override is not None:
        provider = override.provider
        model = override.model
        source = "override"
        mode = override.mode or _default_mode_for_binding(provider, model)
        if definition.has_enable_flag and override.enabled is not None:
            enabled = override.enabled

    # Retained API model preferences use the platform account after migration.
    if (
        settings.inference_mode == "managed"
        and provider == "chatgpt"
        and get_option("openai", model) is not None
    ):
        provider = "openai"
        mode = (
            _default_mode_for_binding(provider, model)
            if not mode or mode.endswith(":effort:default")
            else mode.replace("chatgpt:", "openai:", 1)
        )

    # DeepSeek retired these API models; preserve the selected effort at cutover.
    if provider == "deepseek" and model in {
        "deepseek-v4-flash",
        "deepseek-v4-flash-vision-exp",
    }:
        from vestry.orchestrator.chat_model_modes import resolve_chat_model_mode_strict

        profile = resolve_chat_model_mode_strict(mode)
        if profile.provider.value != provider or profile.provider_model != model:
            raise ValueError("Model mode does not match its provider/model")
        model = DEFAULT_VISION_MODEL.model
        mode = f"{model}-effort-{profile.reasoning_effort}"

    option = get_option(provider, model)
    if option is None or not model_allowed_for_slot(definition, provider, model):
        origin = "configured" if source == "settings" else source
        raise ValueError(
            f"invalid {origin} model binding for {slot_id.value}: {provider}:{model}"
        )

    # The shared visual-input default applies to every consumer. A text-only
    # slot preference must not silently select a non-visual model for an image.
    if input_modality == "image" and slot_id is ModelSlot.TRANSACTION_DEFAULTS:
        raise ValueError("Quick suggestions accepts text only")
    if input_modality == "image" and provider not in {"openai", "chatgpt"}:
        provider = DEFAULT_VISION_MODEL.provider
        model = DEFAULT_VISION_MODEL.model
        mode = DEFAULT_VISION_MODE
        source = "catalog"
        option = DEFAULT_VISION_MODEL

    mode = _validated_mode(mode, provider=provider, model=model)

    label = option.label if option is not None else model
    if settings.inference_mode == "managed":
        label = label.removesuffix(" (API key)")
    return ResolvedModelBinding(
        slot=slot_id,
        provider=provider,
        model=model,
        enabled=enabled,
        label=label,
        source=source,
        mode=mode,
    )


def resolve_all(
    *,
    prefs: UserModelPreferences | None = None,
) -> list[ResolvedModelBinding]:
    from vestry.runtime.model_routing.catalog import SLOT_DEFINITIONS

    return [resolve(definition.slot, prefs=prefs) for definition in SLOT_DEFINITIONS]
