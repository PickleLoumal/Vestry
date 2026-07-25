"""Canonical catalog of every Vestry LLM use-case (ModelSlot).

This is the single source of truth for:
- which product surfaces call a model
- which provider/model options each surface may use
- env/settings defaults when the user has not overridden anything

Call sites must resolve through ``resolver.resolve(slot)`` — never hardcode a
model id or read ``settings.*_model`` directly for product AI work.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

ProviderId = Literal["xai", "gemini", "glm", "deepseek", "qwen"]


class ModelSlot(StrEnum):
    """Stable ids for every product LLM surface.

    Chat turn models are chosen in the Chat composer (not a settings slot).
    ``CHAT_DEFAULT`` remains only as a legacy id ignored when loading old prefs.
    """

    CHAT_DEFAULT = "chat_default"  # legacy — not in SLOT_DEFINITIONS / settings UI
    TURN_OPENING = "turn_opening"
    SKILL_DISCOVERY = "skill_discovery"
    TRANSACTION_PARSE = "transaction_parse"
    TRANSACTION_DEFAULTS = "transaction_defaults"
    SESSION_TITLE = "session_title"
    ATTRIBUTION_EVALUATOR = "attribution_evaluator"
    MEMORY_EXTRACTOR = "memory_extractor"
    CSV_IMPORT = "csv_import"
    ONBOARDING = "onboarding"
    SCOUT = "scout"


@dataclass(frozen=True, slots=True)
class ModelOption:
    provider: ProviderId
    model: str
    label: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass(frozen=True, slots=True)
class SlotDefinition:
    slot: ModelSlot
    group: str
    title: str
    description: str
    default_provider: ProviderId
    default_model: str
    allowed_keys: frozenset[str]
    """Option keys (``provider:model``) permitted for this slot."""

    has_enable_flag: bool = False
    """When True, the slot may be toggled off without deleting the model choice."""

    default_enabled: bool = True
    """Only meaningful when ``has_enable_flag`` is True."""

    user_configurable: bool = True
    """Whether this internal slot is exposed through user model preferences."""


# Curated product options. Keep this list intentional — not every upstream
# model id belongs in the settings UI.
MODEL_OPTIONS: tuple[ModelOption, ...] = (
    ModelOption("xai", "grok-4.3-latest", "Grok 4.3"),
    ModelOption("xai", "grok-4-1-fast-reasoning", "Grok 4.1 Fast Reasoning"),
    ModelOption("xai", "grok-4.5", "Grok 4.5"),
    ModelOption("gemini", "gemini-3.5-flash", "Gemini 3.5 Flash"),
    ModelOption("glm", "glm-5.2", "GLM 5.2"),
    ModelOption("glm", "glm-5.1", "GLM 5.1"),
    ModelOption("glm", "glm-4.7-flash", "GLM 4.7 Flash"),
    ModelOption("glm", "glm-4.7-flashx", "GLM 4.7 FlashX"),
    ModelOption("deepseek", "deepseek-v4-flash", "DeepSeek V4 Flash"),
    ModelOption("deepseek", "deepseek-v4-pro", "DeepSeek V4 Pro"),
    ModelOption("qwen", "Qwen3.6-27B", "Qwen 3.6 27B"),
)

_OPTION_BY_KEY: dict[str, ModelOption] = {
    option.key: option for option in MODEL_OPTIONS
}


def option_key(provider: str, model: str) -> str:
    return f"{provider}:{model}"


def get_option(provider: str, model: str) -> ModelOption | None:
    return _OPTION_BY_KEY.get(option_key(provider, model))


def _keys_for(*options: ModelOption) -> frozenset[str]:
    return frozenset(option.key for option in options)


# Settings UI: Chat/Automation models plus fast GLM 4.7 variants.
_SETTINGS_MODEL_KEYS = _keys_for(
    ModelOption("glm", "glm-5.2", "GLM 5.2"),
    ModelOption("glm", "glm-5.1", "GLM 5.1"),
    ModelOption("glm", "glm-4.7-flash", "GLM 4.7 Flash"),
    ModelOption("glm", "glm-4.7-flashx", "GLM 4.7 FlashX"),
    ModelOption("deepseek", "deepseek-v4-flash", "DeepSeek V4 Flash"),
    ModelOption("deepseek", "deepseek-v4-pro", "DeepSeek V4 Pro"),
    ModelOption("qwen", "Qwen3.6-27B", "Qwen 3.6 27B"),
)


def _build_slot_definitions() -> tuple[SlotDefinition, ...]:
    """Build slot defaults. Env settings are applied in ``defaults_from_settings``."""

    return (
        # Chat turn model is owned by ChatInput — not a settings slot.
        SlotDefinition(
            slot=ModelSlot.TURN_OPENING,
            group="Chat",
            title="Opening turn policy",
            description=(
                "Classifies direct versus agentic opening text routing without "
                "changing the selected chat model profile."
            ),
            default_provider="glm",
            default_model="glm-4.7-flash",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.SKILL_DISCOVERY,
            group="Chat",
            title="Skill matching",
            description=(
                "Finds the best skills for the current request before the main reply."
            ),
            default_provider="glm",
            default_model="glm-4.7-flash",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=False,
        ),
        SlotDefinition(
            slot=ModelSlot.SESSION_TITLE,
            group="Chat",
            title="Session titles",
            description="Names new chat sessions from the first exchange.",
            default_provider="glm",
            default_model="glm-4.7-flash",
            allowed_keys=_SETTINGS_MODEL_KEYS,
        ),
        SlotDefinition(
            slot=ModelSlot.ATTRIBUTION_EVALUATOR,
            group="Chat",
            title="Attribution evaluation",
            description=(
                "Evaluates finalized claim-to-evidence support asynchronously."
            ),
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=False,
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.MEMORY_EXTRACTOR,
            group="Chat",
            title="Memory extraction",
            description="Proposes lasting memories after a chat turn finishes.",
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=False,
        ),
        SlotDefinition(
            slot=ModelSlot.ONBOARDING,
            group="Chat",
            title="Onboarding",
            description="Powers the guided setup conversation.",
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
        ),
        SlotDefinition(
            slot=ModelSlot.TRANSACTION_PARSE,
            group="Transactions",
            title="Natural-language parse",
            description="Turns a sentence into a filled transaction draft.",
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
        ),
        SlotDefinition(
            slot=ModelSlot.TRANSACTION_DEFAULTS,
            group="Transactions",
            title="Quick suggestions",
            description=(
                "Suggests account, category, and tags while you edit a transaction."
            ),
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
        ),
        SlotDefinition(
            slot=ModelSlot.CSV_IMPORT,
            group="Imports",
            title="CSV import analysis",
            description=(
                "Maps columns and classifies uncertain rows when AI is enabled "
                "for an upload."
            ),
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=True,
        ),
        SlotDefinition(
            slot=ModelSlot.SCOUT,
            group="Research",
            title="Market research",
            description=(
                "Synthesizes web and market research when Scout tools run in chat."
            ),
            default_provider="glm",
            default_model="glm-5.2",
            allowed_keys=_SETTINGS_MODEL_KEYS,
        ),
    )


SLOT_DEFINITIONS: tuple[SlotDefinition, ...] = _build_slot_definitions()
_SLOT_BY_ID: dict[ModelSlot, SlotDefinition] = {
    definition.slot: definition for definition in SLOT_DEFINITIONS
}


def get_slot_definition(slot: ModelSlot | str) -> SlotDefinition:
    key = ModelSlot(slot) if not isinstance(slot, ModelSlot) else slot
    try:
        return _SLOT_BY_ID[key]
    except KeyError as exc:
        raise KeyError(f"Unknown model slot: {slot}") from exc


def defaults_from_settings() -> dict[ModelSlot, tuple[ProviderId, str, bool]]:
    """Map env Settings into per-slot defaults without mutating the catalog.

    Returns ``{slot: (provider, model, enabled)}``.
    """
    from vestry.config import get_settings

    settings = get_settings()

    def _pick(
        provider: ProviderId,
        model: str | None,
        *,
        fallback_provider: ProviderId,
        fallback_model: str,
    ) -> tuple[ProviderId, str]:
        candidate_model = (model or "").strip() or fallback_model
        if get_option(provider, candidate_model) is not None:
            return provider, candidate_model
        if get_option(fallback_provider, fallback_model) is not None:
            return fallback_provider, fallback_model
        return fallback_provider, fallback_model

    out: dict[ModelSlot, tuple[ProviderId, str, bool]] = {}
    for definition in SLOT_DEFINITIONS:
        if definition.slot is ModelSlot.TURN_OPENING:
            provider, model = _pick(
                settings.turn_opening_provider,
                settings.turn_opening_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = True
        elif definition.slot is ModelSlot.SKILL_DISCOVERY:
            provider, model = _pick(
                settings.skill_discovery_provider,
                getattr(settings, "skill_discovery_model", None),
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = bool(getattr(settings, "skill_discovery_enabled", False))
        elif definition.slot is ModelSlot.SESSION_TITLE:
            provider, model = _pick(
                settings.session_title_provider,
                settings.session_title_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = True
        elif definition.slot is ModelSlot.TRANSACTION_PARSE:
            # Settings slots are GLM-only; env model ids are interpreted as
            # GLM models and fall back to the catalog default when invalid.
            provider, model = _pick(
                "glm",
                settings.transaction_parse_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = True
        elif definition.slot is ModelSlot.ATTRIBUTION_EVALUATOR:
            provider, model = _pick(
                "glm",
                settings.attribution_evaluator_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = bool(settings.attribution_evaluator_enabled)
        elif definition.slot is ModelSlot.MEMORY_EXTRACTOR:
            provider, model = _pick(
                "glm",
                settings.extract_memories_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = bool(
                getattr(settings, "extract_memories_enabled", False)
                and getattr(settings, "use_curated_memory", False)
            )
        elif definition.slot is ModelSlot.CSV_IMPORT:
            provider, model = _pick(
                "glm",
                settings.glm_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = bool(settings.csv_import_ai_enabled)
        elif definition.slot is ModelSlot.SCOUT:
            provider, model = _pick(
                "glm",
                settings.glm_model,
                fallback_provider=definition.default_provider,
                fallback_model=definition.default_model,
            )
            enabled = True
        else:
            provider, model = (
                definition.default_provider,
                definition.default_model,
            )
            enabled = definition.default_enabled

        # Clamp to allowed keys; fall back to catalog default if env drifts.
        if option_key(provider, model) not in definition.allowed_keys:
            provider = definition.default_provider
            model = definition.default_model
        out[definition.slot] = (provider, model, enabled)
    return out
