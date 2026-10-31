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

from vestry.runtime.providers.openai_models import OPENAI_API_MODELS, OPENAI_MODELS

ProviderId = Literal[
    "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt", "typesafe"
]

_DEEPSEEK_FLASH_MODEL = "deepseek-flash"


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
    GENUI = "genui"
    SESSION_TITLE = "session_title"
    CHAT_SUGGESTIONS = "chat_suggestions"
    SUGGESTION_FACTS = "suggestion_facts"
    ATTRIBUTION_EVALUATOR = "attribution_evaluator"
    MEMORY_EXTRACTION = "memory_extraction"
    MEMORY_CONSOLIDATION = "memory_consolidation"
    CSV_IMPORT = "csv_import"
    CSV_REVIEW_RESOLUTION = "csv_review_resolution"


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

    default_mode: str | None = None
    """Canonical chat-model mode id (effort) when the actor has no override."""

    user_configurable: bool = True
    """Whether this internal slot is exposed through user model preferences."""


@dataclass(frozen=True, slots=True)
class SlotSettingsDefault:
    """Effective non-actor binding plus its provenance."""

    provider: ProviderId
    model: str
    enabled: bool
    source: Literal["settings", "catalog"]


DEFAULT_VISION_MODEL = ModelOption(
    "deepseek", _DEEPSEEK_FLASH_MODEL, "DeepSeek V4.1 Flash"
)
DEFAULT_VISION_MODE = f"{_DEEPSEEK_FLASH_MODEL}-effort-low"

# Curated product options. Keep this list intentional — not every upstream
# model id belongs in the settings UI.
MODEL_OPTIONS: tuple[ModelOption, ...] = (
    *(
        ModelOption(provider, model.id, f"{model.label} ({label})")
        for provider, label in (("openai", "API key"), ("chatgpt", "ChatGPT"))
        for model in (OPENAI_API_MODELS if provider == "openai" else OPENAI_MODELS)
    ),
    ModelOption("typesafe", "jev-1.13.0", "TypeSafe Jev 1.13"),
    DEFAULT_VISION_MODEL,
    ModelOption("deepseek", "deepseek-v4-pro", "DeepSeek V4 Pro"),
)

_OPTION_BY_KEY: dict[str, ModelOption] = {
    option.key: option for option in MODEL_OPTIONS
}


def option_key(provider: str, model: str) -> str:
    return f"{provider}:{model}"


def get_option(provider: str, model: str) -> ModelOption | None:
    option = _OPTION_BY_KEY.get(option_key(provider, model))
    if option is None and provider == "chatgpt" and model:
        return ModelOption("chatgpt", model, model)
    return option


def model_allowed_for_slot(
    definition: SlotDefinition, provider: str, model: str
) -> bool:
    if provider == "chatgpt":
        return bool(model) and any(
            key.startswith("chatgpt:") for key in definition.allowed_keys
        )
    return option_key(provider, model) in definition.allowed_keys


def _keys_for(*options: ModelOption) -> frozenset[str]:
    return frozenset(option.key for option in options)


# Settings UI: DeepSeek models shared with Chat and Automations.
_SETTINGS_MODEL_KEYS = _keys_for(
    *(option for option in MODEL_OPTIONS if option.provider in {"openai", "chatgpt"}),
    DEFAULT_VISION_MODEL,
    ModelOption("deepseek", "deepseek-v4-pro", "DeepSeek V4 Pro"),
)


def _build_slot_definitions() -> tuple[SlotDefinition, ...]:
    """Build slot defaults. Env settings are applied in ``defaults_from_settings``."""

    return (
        SlotDefinition(
            slot=ModelSlot.SUGGESTION_FACTS,
            group="Chat",
            title="Suggestion fact combinations",
            description="Jev selects ledger facts to explore together.",
            default_provider="typesafe",
            default_model="jev-1.13.0",
            allowed_keys=frozenset({"typesafe:jev-1.13.0"}),
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.CHAT_SUGGESTIONS,
            group="Chat",
            title="Suggested prompts",
            description=(
                "Researches timely questions from your finances and conversations "
                "in the background while Vestry is running."
            ),
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            default_mode=DEFAULT_VISION_MODE,
            has_enable_flag=True,
        ),
        # Chat turn model is owned by ChatInput — not a settings slot.
        SlotDefinition(
            slot=ModelSlot.TURN_OPENING,
            group="Chat",
            title="Opening turn policy",
            description=(
                "Classifies direct versus agentic opening text routing without "
                "changing the selected chat model profile."
            ),
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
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
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=True,
            default_mode=DEFAULT_VISION_MODE,
        ),
        SlotDefinition(
            slot=ModelSlot.SESSION_TITLE,
            group="Chat",
            title="Session titles",
            description="Names new chat sessions from the first exchange.",
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            default_mode=DEFAULT_VISION_MODE,
        ),
        SlotDefinition(
            slot=ModelSlot.ATTRIBUTION_EVALUATOR,
            group="Chat",
            title="Attribution evaluation",
            description=(
                "Evaluates finalized claim-to-evidence support asynchronously."
            ),
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=False,
            default_mode=f"{_DEEPSEEK_FLASH_MODEL}-effort-high",
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.MEMORY_EXTRACTION,
            group="Chat",
            title="Memory extraction",
            description="Codex Memory V2 extraction.",
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.MEMORY_CONSOLIDATION,
            group="Chat",
            title="Memory consolidation",
            description="Codex Memory V2 consolidation.",
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            default_mode=f"{_DEEPSEEK_FLASH_MODEL}-effort-high",
            allowed_keys=_SETTINGS_MODEL_KEYS,
            user_configurable=False,
        ),
        SlotDefinition(
            slot=ModelSlot.TRANSACTION_PARSE,
            group="Transactions",
            title="Transaction parse",
            description="Turns text or screenshots into an editable transaction draft.",
            default_provider=DEFAULT_VISION_MODEL.provider,
            default_model=DEFAULT_VISION_MODEL.model,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            default_mode=DEFAULT_VISION_MODE,
        ),
        SlotDefinition(
            slot=ModelSlot.TRANSACTION_DEFAULTS,
            group="Transactions",
            title="Quick suggestions",
            description=(
                "Suggests account, category, and tags while you edit a transaction."
            ),
            default_provider="typesafe",
            default_model="jev-1.13.0",
            allowed_keys=frozenset({"typesafe:jev-1.13.0"}),
        ),
        SlotDefinition(
            slot=ModelSlot.GENUI,
            group="Chat",
            title="Generative UI",
            description="Selects evidence-backed charts, data and layout with Jev.",
            default_provider="typesafe",
            default_model="jev-1.13.0",
            allowed_keys=frozenset({"typesafe:jev-1.13.0"}),
            has_enable_flag=True,
            default_enabled=False,
        ),
        SlotDefinition(
            slot=ModelSlot.CSV_REVIEW_RESOLUTION,
            group="Imports",
            title="Intelligence Resolve",
            description=(
                "Resolves selected CSV review items with evidence-backed Jev choices."
            ),
            default_provider="typesafe",
            default_model="jev-1.13.0",
            allowed_keys=frozenset({"typesafe:jev-1.13.0"}),
            has_enable_flag=True,
            default_enabled=True,
        ),
        SlotDefinition(
            slot=ModelSlot.CSV_IMPORT,
            group="Imports",
            title="CSV import analysis",
            description=(
                "Maps columns and classifies uncertain rows when AI is enabled "
                "for an upload."
            ),
            default_provider="deepseek",
            default_model=_DEEPSEEK_FLASH_MODEL,
            allowed_keys=_SETTINGS_MODEL_KEYS,
            has_enable_flag=True,
            default_enabled=True,
            default_mode=DEFAULT_VISION_MODE,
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


def defaults_from_settings(
    *,
    slot: ModelSlot | None = None,
) -> dict[ModelSlot, SlotSettingsDefault]:
    """Resolve explicit env/settings values over product catalog defaults.

    A field's class default is not an environment override. This distinction
    lets the API report ``catalog`` until a deployment actually configures the
    slot, while preserving legacy ``TRANSACTION_PARSE_MODEL`` and ``GLM_MODEL``
    behavior.
    """
    from vestry.config import get_settings

    settings = get_settings()
    explicit_fields = settings.model_fields_set

    def _is_explicit(*field_names: str) -> bool:
        return any(field_name in explicit_fields for field_name in field_names)

    def _inferred_provider(
        model: str | None,
        *,
        allowed_keys: frozenset[str],
    ) -> ProviderId | None:
        candidate = (model or "").strip()
        if not candidate:
            return None
        providers = {
            option.provider
            for option in MODEL_OPTIONS
            if option.model == candidate and option.key in allowed_keys
        }
        if len(providers) != 1:
            return None
        return next(iter(providers))

    def _provider_default(provider: ProviderId) -> str:
        values = {
            "openai": settings.openai_model,
            "chatgpt": settings.openai_model,
            "xai": settings.xai_reasoning_model,
            "gemini": settings.gemini_model,
            "glm": settings.glm_model,
            "deepseek": settings.deepseek_model,
            "qwen": settings.qwen_model,
        }
        return values[provider]

    def _pick(
        provider: ProviderId | None,
        model: str | None,
        *,
        definition: SlotDefinition,
        configured: bool,
        provider_explicit: bool = False,
        model_explicit: bool = False,
    ) -> tuple[ProviderId, str, Literal["settings", "catalog"]]:
        if not configured or not (provider_explicit or model_explicit):
            return (
                definition.default_provider,
                definition.default_model,
                "catalog",
            )

        candidate_model = (model or "").strip()
        candidate_provider = provider
        if candidate_model in {
            "deepseek-v4-flash",
            "deepseek-v4-flash-vision-exp",
        } and (not provider_explicit or provider == "deepseek"):
            return "deepseek", _DEEPSEEK_FLASH_MODEL, "settings"
        # Retired provider settings no longer require keys hidden by the product.
        if (provider_explicit and provider in {"xai", "gemini", "glm", "qwen"}) or (
            model_explicit
            and not provider_explicit
            and candidate_model.lower().startswith(("glm-", "qwen", "grok-", "gemini-"))
        ):
            return definition.default_provider, definition.default_model, "catalog"
        if model_explicit and not provider_explicit:
            candidate_provider = _inferred_provider(
                candidate_model,
                allowed_keys=definition.allowed_keys,
            )
        elif (
            provider_explicit and not model_explicit and candidate_provider is not None
        ):
            candidate_model = _provider_default(candidate_provider)

        # Preserve the configured choice. The resolver validates the effective
        # binding after actor overrides, rather than silently replacing it here.
        return (
            candidate_provider or provider or definition.default_provider,
            candidate_model,
            "settings",
        )

    out: dict[ModelSlot, SlotSettingsDefault] = {}
    for definition in SLOT_DEFINITIONS:
        if slot is not None and definition.slot is not slot:
            continue
        if definition.slot is ModelSlot.TURN_OPENING:
            provider_explicit = _is_explicit("turn_opening_provider")
            model_explicit = _is_explicit("turn_opening_model")
            provider, model, source = _pick(
                settings.turn_opening_provider,
                settings.turn_opening_model,
                definition=definition,
                configured=provider_explicit or model_explicit,
                provider_explicit=provider_explicit,
                model_explicit=model_explicit,
            )
            enabled = True
        elif definition.slot is ModelSlot.SKILL_DISCOVERY:
            provider_explicit = _is_explicit("skill_discovery_provider")
            model_explicit = _is_explicit("skill_discovery_model")
            provider, model, source = _pick(
                settings.skill_discovery_provider,
                getattr(settings, "skill_discovery_model", None),
                definition=definition,
                configured=(
                    provider_explicit
                    or model_explicit
                    or _is_explicit("skill_discovery_enabled")
                ),
                provider_explicit=provider_explicit,
                model_explicit=model_explicit,
            )
            enabled = bool(getattr(settings, "skill_discovery_enabled", False))
        elif definition.slot in {
            ModelSlot.MEMORY_EXTRACTION,
            ModelSlot.MEMORY_CONSOLIDATION,
        }:
            selected_model = (
                settings.memories.extract_model
                if definition.slot is ModelSlot.MEMORY_EXTRACTION
                else settings.memories.consolidation_model
            )
            provider, model, source = _pick(
                None,
                selected_model,
                definition=definition,
                configured=selected_model is not None,
                model_explicit=selected_model is not None,
            )
            enabled = True
        elif definition.slot is ModelSlot.SESSION_TITLE:
            provider_explicit = _is_explicit("session_title_provider")
            model_explicit = _is_explicit("session_title_model")
            provider, model, source = _pick(
                settings.session_title_provider,
                settings.session_title_model,
                definition=definition,
                configured=provider_explicit or model_explicit,
                provider_explicit=provider_explicit,
                model_explicit=model_explicit,
            )
            enabled = True
        elif definition.slot is ModelSlot.TRANSACTION_PARSE:
            provider_explicit = _is_explicit("transaction_parse_provider")
            model_explicit = _is_explicit("transaction_parse_model")
            provider, model, source = _pick(
                settings.transaction_parse_provider,
                settings.transaction_parse_model,
                definition=definition,
                configured=provider_explicit or model_explicit,
                provider_explicit=provider_explicit,
                model_explicit=model_explicit,
            )
            enabled = True
        elif definition.slot is ModelSlot.ATTRIBUTION_EVALUATOR:
            model_explicit = _is_explicit("attribution_evaluator_model")
            provider, model, source = _pick(
                None,
                settings.attribution_evaluator_model,
                definition=definition,
                configured=model_explicit,
                model_explicit=model_explicit,
            )
            enabled = bool(settings.attribution_evaluator_enabled)
            if not model_explicit and _is_explicit("attribution_evaluator_enabled"):
                source = "settings"
        elif definition.slot is ModelSlot.CSV_IMPORT:
            provider_explicit = _is_explicit("csv_import_provider")
            model_explicit = _is_explicit("csv_import_model")
            dedicated = provider_explicit or model_explicit
            legacy_glm = not dedicated and _is_explicit("glm_model")
            provider, model, source = _pick(
                settings.csv_import_provider if dedicated else "glm",
                settings.csv_import_model if dedicated else settings.glm_model,
                definition=definition,
                configured=dedicated or legacy_glm,
                provider_explicit=provider_explicit or legacy_glm,
                model_explicit=model_explicit or legacy_glm,
            )
            enabled = bool(settings.csv_import_ai_enabled)
            if (
                not dedicated
                and not legacy_glm
                and _is_explicit("csv_import_ai_enabled")
            ):
                source = "settings"
        else:
            provider, model = (
                definition.default_provider,
                definition.default_model,
            )
            enabled = definition.default_enabled
            source = "catalog"

        out[definition.slot] = SlotSettingsDefault(
            provider=provider,
            model=model,
            enabled=enabled,
            source=source,
        )
    return out
