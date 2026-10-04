"""Provider-aware token pricing for durable AI usage accounting."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

USD_TICKS_PER_DOLLAR = 10_000_000_000
_USD_TICKS_PER_TOKEN_AT_ONE_DOLLAR_PER_MILLION = Decimal("10000")
GLM_PRICING_VERSION = "zai-on-demand-2026-07-18"
VOYAGE_PRICING_VERSION = "voyage-finance-2-2026-07-23"
DEEPSEEK_PRICING_VERSION = "deepseek-v4-usd-2026-07-25"
DEEPSEEK_V41_PRICING_VERSION = "deepseek-v4.1-peak-estimate-2026-09-10"
VOYAGE_FINANCE_2_PER_MILLION_USD = Decimal("0.12")


@dataclass(frozen=True, slots=True)
class AiPricingTier:
    input_per_million_usd: Decimal
    cached_input_per_million_usd: Decimal
    output_per_million_usd: Decimal
    reasoning_is_separate_output: bool = False
    long_context_threshold_tokens: int | None = None
    long_input_per_million_usd: Decimal | None = None
    long_cached_input_per_million_usd: Decimal | None = None
    long_output_per_million_usd: Decimal | None = None

    def rates_for_input(self, input_tokens: int) -> tuple[Decimal, Decimal, Decimal]:
        if (
            self.long_context_threshold_tokens is not None
            and input_tokens > self.long_context_threshold_tokens
            and self.long_input_per_million_usd is not None
            and self.long_cached_input_per_million_usd is not None
            and self.long_output_per_million_usd is not None
        ):
            return (
                self.long_input_per_million_usd,
                self.long_cached_input_per_million_usd,
                self.long_output_per_million_usd,
            )
        return (
            self.input_per_million_usd,
            self.cached_input_per_million_usd,
            self.output_per_million_usd,
        )


def _usd(value: str) -> Decimal:
    return Decimal(value)


# Published on-demand rates in USD per million tokens, verified 2026-07-18.
# Sources:
# - https://docs.z.ai/guides/overview/pricing
# - https://docs.x.ai/developers/pricing
# - https://ai.google.dev/gemini-api/docs/pricing
_GLM_52 = AiPricingTier(_usd("1.4"), _usd("0.26"), _usd("4.4"))
_GLM_47_FLASH = AiPricingTier(_usd("0"), _usd("0"), _usd("0"))
_GLM_47_FLASHX = AiPricingTier(_usd("0.07"), _usd("0.01"), _usd("0.4"))
_DEEPSEEK_V4_FLASH = AiPricingTier(_usd("0.14"), _usd("0.0028"), _usd("0.28"))
_DEEPSEEK_V4_PRO = AiPricingTier(_usd("0.435"), _usd("0.003625"), _usd("0.87"))
# Published peak tariff; usage records label this as an estimate. Actual provider
# costs (including off-peak discounts) take precedence in ai_usage._resolve_cost.
# https://api-docs.deepseek.com/quick_start/pricing/ (verified 2026-10-03)
_DEEPSEEK_V41_FLASH = AiPricingTier(_usd("0.30"), _usd("0.006"), _usd("1.20"))
_GEMINI_35_FLASH = AiPricingTier(
    _usd("1.5"),
    _usd("0.15"),
    _usd("9"),
    reasoning_is_separate_output=True,
)
_GEMINI_3_FLASH = AiPricingTier(
    _usd("0.5"),
    _usd("0.05"),
    _usd("3"),
    reasoning_is_separate_output=True,
)
_GROK_43 = AiPricingTier(
    _usd("1.25"),
    _usd("0.20"),
    _usd("2.50"),
    long_context_threshold_tokens=200_000,
    long_input_per_million_usd=_usd("2.50"),
    long_cached_input_per_million_usd=_usd("0.40"),
    long_output_per_million_usd=_usd("5.00"),
)
_GROK_45 = AiPricingTier(
    _usd("2.00"),
    _usd("0.50"),
    _usd("6.00"),
    long_context_threshold_tokens=200_000,
    long_input_per_million_usd=_usd("4.00"),
    long_cached_input_per_million_usd=_usd("1.00"),
    long_output_per_million_usd=_usd("12.00"),
)

_PRICING_BY_MODEL: dict[tuple[str, str], AiPricingTier] = {
    # https://docs.typesafe.ai/models, verified 2026-09-20; outputs are free.
    ("typesafe", "jev-1.13.0"): AiPricingTier(_usd("0.042"), _usd("0.042"), _usd("0")),
    ("glm", "glm-5.2"): _GLM_52,
    ("glm", "glm-5.1"): _GLM_52,
    ("glm", "glm-4.7-flash"): _GLM_47_FLASH,
    ("glm", "glm-4.7-flashx"): _GLM_47_FLASHX,
    ("deepseek", "deepseek-v4-flash-vision-exp"): _DEEPSEEK_V4_FLASH,
    ("deepseek", "deepseek-flash"): _DEEPSEEK_V41_FLASH,
    ("deepseek", "deepseek-v4-pro"): _DEEPSEEK_V4_PRO,
    ("gemini", "gemini-3.5-flash"): _GEMINI_35_FLASH,
    ("gemini", "gemini-3-flash-preview"): _GEMINI_3_FLASH,
    ("xai", "grok-4.3"): _GROK_43,
    ("xai", "grok-4.3-latest"): _GROK_43,
    # Since 2026-05-15, xAI redirects this retired slug to Grok 4.3.
    ("xai", "grok-4-1-fast-reasoning"): _GROK_43,
    ("xai", "grok-4-1-fast-reasoning-latest"): _GROK_43,
    ("xai", "grok-4.5"): _GROK_45,
    ("xai", "grok-4.5-latest"): _GROK_45,
}

_TELEMETRY_MODEL_DIMENSIONS = frozenset(
    (*_PRICING_BY_MODEL.keys(), ("voyage", "voyage-finance-2"))
)


def safe_ai_telemetry_dimensions(*, provider: str, model: str) -> tuple[str, str]:
    """Return bounded provider/model dimensions from the canonical rate card."""

    candidate = (provider.strip().lower(), model.strip().lower())
    return candidate if candidate in _TELEMETRY_MODEL_DIMENSIONS else ("other", "other")


def estimate_ai_cost_usd_ticks(
    *,
    provider: str,
    model: str,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
) -> int | None:
    """Estimate request cost from the pinned provider rate card."""

    tier = _PRICING_BY_MODEL.get((provider.strip().lower(), model.strip().lower()))
    if tier is None:
        return None

    safe_input = max(0, input_tokens)
    safe_cached = min(max(0, cached_input_tokens), safe_input)
    safe_output = max(0, output_tokens)
    safe_reasoning = max(0, reasoning_tokens)
    input_rate, cached_rate, output_rate = tier.rates_for_input(safe_input)
    billable_output = safe_output + (
        safe_reasoning if tier.reasoning_is_separate_output else 0
    )
    ticks = (
        Decimal(safe_input - safe_cached) * input_rate
        + Decimal(safe_cached) * cached_rate
        + Decimal(billable_output) * output_rate
    ) * _USD_TICKS_PER_TOKEN_AT_ONE_DOLLAR_PER_MILLION
    return int(ticks.to_integral_value(rounding=ROUND_HALF_UP))


def estimate_voyage_embedding_cost_usd_ticks(
    *,
    model: str,
    total_tokens: int,
) -> int | None:
    """Estimate Voyage embedding gross cost before account-level promotions."""

    if model.strip().lower() != "voyage-finance-2":
        return None
    ticks = (
        Decimal(max(0, total_tokens))
        * VOYAGE_FINANCE_2_PER_MILLION_USD
        * _USD_TICKS_PER_TOKEN_AT_ONE_DOLLAR_PER_MILLION
    )
    return int(ticks.to_integral_value(rounding=ROUND_HALF_UP))


def provider_pricing_version(*, provider: str, model: str) -> str | None:
    provider_id = provider.strip().lower()
    model_id = model.strip().lower()
    if provider_id == "deepseek" and model_id == "deepseek-flash":
        return DEEPSEEK_V41_PRICING_VERSION
    if provider_id == "glm" and (provider_id, model_id) in _PRICING_BY_MODEL:
        return GLM_PRICING_VERSION
    if (
        provider_id == "deepseek"
        and (
            provider_id,
            model_id,
        )
        in _PRICING_BY_MODEL
    ):
        return DEEPSEEK_PRICING_VERSION
    if provider_id == "voyage" and model_id == "voyage-finance-2":
        return VOYAGE_PRICING_VERSION
    return None
