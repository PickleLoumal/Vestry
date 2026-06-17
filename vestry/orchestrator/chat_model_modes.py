from __future__ import annotations

from dataclasses import dataclass

from vestry.orchestrator.langgraph.types import ProviderName


@dataclass(frozen=True, slots=True)
class ChatModelMode:
    id: str
    provider: ProviderName
    provider_model: str
    label: str
    thinking: bool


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
    ChatModelMode(
        id="glm",
        provider=ProviderName.GLM,
        provider_model="glm-5.2",
        label="GLM 5.2",
        thinking=False,
    ),
    ChatModelMode(
        id="glm-thinking",
        provider=ProviderName.GLM,
        provider_model="glm-5.2",
        label="GLM 5.2",
        thinking=True,
    ),
)


DEFAULT_CHAT_MODEL_MODE_ID = "reasoning"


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
