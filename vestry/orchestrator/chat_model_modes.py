from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.providers.openai_models import OPENAI_API_MODELS, OPENAI_MODELS

# GLM-5.2 has three effective product modes. The remaining API values are
# compatibility aliases: minimal→none, low/medium→high, xhigh→max.
_GLM_REASONING_EFFORTS = ("none", "high", "max")
_GLM_REASONING_EFFORT_SET = frozenset(_GLM_REASONING_EFFORTS)
_GLM_REASONING_EFFORT_ALIASES = {
    "none": "none",
    "minimal": "none",
    "low": "high",
    "medium": "high",
    "high": "high",
    "xhigh": "max",
    "max": "max",
}
# Responses uses none to disable thinking. /models lists thinking effort levels
# only; omitting none there does not mean non-thinking requests are unsupported.
_DEEPSEEK_REASONING_EFFORTS = ("low", "high", "max", "none")
_DEEPSEEK_REASONING_EFFORT_SET = frozenset(_DEEPSEEK_REASONING_EFFORTS)
_DEEPSEEK_FLASH_MODEL = "deepseek-v4-flash-vision-exp"


@dataclass(frozen=True, slots=True)
class ChatModelMode:
    id: str
    provider: ProviderName
    provider_model: str
    label: str
    thinking: bool
    # Provider-specific effort, normalized to the provider's canonical levels.
    reasoning_effort: str | None = None


def _glm_mode(
    *,
    mode_id: str,
    provider_model: str,
    label: str,
    thinking: bool,
    reasoning_effort: str | None = None,
) -> ChatModelMode:
    return ChatModelMode(
        id=mode_id,
        provider=ProviderName.GLM,
        provider_model=provider_model,
        label=label,
        thinking=thinking,
        reasoning_effort=reasoning_effort,
    )


def _deepseek_mode(
    *,
    mode_id: str,
    provider_model: str,
    label: str,
    reasoning_effort: str,
) -> ChatModelMode:
    return ChatModelMode(
        id=mode_id,
        provider=ProviderName.DEEPSEEK,
        provider_model=provider_model,
        label=label,
        thinking=reasoning_effort != "none",
        reasoning_effort=reasoning_effort,
    )


def _qwen_mode(
    *,
    mode_id: str,
    thinking: bool,
) -> ChatModelMode:
    return ChatModelMode(
        id=mode_id,
        provider=ProviderName.QWEN,
        provider_model="Qwen3.6-27B",
        label="Qwen 3.6 27B",
        thinking=thinking,
        reasoning_effort="high" if thinking else "none",
    )


CHAT_MODEL_MODES: tuple[ChatModelMode, ...] = (
    *(
        ChatModelMode(
            id=f"{provider.value}:{model.id}:effort:{effort}",
            provider=provider,
            provider_model=model.id,
            label=model.label,
            thinking=effort != "none",
            reasoning_effort=effort,
        )
        for provider in (ProviderName.OPENAI, ProviderName.CHATGPT)
        for model in (
            OPENAI_API_MODELS if provider is ProviderName.OPENAI else OPENAI_MODELS
        )
        for effort in model.efforts
    ),
    ChatModelMode(
        id="fast",
        provider=ProviderName.XAI,
        provider_model="grok-4.3-latest",
        label="Grok 4.3",
        thinking=False,
    ),
    ChatModelMode(
        id="reasoning",
        provider=ProviderName.XAI,
        provider_model="grok-4.3-latest",
        label="Grok 4.3",
        thinking=True,
    ),
    ChatModelMode(
        id="gemini",
        provider=ProviderName.GEMINI,
        provider_model="gemini-3.5-flash",
        label="Gemini 3.5 Flash",
        thinking=False,
    ),
    ChatModelMode(
        id="gemini-thinking",
        provider=ProviderName.GEMINI,
        provider_model="gemini-3.5-flash",
        label="Gemini 3.5 Flash",
        thinking=True,
    ),
    # Canonical GLM-5.2 product modes: off, balanced, and deep.
    *(
        _glm_mode(
            mode_id=f"glm-5.2-effort-{effort}",
            provider_model="glm-5.2",
            label="GLM 5.2",
            thinking=effort != "none",
            reasoning_effort=effort,
        )
        for effort in _GLM_REASONING_EFFORTS
    ),
    # GLM-5.1: thinking on/off only (no reasoning_effort).
    _glm_mode(
        mode_id="glm-5.1",
        provider_model="glm-5.1",
        label="GLM 5.1",
        thinking=False,
    ),
    _glm_mode(
        mode_id="glm-5.1-thinking",
        provider_model="glm-5.1",
        label="GLM 5.1",
        thinking=True,
    ),
    # Automation/settings-only fast profiles. They do not expose an effort
    # control and retain the prior non-thinking transport behaviour.
    _glm_mode(
        mode_id="glm-4.7-flash",
        provider_model="glm-4.7-flash",
        label="GLM 4.7 Flash",
        thinking=False,
    ),
    _glm_mode(
        mode_id="glm-4.7-flashx",
        provider_model="glm-4.7-flashx",
        label="GLM 4.7 FlashX",
        thinking=False,
    ),
    *(
        _deepseek_mode(
            mode_id=f"deepseek-flash-effort-{effort}",
            provider_model="deepseek-flash",
            label="DeepSeek V4.1 Flash",
            reasoning_effort=effort,
        )
        for effort in _DEEPSEEK_REASONING_EFFORTS
    ),
    *(
        _deepseek_mode(
            mode_id=f"{_DEEPSEEK_FLASH_MODEL}-effort-{effort}",
            provider_model=_DEEPSEEK_FLASH_MODEL,
            label="DeepSeek V4 Flash Vision",
            reasoning_effort=effort,
        )
        for effort in _DEEPSEEK_REASONING_EFFORTS
    ),
    _qwen_mode(mode_id="qwen3.6-27b", thinking=False),
    _qwen_mode(mode_id="qwen3.6-27b-thinking", thinking=True),
    *(
        _deepseek_mode(
            mode_id=f"deepseek-v4-pro-effort-{effort}",
            provider_model="deepseek-v4-pro",
            label="DeepSeek V4 Pro",
            reasoning_effort=effort,
        )
        for effort in _DEEPSEEK_REASONING_EFFORTS
    ),
)


DEFAULT_CHAT_MODEL_MODE_ID = "deepseek-flash-effort-high"

_LEGACY_CHAT_MODEL_MODE_IDS = {
    "glm": "glm-5.2-effort-none",
    "glm-thinking": "glm-5.2-effort-high",
    "glm-thinking-max": "glm-5.2-effort-max",
    **{
        f"glm-effort-{alias}": f"glm-5.2-effort-{effective}"
        for alias, effective in _GLM_REASONING_EFFORT_ALIASES.items()
    },
    **{
        f"glm-5.2-effort-{alias}": f"glm-5.2-effort-{effective}"
        for alias, effective in _GLM_REASONING_EFFORT_ALIASES.items()
    },
}


def chat_model_mode_ids() -> list[str]:
    return [mode.id for mode in CHAT_MODEL_MODES]


def _subscription_mode(mode_id: str) -> ChatModelMode | None:
    """Restore account-discovered modes without imposing the API product list.

    The subscription endpoint remains authoritative for account access. Mode
    parsing preserves provider identity even before discovery or after restart.
    """
    match = re.fullmatch(
        r"chatgpt:([^\s:]{1,200}):effort:(default|none|minimal|low|medium|high|xhigh|max|ultra)",
        mode_id,
    )
    if match is None:
        return None
    model, effort = match.groups()
    return ChatModelMode(
        id=mode_id,
        provider=ProviderName.CHATGPT,
        provider_model=model,
        label=model,
        thinking=effort != "none",
        reasoning_effort=None if effort == "default" else effort,
    )


def resolve_chat_model_mode(mode_id: str | None) -> ChatModelMode:
    raw = (mode_id or "").strip()
    normalized = _LEGACY_CHAT_MODEL_MODE_IDS.get(raw, raw)
    for mode in CHAT_MODEL_MODES:
        if mode.id == normalized:
            return mode
    if subscription := _subscription_mode(normalized):
        return subscription
    if raw.startswith(("deepseek-", "openai:", "chatgpt:")):
        raise ValueError(f"Unsupported chat model mode: {raw}")
    return resolve_chat_model_mode(DEFAULT_CHAT_MODEL_MODE_ID)


def resolve_chat_model_mode_strict(mode_id: object) -> ChatModelMode:
    """Resolve only a canonical persisted mode; never fall back across providers."""

    if not isinstance(mode_id, str) or not (normalized := mode_id.strip()):
        raise ValueError("Automation model mode is missing")
    for mode in CHAT_MODEL_MODES:
        if mode.id == normalized:
            return mode
    if subscription := _subscription_mode(normalized):
        return subscription
    raise ValueError(f"Unknown canonical Automation model mode: {normalized}")


def resolve_chat_turn_model(
    model: str | None,
    effort: str | None,
    *,
    provider: ProviderName | str | None = None,
) -> ChatModelMode:
    """Resolve Codex ``turn/start`` model + effort without profile-id overloading."""

    default = resolve_chat_model_mode(DEFAULT_CHAT_MODEL_MODE_ID)
    requested_model = (model or default.provider_model).strip()
    explicit_effort = effort.strip().lower() if isinstance(effort, str) else ""
    requested_effort = (
        (explicit_effort or default.reasoning_effort or "none").strip().lower()
    )
    requested_provider = (
        provider
        if isinstance(provider, ProviderName)
        else ProviderName(provider.strip())
        if isinstance(provider, str) and provider.strip()
        else None
    )
    if requested_provider is ProviderName.CHATGPT:
        return resolve_chat_model_mode_strict(
            f"chatgpt:{requested_model}:effort:{explicit_effort or 'default'}"
        )
    candidates = tuple(
        mode
        for mode in CHAT_MODEL_MODES
        if mode.provider_model == requested_model
        and (requested_provider is None or mode.provider is requested_provider)
    )
    if not explicit_effort and len(candidates) == 1:
        return candidates[0]
    if candidates and candidates[0].provider is ProviderName.GLM:
        requested_effort = (
            _normalize_glm_reasoning_effort(requested_effort) or requested_effort
        )
    for mode in candidates:
        effective_effort = mode.reasoning_effort or (
            "high" if mode.thinking else "none"
        )
        if effective_effort == requested_effort:
            return mode
    raise ValueError(
        "Unsupported chat model/effort combination: "
        f"{requested_model}/{requested_effort}"
    )


def coerce_chat_model_mode_id(value: object) -> str:
    return resolve_chat_model_mode(value if isinstance(value, str) else None).id


def provider_options_for_chat_model_mode(
    mode_id: str | None,
) -> dict[str, Any] | None:
    """Return provider-specific thinking options for a chat model mode id.

    Non-GLM/DeepSeek/Qwen modes return ``None`` (callers omit provider_options).
    GLM-5.1 never includes ``reasoning_effort`` (unsupported by the API).
    """
    mode = resolve_chat_model_mode(mode_id)
    return _provider_options_for_mode(mode)


def _provider_options_for_mode(mode: ChatModelMode) -> dict[str, Any] | None:
    if mode.provider in {ProviderName.OPENAI, ProviderName.CHATGPT}:
        return (
            {"reasoning_effort": mode.reasoning_effort}
            if mode.reasoning_effort is not None
            else {}
        )
    if mode.provider not in {
        ProviderName.GLM,
        ProviderName.DEEPSEEK,
        ProviderName.QWEN,
    }:
        return None
    if mode.provider is ProviderName.QWEN:
        return {
            "thinking": mode.thinking,
            "preserve_thinking": True,
            "temperature": 1.0 if mode.thinking else 0.7,
            "top_p": 0.95 if mode.thinking else 0.8,
            "top_k": 20,
            "min_p": 0.0,
            "presence_penalty": 0.0 if mode.thinking else 1.5,
            "repetition_penalty": 1.0,
        }
    if not mode.thinking:
        return {"thinking": False}
    if mode.provider is ProviderName.DEEPSEEK:
        effort = (
            mode.reasoning_effort
            if mode.reasoning_effort in _DEEPSEEK_REASONING_EFFORT_SET
            else "high"
        )
        return {"thinking": True, "reasoning_effort": effort}
    if mode.provider_model.startswith("glm-5.2"):
        effort = (
            mode.reasoning_effort
            if mode.reasoning_effort in _GLM_REASONING_EFFORT_SET
            else "high"
        )
        return {"thinking": True, "reasoning_effort": effort}
    # GLM-5.1 (and any other non-5.2 GLM): thinking only.
    return {"thinking": True}


def _normalize_glm_reasoning_effort(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return _GLM_REASONING_EFFORT_ALIASES.get(value.strip().lower())


def _resolve_automation_model_mode(
    *,
    provider: object,
    model: object,
    options: Mapping[str, Any] | None,
    require_mode: bool,
) -> ChatModelMode:
    raw_options = dict(options) if isinstance(options, Mapping) else {}
    if "mode" in raw_options:
        profile = resolve_chat_model_mode_strict(raw_options.get("mode"))
        if isinstance(provider, str) and provider.strip():
            try:
                requested_provider = ProviderName(provider.strip())
            except ValueError as exc:
                raise ValueError(
                    f"Unknown Automation provider: {provider.strip()}"
                ) from exc
            if profile.provider is not requested_provider:
                raise ValueError(
                    "Automation provider conflicts with canonical mode: "
                    f"{requested_provider.value}/{profile.id}"
                )
        elif isinstance(provider, ProviderName) and profile.provider is not provider:
            raise ValueError(
                "Automation provider conflicts with canonical mode: "
                f"{provider.value}/{profile.id}"
            )
        if (
            isinstance(model, str)
            and model.strip()
            and profile.provider_model != model.strip()
        ):
            raise ValueError(
                "Automation model conflicts with canonical mode: "
                f"{model.strip()}/{profile.id}"
            )
        return profile
    if require_mode:
        raise ValueError("Automation config is missing canonical options.mode")

    has_provider = isinstance(provider, ProviderName) or (
        isinstance(provider, str) and bool(provider.strip())
    )
    has_model = isinstance(model, str) and bool(model.strip())
    if has_provider != has_model:
        if has_model:
            requested_model = model.strip() if isinstance(model, str) else ""
            providers = {
                candidate.provider
                for candidate in CHAT_MODEL_MODES
                if candidate.provider_model == requested_model
            }
            if len(providers) != 1:
                raise ValueError(
                    "Automation model does not identify one provider: "
                    f"{requested_model}"
                )
            provider = next(iter(providers))
        else:
            try:
                requested_provider = (
                    provider
                    if isinstance(provider, ProviderName)
                    else ProviderName(provider.strip())
                    if isinstance(provider, str)
                    else None
                )
            except ValueError as exc:
                raise ValueError(f"Unknown Automation provider: {provider}") from exc
            models = {
                candidate.provider_model
                for candidate in CHAT_MODEL_MODES
                if candidate.provider is requested_provider
            }
            if len(models) != 1:
                provider_label = (
                    requested_provider.value
                    if isinstance(requested_provider, ProviderName)
                    else str(provider)
                )
                raise ValueError(
                    f"Automation provider does not identify one model: {provider_label}"
                )
            model = next(iter(models))

    raw_effort = raw_options.get("reasoning_effort")
    effort = raw_effort if isinstance(raw_effort, str) else None
    if effort is None and raw_options.get("thinking") is False:
        effort = "none"
    elif effort is None and raw_options.get("thinking") is True:
        effort = "high"
    return resolve_chat_turn_model(
        model if isinstance(model, str) else None,
        effort,
        provider=provider if isinstance(provider, (ProviderName, str)) else None,
    )


def normalize_automation_model_config(
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist one canonical provider/model/mode selection for an Automation."""

    normalized = dict(config)
    if (
        "provider" in normalized
        and normalized["provider"] is not None
        and not isinstance(normalized["provider"], (ProviderName, str))
    ):
        raise ValueError("Automation provider must be a string")
    if (
        "model" in normalized
        and normalized["model"] is not None
        and not isinstance(normalized["model"], str)
    ):
        raise ValueError("Automation model must be a string")
    raw_options = normalized.get("options")
    if "options" in normalized and not isinstance(raw_options, Mapping):
        raise ValueError("Automation options must be an object")
    options = dict(raw_options) if isinstance(raw_options, Mapping) else {}
    profile = _resolve_automation_model_mode(
        provider=normalized.get("provider"),
        model=normalized.get("model"),
        options=options,
        require_mode=False,
    )
    options.pop("thinking", None)
    options.pop("reasoning_effort", None)
    options["mode"] = profile.id
    normalized["provider"] = profile.provider.value
    normalized["model"] = profile.provider_model
    normalized["options"] = options
    return normalized


def expand_automation_provider_options(
    options: Mapping[str, Any] | None,
    *,
    provider: ProviderName | str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Resolve one authoritative automation mode into provider options.

    Dispatch accepts only the canonical mode persisted by the write boundary.
    """
    expanded = dict(options) if isinstance(options, Mapping) else {}
    profile = _resolve_automation_model_mode(
        provider=provider,
        model=model,
        options=expanded,
        require_mode=True,
    )
    expanded["mode"] = profile.id
    expanded.pop("thinking", None)
    expanded.pop("reasoning_effort", None)
    derived = _provider_options_for_mode(profile)
    if derived:
        expanded.update(derived)
    return expanded
