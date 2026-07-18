"""Durable, privacy-safe accounting for successful AI provider requests."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy import text

from vestry.infrastructure.ai_pricing import estimate_ai_cost_usd_ticks
from vestry.ledger.db import session_scope
from vestry.ledger.tenancy import get_ledger_owner_user_id, ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)

AiUsageRange = Literal["7d", "30d", "90d", "all"]

AI_USAGE_SCENARIOS = frozenset(
    {
        "chat",
        "skill_discovery",
        "transaction_suggestions",
        "transaction_parse",
        "session_title",
        "context_compaction",
        "ai_critic",
        "memory_extractor",
        "csv_import",
        "scout",
        "onboarding",
        "automations",
        "other",
    }
)


@dataclass(frozen=True, slots=True)
class AiUsageContext:
    user_id: str | None = None
    scenario: str | None = None
    run_id: str | None = None
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedAiUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0


_usage_context: ContextVar[AiUsageContext | None] = ContextVar(
    "vestry_ai_usage_context",
    default=None,
)


def _positive_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _optional_nonnegative_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def normalize_ai_usage(raw: object) -> NormalizedAiUsage:
    """Normalize xAI Responses, Z.AI, Gemini, and xai-sdk usage shapes."""

    usage = _mapping(raw)
    input_details = _mapping(
        usage.get("input_tokens_details") or usage.get("prompt_tokens_details")
    )
    output_details = _mapping(
        usage.get("output_tokens_details") or usage.get("completion_tokens_details")
    )
    input_tokens = _positive_int(
        usage.get("input_tokens")
        or usage.get("prompt_tokens")
        or usage.get("promptTokenCount")
    )
    cached_input_tokens = _positive_int(
        usage.get("cached_input_tokens")
        or usage.get("cached_tokens")
        or usage.get("cached_prompt_text_tokens")
        or usage.get("cachedContentTokenCount")
        or input_details.get("cached_tokens")
    )
    output_tokens = _positive_int(
        usage.get("output_tokens")
        or usage.get("completion_tokens")
        or usage.get("candidatesTokenCount")
    )
    reasoning_tokens = _positive_int(
        usage.get("reasoning_tokens")
        or usage.get("thoughtsTokenCount")
        or output_details.get("reasoning_tokens")
    )
    return NormalizedAiUsage(
        input_tokens=input_tokens,
        cached_input_tokens=min(cached_input_tokens, input_tokens)
        if input_tokens
        else cached_input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
    )


def normalized_usage_dict(raw: object) -> dict[str, int]:
    usage = normalize_ai_usage(raw)
    return {
        "input_tokens": usage.input_tokens,
        "cached_input_tokens": usage.cached_input_tokens,
        "output_tokens": usage.output_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
    }


def _resolve_total_tokens(
    *,
    provider: str,
    raw_usage: Mapping[str, Any],
    normalized: NormalizedAiUsage,
) -> int:
    explicit = _optional_nonnegative_int(
        raw_usage.get("total_tokens") or raw_usage.get("totalTokenCount")
    )
    component_total = (
        normalized.input_tokens
        + normalized.output_tokens
        + normalized.reasoning_tokens
    )
    if explicit is not None and (explicit > 0 or component_total == 0):
        return explicit
    if provider == "gemini":
        return (
            normalized.input_tokens
            + normalized.output_tokens
            + normalized.reasoning_tokens
        )
    # OpenAI-compatible xAI and Z.AI completion totals already include reasoning.
    return normalized.input_tokens + normalized.output_tokens


def _resolve_cost(
    *,
    provider: str,
    model: str,
    raw_usage: Mapping[str, Any],
    normalized: NormalizedAiUsage,
    explicit_cost_usd_ticks: int | None,
) -> tuple[int | None, Literal["actual", "estimated"] | None]:
    actual_ticks = _optional_nonnegative_int(explicit_cost_usd_ticks)
    if actual_ticks is None:
        actual_ticks = _optional_nonnegative_int(raw_usage.get("cost_in_usd_ticks"))
    if actual_ticks is not None:
        return actual_ticks, "actual"

    estimated_ticks = estimate_ai_cost_usd_ticks(
        provider=provider,
        model=model,
        input_tokens=normalized.input_tokens,
        cached_input_tokens=normalized.cached_input_tokens,
        output_tokens=normalized.output_tokens,
        reasoning_tokens=normalized.reasoning_tokens,
    )
    if estimated_ticks is not None:
        return estimated_ticks, "estimated"
    return None, None


@contextmanager
def ai_usage_scope(
    *,
    user_id: str | None = None,
    scenario: str | None = None,
    run_id: str | None = None,
    session_id: str | None = None,
) -> Iterator[None]:
    """Temporarily label provider calls made by a nested/background workflow."""

    current = _usage_context.get() or AiUsageContext()
    token = _usage_context.set(
        replace(
            current,
            user_id=user_id or current.user_id,
            scenario=scenario or current.scenario,
            run_id=run_id or current.run_id,
            session_id=session_id or current.session_id,
        )
    )
    try:
        yield
    finally:
        _usage_context.reset(token)


def _metadata_text(metadata: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _resolve_scenario(metadata: Mapping[str, Any], context: AiUsageContext) -> str:
    explicit = _metadata_text(metadata, "usage_scenario") or context.scenario
    if explicit in AI_USAGE_SCENARIOS:
        return explicit
    if _metadata_text(metadata, "automation_id"):
        return "automations"
    if _metadata_text(metadata, "current_route") == "/onboarding":
        return "onboarding"
    if _metadata_text(metadata, "surface") == "onboarding":
        return "onboarding"
    if _metadata_text(metadata, "run_id", "session_id", "actor", "user_id"):
        return "chat"
    return "other"


async def record_ai_usage(
    *,
    provider: str,
    model: str,
    usage: object,
    metadata: Mapping[str, Any] | None = None,
    duration_ms: int | None = None,
    cost_usd_ticks: int | None = None,
) -> None:
    """Persist one successful provider request; accounting failures never fail AI."""

    request_metadata = metadata or {}
    context = _usage_context.get() or AiUsageContext()
    user_id = (
        _metadata_text(request_metadata, "user_id", "actor")
        or context.user_id
        or get_ledger_owner_user_id()
    )
    if not user_id:
        logger.debug(
            "ai_usage_skipped",
            provider=provider,
            model=model,
            reason="missing_user_id",
        )
        return

    provider_id = provider.strip().lower() or "unknown"
    model_id = model.strip() or "unknown"
    raw_usage = _mapping(usage)
    normalized = normalize_ai_usage(raw_usage)
    total_tokens = _resolve_total_tokens(
        provider=provider_id,
        raw_usage=raw_usage,
        normalized=normalized,
    )
    resolved_cost_ticks, cost_source = _resolve_cost(
        provider=provider_id,
        model=model_id,
        raw_usage=raw_usage,
        normalized=normalized,
        explicit_cost_usd_ticks=cost_usd_ticks,
    )
    scenario = _resolve_scenario(request_metadata, context)
    run_id = _metadata_text(request_metadata, "run_id") or context.run_id
    session_id = _metadata_text(request_metadata, "session_id") or context.session_id
    try:
        with ledger_owner_scope(user_id):
            async with session_scope() as session:
                await session.execute(
                    text(
                        """
                        INSERT INTO ai_usage_events (
                            id,
                            user_id,
                            scenario,
                            provider,
                            model,
                            input_tokens,
                            cached_input_tokens,
                            output_tokens,
                            reasoning_tokens,
                            total_tokens,
                            cost_usd_ticks,
                            cost_source,
                            duration_ms,
                            run_id,
                            session_id
                        ) VALUES (
                            :id,
                            :user_id,
                            :scenario,
                            :provider,
                            :model,
                            :input_tokens,
                            :cached_input_tokens,
                            :output_tokens,
                            :reasoning_tokens,
                            :total_tokens,
                            :cost_usd_ticks,
                            :cost_source,
                            :duration_ms,
                            :run_id,
                            :session_id
                        )
                        """
                    ),
                    {
                        "id": str(uuid4()),
                        "user_id": user_id,
                        "scenario": scenario,
                        "provider": provider_id,
                        "model": model_id,
                        "input_tokens": normalized.input_tokens,
                        "cached_input_tokens": normalized.cached_input_tokens,
                        "output_tokens": normalized.output_tokens,
                        "reasoning_tokens": normalized.reasoning_tokens,
                        "total_tokens": total_tokens,
                        "cost_usd_ticks": resolved_cost_ticks,
                        "cost_source": cost_source,
                        "duration_ms": (
                            max(0, duration_ms) if duration_ms is not None else None
                        ),
                        "run_id": run_id,
                        "session_id": session_id,
                    },
                )
    except Exception as exc:
        logger.warning(
            "ai_usage_record_failed",
            provider=provider,
            model=model,
            scenario=scenario,
            error=str(exc),
        )


def range_start(
    selected_range: AiUsageRange,
    *,
    today: date | None = None,
) -> date | None:
    if selected_range == "all":
        return None
    anchor = today or datetime.now(timezone.utc).date()
    days = {"7d": 7, "30d": 30, "90d": 90}[selected_range]
    return anchor - timedelta(days=days - 1)


async def load_ai_usage_summary(
    *,
    user_id: str,
    selected_range: AiUsageRange,
    recent_limit: int = 50,
) -> dict[str, Any]:
    """Load totals, daily series, and recent request rows."""

    start = range_start(selected_range)
    params = {"user_id": user_id, "start_date": start, "recent_limit": recent_limit}
    where = "user_id = :user_id"
    if start is not None:
        where += " AND created_at >= :start_date"

    with ledger_owner_scope(user_id):
        async with session_scope() as session:
            totals_row = (
                await session.execute(
                    text(
                        f"""
                        SELECT
                            COUNT(*)::bigint AS requests,
                            COALESCE(SUM(input_tokens), 0)::bigint AS input_tokens,
                            COALESCE(SUM(cached_input_tokens), 0)::bigint
                                AS cached_input_tokens,
                            COALESCE(SUM(output_tokens), 0)::bigint AS output_tokens,
                            COALESCE(SUM(reasoning_tokens), 0)::bigint
                                AS reasoning_tokens,
                            COALESCE(SUM(total_tokens), 0)::bigint AS total_tokens
                        FROM ai_usage_events
                        WHERE {where}
                        """
                    ),
                    params,
                )
            ).mappings().one()
            daily_rows = (
                await session.execute(
                    text(
                        f"""
                        SELECT
                            created_at::date AS date,
                            COUNT(*)::bigint AS requests,
                            SUM(input_tokens)::bigint AS input_tokens,
                            SUM(cached_input_tokens)::bigint AS cached_input_tokens,
                            SUM(output_tokens)::bigint AS output_tokens,
                            SUM(reasoning_tokens)::bigint AS reasoning_tokens,
                            SUM(total_tokens)::bigint AS total_tokens
                        FROM ai_usage_events
                        WHERE {where}
                        GROUP BY created_at::date
                        ORDER BY created_at::date
                        """
                    ),
                    params,
                )
            ).mappings().all()
            recent_rows = (
                await session.execute(
                    text(
                        f"""
                        SELECT
                            id,
                            created_at,
                            scenario,
                            provider,
                            model,
                            input_tokens,
                            cached_input_tokens,
                            output_tokens,
                            reasoning_tokens,
                            total_tokens,
                            cost_usd_ticks,
                            cost_source,
                            duration_ms
                        FROM ai_usage_events
                        WHERE {where}
                        ORDER BY created_at DESC
                        LIMIT :recent_limit
                        """
                    ),
                    params,
                )
            ).mappings().all()

    def serialize(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            key: value.isoformat() if isinstance(value, date | datetime) else value
            for key, value in row.items()
        }

    return {
        "range": selected_range,
        "start_date": start.isoformat() if start is not None else None,
        "totals": serialize(totals_row),
        "daily": [serialize(row) for row in daily_rows],
        "recent": [serialize(row) for row in recent_rows],
    }
