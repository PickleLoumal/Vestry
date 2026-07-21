from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.orchestrator.langgraph.types import ProviderName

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


@dataclass(frozen=True, slots=True)
class ChatModelMode:
    id: str
    provider: ProviderName
    provider_model: str
    label: str
    thinking: bool
    # GLM-5.2 only. Values are normalized to none/high/max at resolution time.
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


def coerce_chat_model_mode_id(value: object) -> str:
    return resolve_chat_model_mode(value if isinstance(value, str) else None).id


def provider_options_for_chat_model_mode(
    mode_id: str | None,
) -> dict[str, Any] | None:
    """Return GLM ``provider_options`` for a chat model mode id.

    Non-GLM modes return ``None`` (callers omit provider_options).
    GLM-5.1 never includes ``reasoning_effort`` (unsupported by the API).
    """
    mode = resolve_chat_model_mode(mode_id)
    if mode.provider is not ProviderName.GLM:
        return None
    if not mode.thinking:
        return {"thinking": False}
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
        effort = _normalize_glm_reasoning_effort(
            expanded.get("reasoning_effort")
        )
        if effort == "none":
            expanded["thinking"] = False
            expanded.pop("reasoning_effort", None)
        elif effort is not None:
            expanded["reasoning_effort"] = effort
        return expanded
    return expanded
