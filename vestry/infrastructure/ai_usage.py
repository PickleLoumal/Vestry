"""Durable, privacy-safe accounting for successful AI provider requests."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import text

from vestry.infrastructure.ai_pricing import estimate_ai_cost_usd_ticks
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import session_scope
from vestry.ledger.tenancy import get_ledger_owner_user_id, ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)

AiUsageRange = Literal["7d", "30d", "90d", "all"]

AI_USAGE_SCENARIOS = frozenset(
    {
        "chat",
        "turn_opening_policy",
        "turn_prefetch",
        "skill_discovery",
        "transaction_suggestions",
        "transaction_parse",
        "session_title",
        "context_compaction",
        "attribution_evaluator",
        "memory_extractor",
        "csv_import",
        "scout",
        "onboarding",
        "automations",
        "other",
    }
)

AI_USAGE_REASONING_EFFORTS = frozenset(
    {
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    }
)

AI_USAGE_PAGE_SIZES = (25, 50, 100, 200)
AI_USAGE_DEFAULT_PAGE_SIZE = 100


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


def current_ai_usage_context() -> AiUsageContext:
    """Return the immutable accounting labels bound to the current task."""

    return _usage_context.get() or AiUsageContext()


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


def normalize_reasoning_effort(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    return normalized if normalized in AI_USAGE_REASONING_EFFORTS else None


def resolve_reasoning_effort(
    *,
    explicit: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> str | None:
    """Resolve a persisted effort label from an explicit arg or request metadata."""

    if (normalized := normalize_reasoning_effort(explicit)) is not None:
        return normalized
    request_metadata = metadata or {}
    from_metadata = normalize_reasoning_effort(request_metadata.get("reasoning_effort"))
    if from_metadata is not None:
        return from_metadata
    options = request_metadata.get("provider_options")
    if not isinstance(options, Mapping):
        return None
    if options.get("thinking") is False:
        return "none"
    return normalize_reasoning_effort(options.get("reasoning_effort"))


def format_usage_model_label(model: str, reasoning_effort: str | None) -> str:
    """Compose the usage-table model label, e.g. ``glm-5.2-max``."""

    model_id = model.strip() or "unknown"
    effort = normalize_reasoning_effort(reasoning_effort)
    return f"{model_id}-{effort}" if effort else model_id


def normalize_usage_page(
    *,
    page: int,
    page_size: int,
    total: int,
) -> tuple[int, int]:
    size = page_size if page_size in AI_USAGE_PAGE_SIZES else AI_USAGE_DEFAULT_PAGE_SIZE
    total_pages = max(1, (max(0, total) + size - 1) // size)
    return max(1, min(int(page or 1), total_pages)), size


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
        normalized.input_tokens + normalized.output_tokens + normalized.reasoning_tokens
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
    reasoning_effort: str | None = None,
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
    effort = resolve_reasoning_effort(
        explicit=reasoning_effort,
        metadata=request_metadata,
    )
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
                            reasoning_effort,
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
                            :reasoning_effort,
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
                        "reasoning_effort": effort,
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
    anchor = today or ledger_business_date()
    days = {"7d": 7, "30d": 30, "90d": 90}[selected_range]
    return anchor - timedelta(days=days - 1)


def resolve_usage_date_bounds(
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    selected_range: AiUsageRange | None = None,
    today: date | None = None,
) -> tuple[date | None, date | None, AiUsageRange | None]:
    """Resolve inclusive calendar bounds for usage queries.

    Explicit ``start_date`` / ``end_date`` win. Legacy ``range`` remains as a
    fallback for older clients.
    """

    anchor = today or ledger_business_date()
    if start_date is not None or end_date is not None:
        start = start_date
        end = end_date
        if start is not None and end is not None and start > end:
            start, end = end, start
        return start, end, None

    legacy = selected_range or "30d"
    start = range_start(legacy, today=anchor)
    end = None if legacy == "all" else anchor
    return start, end, legacy


async def load_ai_usage_summary(
    *,
    user_id: str,
    selected_range: AiUsageRange | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = AI_USAGE_DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """Load totals, daily series, and a page of recent request rows."""

    start, end, legacy_range = resolve_usage_date_bounds(
        start_date=start_date,
        end_date=end_date,
        selected_range=selected_range,
    )
    params: dict[str, Any] = {
        "user_id": user_id,
        "start_date": start,
        "end_date": end,
    }
    where = "user_id = :user_id"
    if start is not None:
        where += " AND created_at::date >= :start_date"
    if end is not None:
        where += " AND created_at::date <= :end_date"

    with ledger_owner_scope(user_id):
        async with session_scope() as session:
            totals_row = (
                (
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
                )
                .mappings()
                .one()
            )
            daily_rows = (
                (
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
                )
                .mappings()
                .all()
            )
            recent_total = int(totals_row["requests"] or 0)
            resolved_page, resolved_page_size = normalize_usage_page(
                page=page,
                page_size=page_size,
                total=recent_total,
            )
            recent_params = {
                **params,
                "recent_limit": resolved_page_size,
                "recent_offset": (resolved_page - 1) * resolved_page_size,
            }
            recent_rows = (
                (
                    await session.execute(
                        text(
                            f"""
                        SELECT
                            id,
                            created_at,
                            scenario,
                            provider,
                            model,
                            reasoning_effort,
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
                        OFFSET :recent_offset
                        """
                        ),
                        recent_params,
                    )
                )
                .mappings()
                .all()
            )

    _int_keys = frozenset(
        {
            "requests",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "reasoning_tokens",
            "total_tokens",
            "cost_usd_ticks",
            "duration_ms",
        }
    )

    def serialize(row: Mapping[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for key, value in row.items():
            if isinstance(value, UUID):
                payload[key] = str(value)
            elif isinstance(value, date | datetime):
                payload[key] = value.isoformat()
            elif key in _int_keys and value is not None and not isinstance(value, bool):
                # asyncpg/SQLAlchemy may yield bigint/Decimal counters.
                try:
                    payload[key] = int(value)
                except (TypeError, ValueError):
                    payload[key] = value
            else:
                payload[key] = value
        return payload

    def serialize_recent(row: Mapping[str, Any]) -> dict[str, Any]:
        payload = serialize(row)
        effort = normalize_reasoning_effort(payload.get("reasoning_effort"))
        payload["reasoning_effort"] = effort
        payload["model_label"] = format_usage_model_label(
            str(payload.get("model") or "unknown"),
            effort,
        )
        return payload

    return {
        "range": legacy_range,
        "start_date": start.isoformat() if start is not None else None,
        "end_date": end.isoformat() if end is not None else None,
        "totals": serialize(totals_row),
        "daily": [serialize(row) for row in daily_rows],
        "recent": [serialize_recent(row) for row in recent_rows],
        "recent_total": recent_total,
        "page": resolved_page,
        "page_size": resolved_page_size,
    }
