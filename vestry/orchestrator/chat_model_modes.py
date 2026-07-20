from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vestry.orchestrator.langgraph.types import ProviderName

# Full Z.AI GLM 5.2 reasoning_effort ladder. Docs note server-side collapse
# (xhigh→max, medium/low→high, minimal/none→skip), but the API accepts all.
# reasoning_effort is only supported by GLM-5.2 and above — GLM-5.1 is
# thinking on/off only.
_GLM_REASONING_EFFORTS = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)
_GLM_REASONING_EFFORT_SET = frozenset(_GLM_REASONING_EFFORTS)


@dataclass(frozen=True, slots=True)
class ChatModelMode:
    id: str
    provider: ProviderName
    provider_model: str
    label: str
    thinking: bool
    # GLM-5.2 only. GLM-5.1 ignores this; when thinking is on and unset on
    # 5.2, the GLM client defaults to ``high``.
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
    # Canonical GLM-5.2 ladder: glm-5.2-effort-{none|…|max}
    *(
        _glm_mode(
            mode_id=f"glm-5.2-effort-{effort}",
            provider_model="glm-5.2",
            label="GLM 5.2",
            thinking=True,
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
    # Legacy aliases → GLM-5.2 (localStorage / older automation configs).
    _glm_mode(
        mode_id="glm",
        provider_model="glm-5.2",
        label="GLM 5.2",
        thinking=False,
        reasoning_effort="none",
    ),
    _glm_mode(
        mode_id="glm-thinking",
        provider_model="glm-5.2",
        label="GLM 5.2",
        thinking=True,
        reasoning_effort="high",
    ),
    _glm_mode(
        mode_id="glm-thinking-max",
        provider_model="glm-5.2",
        label="GLM 5.2",
        thinking=True,
        reasoning_effort="max",
    ),
    *(
        _glm_mode(
            mode_id=f"glm-effort-{effort}",
            provider_model="glm-5.2",
            label="GLM 5.2",
            thinking=True,
            reasoning_effort=effort,
        )
        for effort in _GLM_REASONING_EFFORTS
    ),
)


DEFAULT_CHAT_MODEL_MODE_ID = "glm-5.2-effort-high"


def chat_model_mode_ids() -> list[str]:
    return [mode.id for mode in CHAT_MODEL_MODES]


def resolve_chat_model_mode(mode_id: str | None) -> ChatModelMode:
    normalized = (mode_id or "").strip()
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


def expand_automation_provider_options(
    options: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Fill GLM thinking / reasoning_effort from ``options.mode`` when missing."""
    expanded = dict(options) if isinstance(options, Mapping) else {}
    if "thinking" in expanded:
        return expanded
    mode_id = expanded.get("mode")
    if not isinstance(mode_id, str):
        return expanded
    derived = provider_options_for_chat_model_mode(mode_id)
    if derived:
        expanded.update(derived)
    return expanded
