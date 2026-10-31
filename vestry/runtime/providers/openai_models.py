"""Published OpenAI model metadata; account availability is checked separately.

Sources: https://developers.openai.com/api/docs/models (2026-10-30).
Each GPT-6 / 6.1 model page confirms its exact effort levels and token limits.
OAuth catalogs are account-specific and never inferred from API-key availability.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OpenAIModel:
    id: str
    label: str
    efforts: tuple[str, ...]
    context_window: int = 1_050_000
    max_output_tokens: int = 128_000


_REASONING = ("low", "medium", "high", "xhigh", "max")
OPENAI_MODELS = (
    OpenAIModel("gpt-6.1-sol", "GPT-6.1 Sol", _REASONING),
    OpenAIModel("gpt-6.1-terra", "GPT-6.1 Terra", ("none", *_REASONING)),
    OpenAIModel("gpt-6-astra", "GPT-6 Astra", _REASONING),
    OpenAIModel("gpt-6-sol", "GPT-6 Sol", ("none", *_REASONING)),
    OpenAIModel("gpt-6-luna", "GPT-6 Luna", ("none", *_REASONING)),
)
# Product restriction applies to API-key access, independently of subscriptions.
OPENAI_API_MODELS = tuple(
    model for model in OPENAI_MODELS if model.id in {"gpt-6.1-sol", "gpt-6.1-terra"}
)
OPENAI_DEFAULT_MODEL = "gpt-6.1-sol"


def openai_model(model: str) -> OpenAIModel | None:
    return next((entry for entry in OPENAI_MODELS if entry.id == model), None)
