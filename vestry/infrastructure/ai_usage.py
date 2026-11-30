"""Durable, privacy-safe accounting for successful AI provider requests."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.sql.elements import TextClause

from vestry.infrastructure.ai_pricing import (
    DEEPSEEK_WEB_MODELS,
    DEEPSEEK_WEB_REQUEST_TICKS,
    USD_TICKS_PER_DOLLAR,
    estimate_ai_cost_usd_ticks,
    historical_cost_join_sql,
    provider_pricing_version,
    safe_ai_telemetry_dimensions,
)
from vestry.infrastructure.credit_costs import (
    CreditCostReceipt,
    CreditCostReceiptDraft,
    CreditInputType,
    CreditUsageKind,
    ProviderUsageAttempt,
    finalize_provider_usage_attempt,
    persist_credit_cost_receipt,
)
from vestry.infrastructure.telemetry_consent import product_analytics_enabled
from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.db import ledger_database_role_scope, session_scope
from vestry.ledger.tenancy import get_ledger_owner_user_id, ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)

AiUsageRange = Literal["7d", "30d", "90d", "all"]

AI_USAGE_SCENARIOS = frozenset(
    {
        "chat",
        "chat_suggestions",
        "turn_opening_policy",
        "turn_prefetch",
        "skill_discovery",
        "transaction_suggestions",
        "transaction_parse",
        "transaction_batch_classification",
        "transaction_batch_fallback",
        "session_title",
        "context_compaction",
        "attribution_evaluator",
        "memory_generation",
        "csv_import",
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
        or usage.get("prompt_cache_hit_tokens")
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


def reported_active_context_tokens(raw: object) -> int | None:
    """Read an explicit provider total without synthesizing one locally."""

    usage = _mapping(raw)
    for key in ("total_tokens", "totalTokenCount"):
        value = usage.get(key) if key in usage else getattr(raw, key, None)
        if value is not None:
            return _optional_nonnegative_int(value)
    return None


def _capture_ai_usage_metrics(
    *,
    provider: str,
    model: str,
    scenario: str,
    reasoning_effort: str | None,
    usage_kind: CreditUsageKind,
    input_type: CreditInputType | None,
    usage: NormalizedAiUsage,
    total_tokens: int,
    duration_ms: int | None,
    cost_usd_ticks: int | None,
    cost_source: str | None,
) -> None:
    """Emit privacy-safe aggregates after the durable usage fact commits."""

    if not product_analytics_enabled():
        return
    safe_provider, safe_model = safe_ai_telemetry_dimensions(
        provider=provider,
        model=model,
    )
    try:
        import sentry_sdk

        attributes = {
            "provider": safe_provider,
            "model": safe_model,
            "scenario": scenario,
            "reasoning_effort": reasoning_effort or "unspecified",
            "usage_kind": usage_kind,
            "input_type": input_type or "unspecified",
            "cost_source": cost_source or "unavailable",
        }
        # An aggregate gets its own propagation context. The runtime trace ID can
        # be the run UUID, and active spans inherit the conversation identity.
        with sentry_sdk.isolation_scope() as scope:
            scope.clear()
            scope.set_new_propagation_context()
            sentry_sdk.get_current_scope().clear()
            sentry_sdk.metrics.count(
                "vestry.ai.request",
                1,
                attributes=attributes,
            )
            for name, value in (
                ("vestry.ai.request.input_tokens", usage.input_tokens),
                ("vestry.ai.request.cached_input_tokens", usage.cached_input_tokens),
                ("vestry.ai.request.output_tokens", usage.output_tokens),
                ("vestry.ai.request.reasoning_tokens", usage.reasoning_tokens),
                ("vestry.ai.request.total_tokens", total_tokens),
            ):
                sentry_sdk.metrics.distribution(
                    name,
                    value,
                    unit="none",
                    attributes=attributes,
                )
            if duration_ms is not None:
                sentry_sdk.metrics.distribution(
                    "vestry.ai.request.duration",
                    max(0, duration_ms),
                    unit="millisecond",
                    attributes=attributes,
                )
            if cost_usd_ticks is not None:
                sentry_sdk.metrics.distribution(
                    "vestry.ai.request.cost",
                    max(0, cost_usd_ticks) / USD_TICKS_PER_DOLLAR,
                    unit="dollar",
                    attributes=attributes,
                )
    except Exception:
        # Telemetry must never affect durable usage accounting or provider responses.
        logger.debug(
            "ai_usage_metric_capture_failed",
            provider=safe_provider,
            model=safe_model,
            scenario=scenario,
        )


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
    occurred_at: datetime | None = None,
) -> tuple[int | None, Literal["actual", "estimated"] | None]:
    actual_ticks = _optional_nonnegative_int(explicit_cost_usd_ticks)
    if actual_ticks is None:
        actual_ticks = _optional_nonnegative_int(raw_usage.get("cost_in_usd_ticks"))
    if actual_ticks is not None:
        return actual_ticks, "actual"

    if provider == "deepseek" and model in DEEPSEEK_WEB_MODELS:
        requests = raw_usage.get("billable_requests")
        if type(requests) is not int or requests not in (0, 1):
            raise ValueError("DeepSeek web usage requires a billable request count")
        return requests * DEEPSEEK_WEB_REQUEST_TICKS, "estimated"

    estimated_ticks = estimate_ai_cost_usd_ticks(
        provider=provider,
        model=model,
        input_tokens=normalized.input_tokens,
        cached_input_tokens=normalized.cached_input_tokens,
        output_tokens=normalized.output_tokens,
        reasoning_tokens=normalized.reasoning_tokens,
        occurred_at=occurred_at,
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


async def summarize_ai_usage_for_run(
    *,
    user_id: str,
    run_id: str,
    session_id: str | None = None,
) -> dict[str, int]:
    """Aggregate durable provider usage for one background workflow run."""

    params: dict[str, Any] = {"user_id": user_id, "run_id": run_id}
    session_filter = ""
    if session_id is not None:
        params["session_id"] = session_id
        session_filter = " AND usage.session_id = :session_id"
    with (
        ledger_owner_scope(user_id),
        ledger_database_role_scope("credit_runtime"),
    ):
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        text(
                            f"""
                            SELECT
                                COUNT(usage.id)::bigint AS requests,
                                COALESCE(SUM(usage.input_tokens), 0)::bigint
                                    AS input_tokens,
                                COALESCE(SUM(usage.cached_input_tokens), 0)::bigint
                                    AS cached_input_tokens,
                                COALESCE(SUM(usage.output_tokens), 0)::bigint
                                    AS output_tokens,
                                COALESCE(SUM(usage.reasoning_tokens), 0)::bigint
                                    AS reasoning_tokens,
                                COALESCE(SUM(usage.total_tokens), 0)::bigint
                                    AS total_tokens,
                                COALESCE(SUM(usage.duration_ms), 0)::bigint
                                    AS provider_duration_ms
                            FROM ai_usage_events AS usage
                            WHERE usage.user_id = :user_id
                              AND usage.run_id = :run_id
                              {session_filter}
                            """
                        ),
                        params,
                    )
                )
                .mappings()
                .one()
            )
    return {
        key: int(row[key] or 0)
        for key in (
            "requests",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "reasoning_tokens",
            "total_tokens",
            "provider_duration_ms",
        )
    }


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


def resolve_ai_usage_context(
    metadata: Mapping[str, Any] | None = None,
) -> AiUsageContext:
    """Resolve the durable ownership labels shared by attempts and receipts."""

    request_metadata = metadata or {}
    context = _usage_context.get() or AiUsageContext()
    return AiUsageContext(
        user_id=(
            _metadata_text(request_metadata, "user_id", "actor")
            or context.user_id
            or get_ledger_owner_user_id()
        ),
        scenario=_resolve_scenario(request_metadata, context),
        run_id=_metadata_text(request_metadata, "run_id") or context.run_id,
        session_id=(
            _metadata_text(request_metadata, "session_id") or context.session_id
        ),
    )


async def record_ai_usage(
    *,
    provider: str,
    model: str,
    usage: object,
    metadata: Mapping[str, Any] | None = None,
    duration_ms: int | None = None,
    cost_usd_ticks: int | None = None,
    reasoning_effort: str | None = None,
    provider_request_id: str | None = None,
    provider_account_id: str | None = None,
    provider_occurred_at: datetime | None = None,
    provider_attempt: ProviderUsageAttempt | None = None,
    usage_kind: CreditUsageKind = "inference",
    input_type: CreditInputType | None = None,
    strict_credit_receipt: bool = False,
) -> CreditCostReceipt | None:
    """Persist one successful provider request and, when strict, its Credit receipt.

    Ordinary analytics remain best-effort. GLM, Voyage, and DeepSeek calls opt
    into strict receipts: their observation row and immutable Credit fact commit
    atomically, and any accounting failure propagates to the caller.
    """

    request_metadata = metadata or {}
    resolved_context = resolve_ai_usage_context(request_metadata)
    user_id = resolved_context.user_id
    if not user_id and not strict_credit_receipt:
        logger.debug(
            "ai_usage_skipped",
            provider=provider,
            model=model,
            reason="missing_user_id",
        )
        return None

    provider_id = provider.strip().lower() or "unknown"
    model_id = model.strip() or "unknown"
    raw_usage = _mapping(usage)
    normalized = normalize_ai_usage(raw_usage)
    total_tokens = _resolve_total_tokens(
        provider=provider_id,
        raw_usage=raw_usage,
        normalized=normalized,
    )
    scenario = resolved_context.scenario or "other"
    run_id = resolved_context.run_id
    session_id = resolved_context.session_id
    effort = resolve_reasoning_effort(
        explicit=reasoning_effort,
        metadata=request_metadata,
    )

    request_id = provider_request_id.strip() if provider_request_id else None
    account_id = (
        provider_account_id.strip()
        if provider_account_id and provider_account_id.strip()
        else f"{provider_id}-analytics"
    )
    if provider_occurred_at is not None and (
        provider_occurred_at.tzinfo is None or provider_occurred_at.utcoffset() is None
    ):
        raise ValueError("provider_occurred_at must be timezone-aware")
    occurred_at = (
        provider_occurred_at.astimezone(UTC)
        if provider_occurred_at is not None
        else datetime.now(UTC)
    )
    resolved_cost_ticks, cost_source = _resolve_cost(
        provider=provider_id,
        model=model_id,
        raw_usage=raw_usage,
        normalized=normalized,
        explicit_cost_usd_ticks=cost_usd_ticks,
        occurred_at=occurred_at,
    )
    pricing_version = provider_pricing_version(
        provider=provider_id, model=model_id, occurred_at=occurred_at
    )
    if strict_credit_receipt:
        if provider_attempt is None:
            raise ValueError("strict Credit accounting requires provider_attempt")
        if not request_id:
            raise ValueError("strict Credit accounting requires provider_request_id")
        if resolved_cost_ticks is None:
            raise ValueError(
                "strict Credit accounting has no pinned price for "
                f"{provider_id}/{model_id}"
            )
        if pricing_version is None:
            raise ValueError(
                f"strict Credit accounting has no pricing version for "
                f"{provider_id}/{model_id}"
            )
        if provider_attempt.provider != provider_id:
            raise ValueError("provider attempt does not match usage provider")
        if provider_attempt.provider_account_id != account_id:
            raise ValueError("provider attempt does not match provider account")
        if provider_attempt.model != model_id:
            raise ValueError("provider attempt does not match usage model")
        if provider_attempt.usage_kind != usage_kind:
            raise ValueError("provider attempt does not match usage kind")
        if provider_attempt.input_type != input_type:
            raise ValueError("provider attempt does not match input type")
        if provider_attempt.user_id != user_id:
            raise ValueError("provider attempt does not match usage owner")
        if provider_attempt.scenario != scenario:
            raise ValueError("provider attempt does not match usage scenario")
        if (
            provider_attempt.run_id != run_id
            or provider_attempt.session_id != session_id
        ):
            raise ValueError("provider attempt does not match run/session labels")
        # DeepSeek tariffs may change after the attempt starts. The receipt
        # records the occurrence-time tariff; attempt identity checks stay strict.
        if (
            provider_id != "deepseek"
            and provider_attempt.provider_pricing_version
            != provider_pricing_version(
                provider=provider_id,
                model=model_id,
                occurred_at=provider_attempt.request_started_at,
            )
        ):
            raise ValueError("provider attempt does not match pricing version")

    usage_was_inserted = False

    async def persist() -> CreditCostReceipt | None:
        nonlocal usage_was_inserted
        usage_event_id = str(uuid4())
        with (
            ledger_owner_scope(user_id),
            ledger_database_role_scope("credit_runtime"),
        ):
            async with session_scope() as session:
                usage_row = (
                    (
                        await session.execute(
                            text(
                                """
                                INSERT INTO ai_usage_events (
                                    id,
                                    user_id,
                                    scenario,
                                    provider,
                                    provider_account_id,
                                    provider_request_id,
                                    provider_occurred_at,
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
                                    :provider_account_id,
                                    :provider_request_id,
                                    :provider_occurred_at,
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
                                ON CONFLICT (
                                    provider,
                                    provider_account_id,
                                    provider_request_id
                                )
                                    WHERE provider_request_id IS NOT NULL
                                DO UPDATE SET
                                    provider_request_id =
                                        EXCLUDED.provider_request_id
                                RETURNING id, provider_occurred_at
                                """
                            ),
                            {
                                "id": usage_event_id,
                                "user_id": user_id,
                                "scenario": scenario,
                                "provider": provider_id,
                                "provider_account_id": account_id,
                                "provider_request_id": request_id,
                                "provider_occurred_at": occurred_at,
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
                                    max(0, duration_ms)
                                    if duration_ms is not None
                                    else None
                                ),
                                "run_id": run_id,
                                "session_id": session_id,
                            },
                        )
                    )
                    .mappings()
                    .one()
                )
                persisted_usage_event_id = str(usage_row["id"])
                usage_was_inserted = persisted_usage_event_id == usage_event_id
                persisted_occurred_at = usage_row["provider_occurred_at"]
                if not isinstance(persisted_occurred_at, datetime):
                    raise RuntimeError(
                        "persisted AI usage provider_occurred_at is invalid"
                    )
                if not strict_credit_receipt:
                    return None
                assert request_id is not None
                assert resolved_cost_ticks is not None
                assert pricing_version is not None
                assert provider_attempt is not None
                draft = CreditCostReceiptDraft.create(
                    provider=provider_id,
                    provider_account_id=account_id,
                    provider_request_id=request_id,
                    provider_occurred_at=persisted_occurred_at,
                    attempt_id=provider_attempt.id,
                    model=model_id,
                    usage_kind=usage_kind,
                    input_type=input_type,
                    total_tokens=total_tokens,
                    cost_usd_ticks=resolved_cost_ticks,
                    provider_pricing_version=pricing_version,
                    user_id=user_id,
                    scenario=scenario,
                    run_id=run_id,
                    session_id=session_id,
                    ai_usage_event_id=persisted_usage_event_id,
                )
                receipt = await persist_credit_cost_receipt(session, draft)
                await finalize_provider_usage_attempt(
                    session,
                    attempt=provider_attempt,
                    receipt=receipt,
                    provider_request_id=request_id,
                    provider_occurred_at=persisted_occurred_at,
                )
                return receipt

    if strict_credit_receipt:
        receipt = await persist()
    else:
        try:
            receipt = await persist()
        except Exception as exc:
            logger.warning(
                "ai_usage_record_failed",
                provider=provider,
                model=model,
                scenario=scenario,
                error=str(exc),
            )
            return None

    if usage_was_inserted:
        _capture_ai_usage_metrics(
            provider=provider_id,
            model=model_id,
            scenario=scenario,
            reasoning_effort=effort,
            usage_kind=usage_kind,
            input_type=input_type,
            usage=normalized,
            total_tokens=total_tokens,
            duration_ms=duration_ms,
            cost_usd_ticks=resolved_cost_ticks,
            cost_source=cost_source,
        )
    return receipt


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


def resolve_usage_comparison_bounds(
    start_date: date | None,
    end_date: date | None,
) -> tuple[date | None, date | None]:
    """Return the immediately preceding inclusive window with equal duration."""

    if start_date is None or end_date is None:
        return None, None
    if start_date > end_date:
        start_date, end_date = end_date, start_date
    window_days = (end_date - start_date).days + 1
    comparison_end = start_date - timedelta(days=1)
    comparison_start = comparison_end - timedelta(days=window_days - 1)
    return comparison_start, comparison_end


def compare_usage_metric(current: int, previous: int) -> dict[str, Any]:
    """Build a backend-owned percentage and direction for one usage metric."""

    current_value = max(0, int(current))
    previous_value = max(0, int(previous))
    if current_value == previous_value:
        return {"percent": 0.0, "direction": "flat"}
    if previous_value == 0:
        return {"percent": None, "direction": None}
    direction = "up" if current_value > previous_value else "down"
    percent = round(abs(current_value - previous_value) / previous_value * 100, 1)
    return {"percent": percent, "direction": direction}


_USAGE_TOTALS_SQL = """
    SELECT
        {dimensions}
        COUNT(usage.id)::bigint AS requests,
        COALESCE(SUM(usage.input_tokens), 0)::bigint AS input_tokens,
        COALESCE(SUM(usage.cached_input_tokens), 0)::bigint
            AS cached_input_tokens,
        COALESCE(SUM(usage.output_tokens), 0)::bigint AS output_tokens,
        COALESCE(SUM(usage.reasoning_tokens), 0)::bigint
            AS reasoning_tokens,
        COALESCE(SUM(usage.total_tokens), 0)::bigint AS total_tokens,
        COALESCE(SUM(effective_cost.ticks), 0)::bigint AS cost_usd_ticks,
        COUNT(effective_cost.ticks)::bigint AS costed_requests,
        COALESCE(SUM(effective_cost.ticks)
            FILTER (WHERE effective_cost.source = 'actual'), 0)::bigint
            AS actual_cost_usd_ticks,
        COALESCE(SUM(effective_cost.ticks)
            FILTER (WHERE effective_cost.source = 'estimated'), 0)::bigint
            AS estimated_cost_usd_ticks,
        COUNT(*) FILTER (WHERE effective_cost.source = 'actual')::bigint
            AS actual_cost_requests,
        COUNT(*) FILTER (WHERE effective_cost.source = 'estimated')::bigint
            AS estimated_cost_requests,
        COUNT(*) FILTER (WHERE effective_cost.ticks IS NULL)::bigint
            AS missing_cost_requests,
        COALESCE(SUM(receipt.credit_microcredits), 0)::bigint
            AS shadow_credit_microcredits,
        COALESCE(SUM(receipt.cost_usd_ticks), 0)::bigint
            AS shadow_cost_usd_ticks,
        COALESCE(SUM(receipt.credit_microcredits)
            FILTER (WHERE receipt.provider = 'glm'), 0)::bigint
            AS glm_credit_microcredits,
        COALESCE(SUM(receipt.credit_microcredits)
            FILTER (WHERE receipt.provider = 'voyage'), 0)::bigint
            AS voyage_credit_microcredits,
        COALESCE(SUM(receipt.credit_microcredits)
            FILTER (WHERE receipt.provider = 'deepseek'), 0)::bigint
            AS deepseek_credit_microcredits
    FROM ai_usage_events AS usage
    {cost_join}
    LEFT JOIN credit_cost_receipts AS receipt
      ON receipt.ai_usage_event_id = usage.id
    WHERE {where}
"""


def _usage_summary_statement(where: str) -> TextClause:
    """Price and join each request once for totals, daily and model aggregates."""
    day = "(usage.created_at AT TIME ZONE :timezone)::date"
    models = "usage.provider, usage.model, usage.reasoning_effort"
    dimensions = f"""
        CASE WHEN GROUPING({day}) = 0 THEN 'day'
             WHEN GROUPING(usage.provider) = 0 THEN 'model'
             ELSE 'total' END AS grouping,
        {day} AS date, {models},
    """
    return text(
        _USAGE_TOTALS_SQL.format(
            where=where, dimensions=dimensions, cost_join=historical_cost_join_sql()
        )
        + f" GROUP BY GROUPING SETS ((), ({day}), ({models}))"
        + " ORDER BY date, total_tokens DESC, provider, model, reasoning_effort"
    )


def _usage_groups_sql(where: str) -> str:
    # Include ownership/session even though the query is already owner-scoped.
    # Missing run IDs stay singleton; timestamps never define task identity.
    return f"""
        SELECT md5(jsonb_build_array(
                   usage.user_id, NULLIF(usage.run_id, ''), usage.session_id,
                   usage.provider, usage.model, usage.reasoning_effort,
                   usage.scenario,
                   CASE WHEN NULLIF(usage.run_id, '') IS NULL
                        THEN usage.id::text END
               )::text)::uuid AS id,
               MAX(usage.created_at) AS created_at,
               array_agg(usage.id ORDER BY usage.created_at DESC, usage.id DESC)
                   AS request_ids
        FROM ai_usage_events AS usage
        WHERE {where}
        GROUP BY 1
    """


def summarize_usage_group(
    group_id: UUID, requests: list[dict[str, Any]]
) -> dict[str, Any]:
    """Project a group without borrowing any single request's receipt identity."""
    latest = requests[0]
    costs = [row["cost_usd_ticks"] for row in requests]
    return {
        "id": str(group_id),
        "created_at": latest["created_at"],
        "first_created_at": requests[-1]["created_at"],
        **{
            key: latest[key]
            for key in (
                "scenario",
                "provider",
                "model",
                "model_label",
                "reasoning_effort",
                "run_id",
                "session_id",
            )
        },
        **{
            key: sum(row[key] for row in requests)
            for key in (
                "input_tokens",
                "cached_input_tokens",
                "output_tokens",
                "reasoning_tokens",
                "total_tokens",
            )
        },
        "request_count": len(requests),
        "cost_usd_ticks": (
            sum(cost for cost in costs if cost is not None)
            if any(cost is not None for cost in costs)
            else None
        ),
        "missing_cost_requests": sum(cost is None for cost in costs),
        "requests": requests,
    }


async def load_ai_usage_summary(
    *,
    user_id: str,
    selected_range: AiUsageRange | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int = AI_USAGE_DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    """Load totals, complete model groups, daily series and paginated requests."""

    start, end, legacy_range = resolve_usage_date_bounds(
        start_date=start_date,
        end_date=end_date,
        selected_range=selected_range,
    )
    zone = resolve_ledger_timezone()

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time.min, zone).astimezone(UTC)

    params: dict[str, Any] = {
        "user_id": user_id,
        "timezone": str(zone),
    }
    where = "usage.user_id = :user_id"
    if start is not None:
        where += " AND usage.created_at >= :start_at"
        params["start_at"] = midnight(start)
    if end is not None:
        where += " AND usage.created_at < :end_before"
        params["end_before"] = midnight(end + timedelta(days=1))
    comparison_start, comparison_end = resolve_usage_comparison_bounds(start, end)
    comparison_totals_row: Mapping[str, Any] | None = None

    with (
        ledger_owner_scope(user_id),
        ledger_database_role_scope("credit_runtime"),
    ):
        async with session_scope() as session:
            available_months = (
                (
                    await session.execute(
                        text("""
                        SELECT DISTINCT to_char(
                            created_at AT TIME ZONE :timezone, 'YYYY-MM'
                        ) AS month
                        FROM ai_usage_events
                        WHERE user_id = :user_id
                        ORDER BY month DESC
                    """),
                        {"user_id": user_id, "timezone": str(zone)},
                    )
                )
                .scalars()
                .all()
            )
            summary_rows = (
                (await session.execute(_usage_summary_statement(where), params))
                .mappings()
                .all()
            )
            daily_rows: list[dict[str, Any]] = []
            model_rows: list[dict[str, Any]] = []
            for row in summary_rows:
                values = dict(row)
                grouping = values.pop("grouping")
                if grouping != "day":
                    values.pop("date")
                if grouping != "model":
                    for key in ("provider", "model", "reasoning_effort"):
                        values.pop(key)
                if grouping == "total":
                    totals_row = values
                elif grouping == "day":
                    daily_rows.append(values)
                else:
                    model_rows.append(values)
            if comparison_start is not None and comparison_end is not None:
                comparison_totals_row = (
                    (
                        await session.execute(
                            text("""
                                SELECT COUNT(usage.id)::bigint AS requests,
                                    COALESCE(SUM(usage.total_tokens), 0)::bigint
                                        AS total_tokens,
                                    COALESCE(SUM(receipt.credit_microcredits), 0)
                                        ::bigint
                                        AS shadow_credit_microcredits,
                                    COALESCE(SUM(receipt.cost_usd_ticks), 0)::bigint
                                        AS shadow_cost_usd_ticks
                                FROM ai_usage_events AS usage
                                LEFT JOIN credit_cost_receipts AS receipt
                                  ON receipt.ai_usage_event_id = usage.id
                                WHERE usage.user_id = :user_id
                                  AND usage.created_at >= :comparison_start_at
                                  AND usage.created_at < :comparison_end_before
                            """),
                            {
                                "user_id": user_id,
                                "comparison_start_at": midnight(comparison_start),
                                "comparison_end_before": midnight(
                                    comparison_end + timedelta(days=1)
                                ),
                            },
                        )
                    )
                    .mappings()
                    .one()
                )
            groups_sql = _usage_groups_sql(where)
            recent_total = int(
                (
                    await session.execute(
                        text(f"SELECT COUNT(*) FROM ({groups_sql}) AS groups"), params
                    )
                ).scalar_one()
            )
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
            recent_groups = (
                (
                    await session.execute(
                        text(f"""{groups_sql}
                    ORDER BY created_at DESC, id DESC
                    LIMIT :recent_limit OFFSET :recent_offset"""),
                        recent_params,
                    )
                )
                .mappings()
                .all()
            )
            recent_params["recent_ids"] = [
                request_id
                for group in recent_groups
                for request_id in group["request_ids"]
            ]
            recent_rows = (
                (
                    await session.execute(
                        text(
                            f"""
                        SELECT
                            usage.id,
                            usage.created_at,
                            usage.scenario,
                            usage.provider,
                            usage.provider_request_id,
                            usage.model,
                            usage.reasoning_effort,
                            usage.input_tokens,
                            usage.cached_input_tokens,
                            usage.output_tokens,
                            usage.reasoning_tokens,
                            usage.total_tokens,
                            effective_cost.ticks AS cost_usd_ticks,
                            effective_cost.source AS cost_source,
                            usage.duration_ms,
                            usage.run_id,
                            usage.session_id,
                            receipt.id AS credit_receipt_id,
                            receipt.credit_microcredits,
                            receipt.usage_kind,
                            receipt.input_type,
                            receipt.credit_pricing_version,
                            CASE WHEN effective_cost.source = 'estimated'
                                THEN COALESCE(effective_cost.pricing_version,
                                    receipt.provider_pricing_version)
                                ELSE receipt.provider_pricing_version END
                                AS provider_pricing_version,
                            receipt.billing_scope
                        FROM (
                            SELECT usage.* FROM ai_usage_events AS usage
                            WHERE {where} AND usage.id = ANY(:recent_ids)
                        ) AS usage
                        {historical_cost_join_sql()}
                        LEFT JOIN credit_cost_receipts AS receipt
                          ON receipt.ai_usage_event_id = usage.id
                        ORDER BY usage.created_at DESC, usage.id DESC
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
            "costed_requests",
            "actual_cost_usd_ticks",
            "estimated_cost_usd_ticks",
            "actual_cost_requests",
            "estimated_cost_requests",
            "missing_cost_requests",
            "duration_ms",
            "shadow_credit_microcredits",
            "shadow_cost_usd_ticks",
            "glm_credit_microcredits",
            "voyage_credit_microcredits",
            "deepseek_credit_microcredits",
            "credit_microcredits",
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

    recent_by_id = {row["id"]: serialize_recent(row) for row in recent_rows}

    def serialize_comparison() -> dict[str, Any]:
        metric_keys = (
            "requests",
            "total_tokens",
            "shadow_credit_microcredits",
            "shadow_cost_usd_ticks",
        )
        unavailable = {"percent": None, "direction": None}
        metrics = {
            key: (
                compare_usage_metric(
                    totals_row[key] or 0,
                    comparison_totals_row[key] or 0,
                )
                if comparison_totals_row is not None
                else unavailable.copy()
            )
            for key in metric_keys
        }
        return {
            "start_date": (
                comparison_start.isoformat() if comparison_start is not None else None
            ),
            "end_date": (
                comparison_end.isoformat() if comparison_end is not None else None
            ),
            **metrics,
        }

    return {
        "range": legacy_range,
        "start_date": start.isoformat() if start is not None else None,
        "end_date": end.isoformat() if end is not None else None,
        "timezone": str(zone),
        "available_months": list(available_months),
        "totals": serialize(totals_row),
        "comparison": serialize_comparison(),
        "daily": [serialize(row) for row in daily_rows],
        "models": [serialize_recent(row) for row in model_rows],
        "recent": [
            summarize_usage_group(
                group["id"],
                [recent_by_id[request_id] for request_id in group["request_ids"]],
            )
            for group in recent_groups
        ],
        "recent_total": recent_total,
        "page": resolved_page,
        "page_size": resolved_page_size,
    }


async def load_ai_token_totals(
    *, user_id: str, start_date: date, end_date: date
) -> dict[str, Any]:
    """Read the token counter without report groups, costs, or request details."""
    start, end, _ = resolve_usage_date_bounds(start_date=start_date, end_date=end_date)
    zone = resolve_ledger_timezone()
    with ledger_owner_scope(user_id), ledger_database_role_scope("credit_runtime"):
        async with session_scope() as session:
            total_tokens = (
                await session.execute(
                    text("""
                        SELECT COALESCE(SUM(total_tokens), 0)::bigint
                        FROM ai_usage_events
                        WHERE user_id = :user_id AND created_at >= :start
                            AND created_at < :end
                    """),
                    {
                        "user_id": user_id,
                        "start": datetime.combine(start, time.min, zone).astimezone(
                            UTC
                        ),
                        "end": datetime.combine(
                            end + timedelta(days=1), time.min, zone
                        ).astimezone(UTC),
                    },
                )
            ).scalar_one()
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "timezone": str(zone),
        "total_tokens": int(total_tokens),
    }


async def load_ai_session_token_totals(
    *, user_id: str, session_id: str
) -> dict[str, int]:
    """Sum canonical provider receipts across all runs in a user's session."""
    with ledger_owner_scope(user_id), ledger_database_role_scope("credit_runtime"):
        async with session_scope() as session:
            total_tokens = (
                await session.execute(
                    text("""
                        SELECT COALESCE(SUM(total_tokens), 0)::bigint
                        FROM ai_usage_events
                        WHERE user_id = :user_id AND session_id = :session_id
                    """),
                    {"user_id": user_id, "session_id": session_id},
                )
            ).scalar_one()
    return {"total_tokens": int(total_tokens)}


async def load_ai_token_activity(
    *, user_id: str, start_date: date, end_date: date
) -> dict[str, Any]:
    """Heatmap reads only daily token counts, never prices, receipts or requests."""
    start, end, _ = resolve_usage_date_bounds(start_date=start_date, end_date=end_date)
    zone = resolve_ledger_timezone()
    with ledger_owner_scope(user_id), ledger_database_role_scope("credit_runtime"):
        async with session_scope() as session:
            rows = (
                (
                    await session.execute(
                        text("""
                SELECT (created_at AT TIME ZONE :timezone)::date AS date,
                    SUM(total_tokens)::bigint AS count
                FROM ai_usage_events
                WHERE user_id = :user_id AND created_at >= :start
                    AND created_at < :end
                GROUP BY 1 ORDER BY 1
            """),
                        {
                            "user_id": user_id,
                            "timezone": str(zone),
                            "start": datetime.combine(start, time.min, zone).astimezone(
                                UTC
                            ),
                            "end": datetime.combine(
                                end + timedelta(days=1), time.min, zone
                            ).astimezone(UTC),
                        },
                    )
                )
                .mappings()
                .all()
            )
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": [
            {"date": row["date"].isoformat(), "count": int(row["count"])}
            for row in rows
        ],
    }
