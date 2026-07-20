"""Unified model routing for every Vestry LLM surface.

Product code should:

1. ``await bind_actor_model_preferences(memory, actor=...)`` at request/turn entry
2. ``resolve(ModelSlot.X)`` / ``open_llm(ModelSlot.X)`` at the call site

Do not hardcode model ids or read ``settings.*_model`` from product paths.
"""

from vestry.runtime.model_routing.catalog import (
    MODEL_OPTIONS,
    SLOT_DEFINITIONS,
    ModelOption,
    ModelSlot,
    SlotDefinition,
    defaults_from_settings,
    get_slot_definition,
)
from vestry.runtime.model_routing.clients import (
    open_llm,
    resolve_binding,
    resolve_provider_client,
)
from vestry.runtime.model_routing.preferences import SlotOverride, UserModelPreferences
from vestry.runtime.model_routing.resolver import (
    ResolvedModelBinding,
    bind_preferences,
    get_bound_preferences,
    preferences_scope,
    reset_preferences,
    resolve,
    resolve_all,
)
from vestry.runtime.model_routing.store import (
    bind_actor_model_preferences,
    load_actor_model_preferences,
    load_user_model_preferences,
    save_user_model_preferences,
    set_model_preferences_memory_provider,
)

__all__ = [
    "MODEL_OPTIONS",
    "SLOT_DEFINITIONS",
    "ModelOption",
    "ModelSlot",
    "ResolvedModelBinding",
    "SlotDefinition",
    "SlotOverride",
    "UserModelPreferences",
    "bind_actor_model_preferences",
    "bind_preferences",
    "defaults_from_settings",
    "get_bound_preferences",
    "get_slot_definition",
    "load_actor_model_preferences",
    "load_user_model_preferences",
    "open_llm",
    "preferences_scope",
    "reset_preferences",
    "resolve",
    "resolve_all",
    "resolve_binding",
    "resolve_provider_client",
    "save_user_model_preferences",
    "set_model_preferences_memory_provider",
]
