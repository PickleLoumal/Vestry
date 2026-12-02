"""Authoritative model-context metadata used by the runtime provider layer.

The catalog contains only limits published by the provider for the exact model
id. Unknown/private deployments intentionally return ``None`` instead of
inheriting a guessed capacity from a similarly named public model.
"""

from __future__ import annotations

from dataclasses import dataclass

from .openai_models import OPENAI_MODELS


@dataclass(frozen=True, slots=True)
class ProviderModelInfo:
    """Codex-compatible context-window metadata for one provider model."""

    context_window: int | None
    source_url: str
    max_context_window: int | None = None
    auto_compact_token_limit_override: int | None = None
    effective_context_window_percent: int = 95

    web_search_tool: str | None = None

    def __post_init__(self) -> None:
        for field_name in (
            "context_window",
            "max_context_window",
            "auto_compact_token_limit_override",
        ):
            value = getattr(self, field_name)
            if value is not None and (isinstance(value, bool) or value <= 0):
                raise ValueError(f"{field_name} must be a positive integer")
        if not 1 <= self.effective_context_window_percent <= 100:
            raise ValueError(
                "effective_context_window_percent must be between 1 and 100"
            )
        if not self.source_url.strip():
            raise ValueError("source_url must not be blank")

    def resolved_context_window(self) -> int | None:
        return self.context_window or self.max_context_window

    def effective_context_window(
        self, *, reserved_output_tokens: int = 0
    ) -> int | None:
        resolved = self.resolved_context_window()
        if resolved is None:
            return None
        # The estimation margin and the generation allowance share the same window.
        return min(
            resolved * self.effective_context_window_percent // 100,
            resolved - reserved_output_tokens,
        )

    def auto_compact_token_limit(self) -> int | None:
        resolved = self.resolved_context_window()
        context_limit = resolved * 9 // 10 if resolved is not None else None
        configured = self.auto_compact_token_limit_override
        if context_limit is None:
            return configured
        return context_limit if configured is None else min(configured, context_limit)


def _info(
    context_window: int, source_url: str, web_search_tool: str | None = None
) -> ProviderModelInfo:
    return ProviderModelInfo(
        context_window=context_window,
        source_url=source_url,
        web_search_tool=web_search_tool,
    )


_XAI_PRICING = "https://docs.x.ai/developers/pricing"
_GEMINI_35 = "https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash"
_GLM_52 = "https://docs.bigmodel.cn/cn/guide/models/text/glm-5.2"
_GLM_51 = "https://docs.z.ai/guides/llm/glm-5.1"
_GLM_47 = "https://docs.z.ai/guides/llm/glm-4.7"
_DEEPSEEK_V4 = "https://api-docs.deepseek.com/quick_start/pricing"
_QWEN_36_27B = "https://huggingface.co/Qwen/Qwen3.6-27B/blob/main/README.md"

_MODEL_INFO: dict[tuple[str, str], ProviderModelInfo] = {
    **{
        (provider, model.id): _info(
            model.context_window,
            f"https://developers.openai.com/api/docs/models/{model.id}",
            "web_search",
        )
        for provider in ("openai", "chatgpt")
        for model in OPENAI_MODELS
    },
    ("xai", "grok-4.3"): _info(1_000_000, _XAI_PRICING, "web_search"),
    ("xai", "grok-4.3-latest"): _info(1_000_000, _XAI_PRICING, "web_search"),
    ("xai", "grok-4.5"): _info(500_000, _XAI_PRICING, "web_search"),
    ("xai", "grok-4.5-latest"): _info(500_000, _XAI_PRICING, "web_search"),
    ("gemini", "gemini-3.5-flash"): _info(1_048_576, _GEMINI_35, "web_search"),
    ("gemini", "gemini-3-flash-preview"): _info(1_048_576, _GEMINI_35, "web_search"),
    ("glm", "glm-5.2"): _info(1_000_000, _GLM_52, "web_search"),
    ("glm", "glm-5.1"): _info(200_000, _GLM_51, "web_search"),
    ("glm", "glm-4.7"): _info(200_000, _GLM_47, "web_search"),
    ("glm", "glm-4.7-flash"): _info(200_000, _GLM_47, "web_search"),
    ("glm", "glm-4.7-flashx"): _info(200_000, _GLM_47, "web_search"),
    ("deepseek", "deepseek-v4-flash-vision-exp"): _info(1_000_000, _DEEPSEEK_V4),
    ("deepseek", "deepseek-flash"): _info(
        1_048_576,
        "https://api-docs.deepseek.com/api/list-models/",
        "deepseek_web_search",
    ),
    ("deepseek", "deepseek-v4-pro"): _info(1_000_000, _DEEPSEEK_V4, "web_search"),
    ("qwen", "qwen3.6-27b"): _info(262_144, _QWEN_36_27B),
}


def resolve_provider_model_info(
    *,
    provider: str,
    model: str,
) -> ProviderModelInfo | None:
    """Return exact published metadata; never infer from a model-name prefix."""

    return _MODEL_INFO.get((provider.strip().casefold(), model.strip().casefold()))


__all__ = ["ProviderModelInfo", "resolve_provider_model_info"]
