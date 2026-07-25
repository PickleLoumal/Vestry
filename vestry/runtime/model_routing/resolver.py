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

from vestry.runtime.model_routing.catalog import (
    ModelSlot,
    ProviderId,
    defaults_from_settings,
    get_option,
    get_slot_definition,
)
from vestry.runtime.model_routing.preferences import UserModelPreferences

_bound_prefs: ContextVar[UserModelPreferences | None] = ContextVar(
    "vestry_model_preferences",
    default=None,
)


@dataclass(frozen=True, slots=True)
class ResolvedModelBinding:
    slot: ModelSlot
    provider: ProviderId
    model: str
    enabled: bool
    label: str
    source: str
    """``override`` | ``settings`` | ``catalog`` — for diagnostics only."""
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


def resolve(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
) -> ResolvedModelBinding:
    """Resolve a slot against bound prefs (or an explicit prefs argument)."""

    slot_id = ModelSlot(slot) if not isinstance(slot, ModelSlot) else slot
    definition = get_slot_definition(slot_id)
    effective_prefs = prefs if prefs is not None else get_bound_preferences()
    settings_defaults = defaults_from_settings()
    default_provider, default_model, default_enabled = settings_defaults.get(
        slot_id,
        (
            definition.default_provider,
            definition.default_model,
            definition.default_enabled,
        ),
    )

    source = "settings"
    mode: str | None = None
    provider: ProviderId = default_provider
    model = default_model
    enabled = default_enabled if definition.has_enable_flag else True

    override = effective_prefs.override_for(slot_id) if effective_prefs else None
    if override is not None:
        provider = override.provider
        model = override.model
        source = "override"
        mode = override.mode
        if definition.has_enable_flag and override.enabled is not None:
            enabled = override.enabled

    option = get_option(provider, model)
    if option is None:
        provider = definition.default_provider
        model = definition.default_model
        option = get_option(provider, model)
        source = "catalog"
        mode = None
        if definition.has_enable_flag and override is None:
            enabled = definition.default_enabled

    label = option.label if option is not None else model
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
