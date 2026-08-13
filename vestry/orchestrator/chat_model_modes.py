from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.runtime.providers.contracts import ProviderName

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
# DeepSeek V4's stable API exposes low/high/max. The provider accepts the
# compatibility spellings medium/xhigh as high.
_DEEPSEEK_REASONING_EFFORTS = ("none", "low", "high", "max")
_DEEPSEEK_REASONING_EFFORT_SET = frozenset(_DEEPSEEK_REASONING_EFFORTS)
_DEEPSEEK_REASONING_EFFORT_ALIASES = {
    "none": "none",
    "low": "low",
    "medium": "high",
    "high": "high",
    "xhigh": "high",
    "max": "max",
}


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
            mode_id=f"deepseek-v4-flash-effort-{effort}",
            provider_model="deepseek-v4-flash",
            label="DeepSeek V4 Flash",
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


DEFAULT_CHAT_MODEL_MODE_ID = "glm-5.2-effort-high"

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
    **{
        f"{model}-effort-{alias}": f"{model}-effort-{effective}"
        for model in ("deepseek-v4-flash", "deepseek-v4-pro")
        for alias, effective in _DEEPSEEK_REASONING_EFFORT_ALIASES.items()
    },
}


def chat_model_mode_ids() -> list[str]:
    return [mode.id for mode in CHAT_MODEL_MODES]


def resolve_chat_model_mode(mode_id: str | None) -> ChatModelMode:
    raw = (mode_id or "").strip()
    normalized = _LEGACY_CHAT_MODEL_MODE_IDS.get(raw, raw)
    for mode in CHAT_MODEL_MODES:
        if mode.id == normalized:
            return mode
    return resolve_chat_model_mode(DEFAULT_CHAT_MODEL_MODE_ID)


def resolve_chat_turn_model(
    model: str | None,
    effort: str | None,
) -> ChatModelMode:
    """Resolve Codex ``turn/start`` model + effort without profile-id overloading."""

    default = resolve_chat_model_mode(DEFAULT_CHAT_MODEL_MODE_ID)
    requested_model = (model or default.provider_model).strip()
    requested_effort = (effort or default.reasoning_effort or "none").strip().lower()
    candidates = tuple(
        mode for mode in CHAT_MODEL_MODES if mode.provider_model == requested_model
    )
    if candidates and candidates[0].provider is ProviderName.DEEPSEEK:
        requested_effort = _DEEPSEEK_REASONING_EFFORT_ALIASES.get(
            requested_effort,
            requested_effort,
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


def expand_automation_provider_options(
    options: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Resolve one authoritative automation mode into provider options.

    Stored configurations without ``mode`` retain the legacy explicit-option
    fallback. Once a mode exists, stale duplicated thinking fields cannot
    override the selected profile.
    """
    expanded = dict(options) if isinstance(options, Mapping) else {}
    mode_id = expanded.get("mode")
    if isinstance(mode_id, str):
        profile = resolve_chat_model_mode(mode_id)
        expanded["mode"] = profile.id
        expanded.pop("thinking", None)
        expanded.pop("reasoning_effort", None)
        derived = provider_options_for_chat_model_mode(profile.id)
        if derived:
            expanded.update(derived)
        return expanded

    if "thinking" in expanded:
        if expanded.get("thinking") is False:
            expanded.pop("reasoning_effort", None)
            return expanded
        effort = _normalize_glm_reasoning_effort(expanded.get("reasoning_effort"))
        if effort == "none":
            expanded["thinking"] = False
            expanded.pop("reasoning_effort", None)
        elif effort is not None:
            expanded["reasoning_effort"] = effort
        return expanded
    return expanded
