"""Durable Vestry Credit attempts, receipts, and provider-bill reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.infrastructure.ai_pricing import (
    USD_TICKS_PER_DOLLAR,
    provider_pricing_version,
)
from vestry.ledger.db import ledger_database_role_scope, session_scope
from vestry.ledger.tenancy import ledger_owner_scope

MICROCREDITS_PER_CREDIT = 1_000_000
VESTRY_CREDIT_USD = Decimal("0.0025")
VESTRY_CREDIT_USD_TICKS = 25_000_000
CREDIT_PRICING_VERSION = "vestry-credit-usd-0.0025-v1"
RECONCILIATION_TOLERANCE_USD_TICKS = 1_000_000  # USD 0.0001

CreditProvider = Literal["deepseek", "glm", "voyage"]
CreditUsageKind = Literal["inference", "embedding"]
CreditInputType = Literal["query", "document"]
BillingScope = Literal["user", "platform"]
AttemptStatus = Literal["started", "uncertain", "finalized", "deduplicated"]
ReconciliationStatus = Literal[
    "matched",
    "mismatch",
    "missing_statement",
    "pending_attempts",
]

_SOURCE_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


_request_guard: ContextVar[Callable[[], None] | None] = ContextVar(
    "provider_request_guard", default=None
)


@contextmanager
def provider_request_guard(guard: Callable[[], None]) -> Iterator[None]:
    """Fence/reserve background work at the actual billable attempt boundary."""
    token = _request_guard.set(guard)
    try:
        yield
    finally:
        _request_guard.reset(token)


class CreditReceiptConflictError(RuntimeError):
    """A provider request id was reused with materially different accounting."""


class ProviderAttemptConflictError(RuntimeError):
    """A durable provider attempt no longer matches the final usage fact."""


class ProviderStatementConflictError(RuntimeError):
    """A statement identity, revision, or source digest is not canonical."""


def usd_ticks_to_credit_microcredits(cost_usd_ticks: int) -> int:
    """Convert USD ticks to microcredits without binary floating point."""

    safe_ticks = max(0, int(cost_usd_ticks))
    value = (
        Decimal(safe_ticks)
        * Decimal(MICROCREDITS_PER_CREDIT)
        / Decimal(VESTRY_CREDIT_USD_TICKS)
    )
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def usd_decimal_to_ticks(value: Decimal) -> int:
    """Convert a non-negative USD Decimal to the ledger's fixed tick unit."""

    if not value.is_finite() or value < 0:
        raise ValueError("USD amount must be finite and non-negative")
    ticks = value * Decimal(USD_TICKS_PER_DOLLAR)
    return int(ticks.to_integral_value(rounding=ROUND_HALF_UP))


def usd_ticks_to_decimal_string(value: int) -> str:
    amount = Decimal(int(value)) / Decimal(USD_TICKS_PER_DOLLAR)
    return format(amount.quantize(Decimal("0.0000000001")), "f")


def canonical_source_digest(payload: bytes) -> str:
    """Return the immutable SHA-256 identity of a raw provider statement."""

    return hashlib.sha256(payload).hexdigest()


def _payload_hash(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        dict(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _aware_utc(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _billing_zone(value: str) -> ZoneInfo:
    try:
        return ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"unknown provider billing timezone: {value!r}") from exc


def _scope_for_user(user_id: str | None) -> BillingScope:
    return "user" if user_id else "platform"


def _validate_usage_shape(
    usage_kind: CreditUsageKind,
    input_type: CreditInputType | None,
) -> None:
    if usage_kind == "embedding" and input_type not in {"query", "document"}:
        raise ValueError(
            "Voyage embedding accounting requires query/document input_type"
        )
    if usage_kind == "inference" and input_type is not None:
        raise ValueError("inference accounting cannot carry embedding input_type")


@dataclass(frozen=True, slots=True)
class ProviderUsageAttempt:
    id: str
    provider: CreditProvider
    provider_account_id: str
    model: str
    usage_kind: CreditUsageKind
    input_type: CreditInputType | None
    user_id: str | None
    billing_scope: BillingScope
    scenario: str
    run_id: str | None
    session_id: str | None
    provider_pricing_version: str
    request_started_at: datetime
    status: AttemptStatus
    payload_hash: str
    provider_request_id: str | None = None

    @property
    def fallback_provider_request_id(self) -> str:
        """Stable identity for providers such as Voyage that return no request id."""

        return f"vestry-attempt:{self.id}"


def _attempt_from_row(row: Mapping[str, Any]) -> ProviderUsageAttempt:
    return ProviderUsageAttempt(
        id=str(row["id"]),
        provider=str(row["provider"]),  # type: ignore[arg-type]
        provider_account_id=str(row["provider_account_id"]),
        model=str(row["model"]),
        usage_kind=str(row["usage_kind"]),  # type: ignore[arg-type]
        input_type=row.get("input_type"),
        user_id=row.get("user_id"),
        billing_scope=str(row["billing_scope"]),  # type: ignore[arg-type]
        scenario=str(row["scenario"]),
        run_id=row.get("run_id"),
        session_id=row.get("session_id"),
        provider_pricing_version=str(row["provider_pricing_version"]),
        request_started_at=_aware_utc(
            row["request_started_at"],
            field_name="request_started_at",
        ),
        status=str(row["status"]),  # type: ignore[arg-type]
        payload_hash=str(row["payload_hash"]),
        provider_request_id=row.get("provider_request_id"),
    )


async def start_provider_usage_attempt(
    *,
    provider: str,
    provider_account_id: str,
    model: str,
    usage_kind: CreditUsageKind,
    input_type: CreditInputType | None,
    user_id: str | None,
    scenario: str,
    run_id: str | None,
    session_id: str | None,
) -> ProviderUsageAttempt:
    """Persist a billable attempt before any provider network request is made."""

    provider_id = provider.strip().lower()
    if provider_id not in {"deepseek", "glm", "voyage"}:
        raise ValueError(f"unsupported Credit provider: {provider!r}")
    account_id = provider_account_id.strip()
    if not account_id:
        raise ValueError("provider_account_id is required")
    if len(account_id) > 128:
        raise ValueError("provider_account_id exceeds 128 characters")
    model_id = model.strip()
    if not model_id:
        raise ValueError("model is required")
    if len(model_id) > 128:
        raise ValueError("model exceeds 128 characters")
    _validate_usage_shape(usage_kind, input_type)
    pricing_version = provider_pricing_version(
        provider=provider_id,
        model=model_id,
    )
    if pricing_version is None:
        raise ValueError(
            f"strict Credit accounting has no pricing version for "
            f"{provider_id}/{model_id}"
        )
    if guard := _request_guard.get():
        guard()
    attempt_id = str(uuid4())
    scope = _scope_for_user(user_id)
    hash_payload = {
        "id": attempt_id,
        "provider": provider_id,
        "provider_account_id": account_id,
        "model": model_id,
        "usage_kind": usage_kind,
        "input_type": input_type,
        "user_id": user_id,
        "billing_scope": scope,
        "payer_scope": "platform",
        "credential_source": "platform",
        "scenario": scenario,
        "run_id": run_id,
        "session_id": session_id,
        "provider_pricing_version": pricing_version,
        "credit_pricing_version": CREDIT_PRICING_VERSION,
    }
    payload_hash = _payload_hash(hash_payload)
    with (
        ledger_owner_scope(user_id),
        ledger_database_role_scope("credit_runtime"),
    ):
        async with session_scope() as session:
            row = (
                (
                    await session.execute(
                        text(
                            """
                            INSERT INTO provider_usage_attempts (
                                id, provider, provider_account_id, model,
                                usage_kind, input_type, user_id, billing_scope,
                                payer_scope, credential_source, scenario,
                                run_id, session_id, provider_pricing_version,
                                credit_pricing_version, status, payload_hash
                            ) VALUES (
                                :id, :provider, :provider_account_id, :model,
                                :usage_kind, :input_type, :user_id, :billing_scope,
                                'platform', 'platform', :scenario,
                                :run_id, :session_id, :provider_pricing_version,
                                :credit_pricing_version, 'started', :payload_hash
                            )
                            RETURNING *
                            """
                        ),
                        {
                            **hash_payload,
                            "payload_hash": payload_hash,
                        },
                    )
                )
                .mappings()
                .one()
            )
    return _attempt_from_row(row)


async def mark_provider_usage_attempt_uncertain(
    attempt: ProviderUsageAttempt,
    *,
    error_code: str,
    error_message: str,
    provider_request_id: str | None = None,
    provider_occurred_at: datetime | None = None,
) -> None:
    """Retain an unresolved cost fact after cancellation or an ambiguous failure."""

    occurred_at = (
        _aware_utc(provider_occurred_at, field_name="provider_occurred_at")
        if provider_occurred_at is not None
        else attempt.request_started_at
    )
    with (
        ledger_owner_scope(attempt.user_id),
        ledger_database_role_scope("credit_runtime"),
    ):
        async with session_scope() as session:
            await session.execute(
                text(
                    """
                    UPDATE provider_usage_attempts
                    SET status = 'uncertain',
                        provider_request_id = COALESCE(
                            :provider_request_id,
                            provider_request_id
                        ),
                        provider_occurred_at = COALESCE(
                            provider_occurred_at,
                            :provider_occurred_at
                        ),
                        last_error_code = :last_error_code,
                        last_error_message = :last_error_message,
                        updated_at = now()
                    WHERE id = :id
                      AND status IN ('started', 'uncertain')
                    """
                ),
                {
                    "id": attempt.id,
                    "provider_request_id": provider_request_id,
                    "provider_occurred_at": occurred_at,
                    "last_error_code": error_code.strip()[:64] or "unknown",
                    "last_error_message": error_message.strip()[:512],
                },
            )


@dataclass(frozen=True, slots=True)
class CreditCostReceiptDraft:
    provider: CreditProvider
    provider_account_id: str
    provider_request_id: str
    provider_occurred_at: datetime
    attempt_id: str
    model: str
    usage_kind: CreditUsageKind
    input_type: CreditInputType | None
    total_tokens: int
    cost_usd_ticks: int
    credit_microcredits: int
    provider_pricing_version: str
    user_id: str | None
    billing_scope: BillingScope
    scenario: str
    run_id: str | None
    session_id: str | None
    ai_usage_event_id: str
    payload_hash: str

    @classmethod
    def create(
        cls,
        *,
        provider: str,
        provider_account_id: str,
        provider_request_id: str,
        provider_occurred_at: datetime,
        attempt_id: str,
        model: str,
        usage_kind: CreditUsageKind,
        input_type: CreditInputType | None,
        total_tokens: int,
        cost_usd_ticks: int,
        provider_pricing_version: str,
        user_id: str | None,
        scenario: str,
        run_id: str | None,
        session_id: str | None,
        ai_usage_event_id: str,
    ) -> CreditCostReceiptDraft:
        provider_id = provider.strip().lower()
        if provider_id not in {"deepseek", "glm", "voyage"}:
            raise ValueError(f"unsupported Credit provider: {provider!r}")
        account_id = provider_account_id.strip()
        if not account_id:
            raise ValueError("provider_account_id is required")
        if len(account_id) > 128:
            raise ValueError("provider_account_id exceeds 128 characters")
        request_id = provider_request_id.strip()
        if not request_id:
            raise ValueError("provider_request_id is required for a Credit receipt")
        if len(request_id) > 256:
            raise ValueError("provider_request_id exceeds 256 characters")
        occurred_at = _aware_utc(
            provider_occurred_at,
            field_name="provider_occurred_at",
        )
        model_id = model.strip()
        if not model_id:
            raise ValueError("model is required for a Credit receipt")
        if len(model_id) > 128:
            raise ValueError("model exceeds 128 characters")
        _validate_usage_shape(usage_kind, input_type)
        safe_tokens = int(total_tokens)
        safe_cost = int(cost_usd_ticks)
        if safe_tokens < 0 or safe_cost < 0:
            raise ValueError(
                "Credit receipt token and cost values must be non-negative"
            )
        if not provider_pricing_version.strip():
            raise ValueError("provider_pricing_version is required")
        scope = _scope_for_user(user_id)
        hash_payload = {
            "provider": provider_id,
            "provider_account_id": account_id,
            "provider_request_id": request_id,
            "provider_occurred_at": occurred_at.isoformat(),
            "model": model_id,
            "usage_kind": usage_kind,
            "input_type": input_type,
            "total_tokens": safe_tokens,
            "cost_usd_ticks": safe_cost,
            "provider_pricing_version": provider_pricing_version,
            "credit_pricing_version": CREDIT_PRICING_VERSION,
            "user_id": user_id,
            "billing_scope": scope,
            "payer_scope": "platform",
            "credential_source": "platform",
            "scenario": scenario,
            "run_id": run_id,
            "session_id": session_id,
        }
        return cls(
            provider=provider_id,  # type: ignore[arg-type]
            provider_account_id=account_id,
            provider_request_id=request_id,
            provider_occurred_at=occurred_at,
            attempt_id=attempt_id,
            model=model_id,
            usage_kind=usage_kind,
            input_type=input_type,
            total_tokens=safe_tokens,
            cost_usd_ticks=safe_cost,
            credit_microcredits=usd_ticks_to_credit_microcredits(safe_cost),
            provider_pricing_version=provider_pricing_version.strip(),
            user_id=user_id,
            billing_scope=scope,
            scenario=scenario,
            run_id=run_id,
            session_id=session_id,
            ai_usage_event_id=ai_usage_event_id,
            payload_hash=_payload_hash(hash_payload),
        )


@dataclass(frozen=True, slots=True)
class CreditCostReceipt:
    id: str
    provider: CreditProvider
    provider_account_id: str
    provider_request_id: str
    ai_usage_event_id: str
    credit_microcredits: int
    cost_usd_ticks: int
    payload_hash: str
    created_at: datetime | None = None
    inserted: bool = False


def _receipt_from_row(
    row: Mapping[str, Any],
    *,
    inserted: bool,
) -> CreditCostReceipt:
    return CreditCostReceipt(
        id=str(row["id"]),
        provider=str(row["provider"]),  # type: ignore[arg-type]
        provider_account_id=str(row["provider_account_id"]),
        provider_request_id=str(row["provider_request_id"]),
        ai_usage_event_id=str(row["ai_usage_event_id"]),
        credit_microcredits=int(row["credit_microcredits"]),
        cost_usd_ticks=int(row["cost_usd_ticks"]),
        payload_hash=str(row["payload_hash"]),
        created_at=row.get("created_at"),
        inserted=inserted,
    )


async def persist_credit_cost_receipt(
    session: AsyncSession,
    draft: CreditCostReceiptDraft,
) -> CreditCostReceipt:
    """Insert exactly once, returning the existing identical receipt on retry."""

    params = {
        "id": str(uuid4()),
        "provider": draft.provider,
        "provider_account_id": draft.provider_account_id,
        "provider_request_id": draft.provider_request_id,
        "provider_occurred_at": draft.provider_occurred_at,
        "attempt_id": draft.attempt_id,
        "model": draft.model,
        "usage_kind": draft.usage_kind,
        "input_type": draft.input_type,
        "total_tokens": draft.total_tokens,
        "cost_usd_ticks": draft.cost_usd_ticks,
        "credit_microcredits": draft.credit_microcredits,
        "credit_pricing_version": CREDIT_PRICING_VERSION,
        "provider_pricing_version": draft.provider_pricing_version,
        "user_id": draft.user_id,
        "billing_scope": draft.billing_scope,
        "scenario": draft.scenario,
        "run_id": draft.run_id,
        "session_id": draft.session_id,
        "ai_usage_event_id": draft.ai_usage_event_id,
        "payload_hash": draft.payload_hash,
    }
    inserted_row = (
        (
            await session.execute(
                text(
                    """
                    INSERT INTO credit_cost_receipts (
                        id, provider, provider_account_id, provider_request_id,
                        provider_occurred_at, attempt_id, model, usage_kind,
                        input_type, total_tokens, cost_usd_ticks,
                        credit_microcredits, credit_pricing_version,
                        provider_pricing_version, user_id, billing_scope,
                        payer_scope, credential_source, scenario, run_id,
                        session_id, ai_usage_event_id, payload_hash
                    ) VALUES (
                        :id, :provider, :provider_account_id, :provider_request_id,
                        :provider_occurred_at, :attempt_id, :model, :usage_kind,
                        :input_type, :total_tokens, :cost_usd_ticks,
                        :credit_microcredits, :credit_pricing_version,
                        :provider_pricing_version, :user_id, :billing_scope,
                        'platform', 'platform', :scenario, :run_id,
                        :session_id, :ai_usage_event_id, :payload_hash
                    )
                    ON CONFLICT (
                        provider,
                        provider_account_id,
                        provider_request_id
                    ) DO NOTHING
                    RETURNING id, provider, provider_account_id,
                              provider_request_id, ai_usage_event_id,
                              credit_microcredits, cost_usd_ticks,
                              payload_hash, created_at
                    """
                ),
                params,
            )
        )
        .mappings()
        .one_or_none()
    )
    if inserted_row is not None:
        return _receipt_from_row(inserted_row, inserted=True)

    existing = (
        (
            await session.execute(
                text(
                    """
                    SELECT id, provider, provider_account_id,
                           provider_request_id, ai_usage_event_id,
                           credit_microcredits, cost_usd_ticks, payload_hash,
                           created_at
                    FROM credit_cost_receipts
                    WHERE provider = :provider
                      AND provider_account_id = :provider_account_id
                      AND provider_request_id = :provider_request_id
                    FOR SHARE
                    """
                ),
                params,
            )
        )
        .mappings()
        .one()
    )
    if str(existing["payload_hash"]) != draft.payload_hash:
        raise CreditReceiptConflictError(
            "provider request id already has a different Credit cost receipt: "
            f"{draft.provider}/{draft.provider_account_id}/"
            f"{draft.provider_request_id}"
        )
    return _receipt_from_row(existing, inserted=False)


async def finalize_provider_usage_attempt(
    session: AsyncSession,
    *,
    attempt: ProviderUsageAttempt,
    receipt: CreditCostReceipt,
    provider_request_id: str,
    provider_occurred_at: datetime,
) -> AttemptStatus:
    """Bind an attempt to its immutable receipt inside the receipt transaction."""

    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT *
                    FROM provider_usage_attempts
                    WHERE id = :id
                    FOR UPDATE
                    """
                ),
                {"id": attempt.id},
            )
        )
        .mappings()
        .one()
    )
    if str(row["payload_hash"]) != attempt.payload_hash:
        raise ProviderAttemptConflictError(
            f"provider attempt payload changed before finalization: {attempt.id}"
        )
    existing_receipt_id = row.get("finalized_receipt_id")
    if existing_receipt_id is not None:
        if str(existing_receipt_id) != receipt.id:
            raise ProviderAttemptConflictError(
                f"provider attempt finalized with another receipt: {attempt.id}"
            )
        return str(row["status"])  # type: ignore[return-value]

    status: AttemptStatus = "finalized" if receipt.inserted else "deduplicated"
    await session.execute(
        text(
            """
            UPDATE provider_usage_attempts
            SET status = :status,
                provider_request_id = :provider_request_id,
                provider_occurred_at = :provider_occurred_at,
                finalized_receipt_id = :receipt_id,
                last_error_code = NULL,
                last_error_message = NULL,
                updated_at = now()
            WHERE id = :id
            """
        ),
        {
            "id": attempt.id,
            "status": status,
            "provider_request_id": provider_request_id,
            "provider_occurred_at": _aware_utc(
                provider_occurred_at,
                field_name="provider_occurred_at",
            ),
            "receipt_id": receipt.id,
        },
    )
    return status


@dataclass(frozen=True, slots=True)
class ProviderStatementLineDraft:
    external_line_id: str
    model: str | None
    usage_kind: CreditUsageKind | None
    input_type: CreditInputType | None
    gross_cost_usd_ticks: int
    provider_credit_usd_ticks: int
    net_cost_usd_ticks: int
    metadata: Mapping[str, Any]

    @classmethod
    def create(
        cls,
        *,
        external_line_id: str,
        gross_cost_usd_ticks: int,
        provider_credit_usd_ticks: int,
        net_cost_usd_ticks: int,
        model: str | None = None,
        usage_kind: CreditUsageKind | None = None,
        input_type: CreditInputType | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> ProviderStatementLineDraft:
        line_id = external_line_id.strip()
        if not line_id:
            raise ValueError("external_line_id is required")
        if len(line_id) > 256:
            raise ValueError("external_line_id exceeds 256 characters")
        if usage_kind is None and input_type is not None:
            raise ValueError("statement input_type requires usage_kind")
        if usage_kind is not None:
            _validate_usage_shape(usage_kind, input_type)
        gross = int(gross_cost_usd_ticks)
        credits = int(provider_credit_usd_ticks)
        net = int(net_cost_usd_ticks)
        if min(gross, credits, net) < 0:
            raise ValueError("statement line cost values must be non-negative")
        if credits > gross:
            raise ValueError("statement line credits cannot exceed gross cost")
        if abs((gross - credits) - net) > RECONCILIATION_TOLERANCE_USD_TICKS:
            raise ValueError(
                "statement line net cost must equal gross cost minus credits"
            )
        return cls(
            external_line_id=line_id,
            model=model.strip() if model and model.strip() else None,
            usage_kind=usage_kind,
            input_type=input_type,
            gross_cost_usd_ticks=gross,
            provider_credit_usd_ticks=credits,
            net_cost_usd_ticks=net,
            metadata=dict(metadata or {}),
        )

    def hash_payload(self) -> dict[str, Any]:
        return {
            "external_line_id": self.external_line_id,
            "model": self.model,
            "usage_kind": self.usage_kind,
            "input_type": self.input_type,
            "gross_cost_usd_ticks": self.gross_cost_usd_ticks,
            "provider_credit_usd_ticks": self.provider_credit_usd_ticks,
            "net_cost_usd_ticks": self.net_cost_usd_ticks,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class ProviderBillingStatementDraft:
    provider: CreditProvider
    provider_account_id: str
    billing_timezone: str
    period_start: date
    period_end: date
    external_statement_id: str
    revision: int
    source_digest: str
    supersedes_statement_id: str | None
    lines: tuple[ProviderStatementLineDraft, ...]
    gross_cost_usd_ticks: int
    provider_credit_usd_ticks: int
    net_cost_usd_ticks: int
    currency: str
    metadata: Mapping[str, Any]
    payload_hash: str

    @classmethod
    def create(
        cls,
        *,
        provider: str,
        provider_account_id: str,
        billing_timezone: str,
        period_start: date,
        period_end: date,
        external_statement_id: str,
        revision: int,
        source_digest: str,
        lines: Sequence[ProviderStatementLineDraft],
        supersedes_statement_id: str | None = None,
        currency: str = "USD",
        metadata: Mapping[str, Any] | None = None,
    ) -> ProviderBillingStatementDraft:
        provider_id = provider.strip().lower()
        if provider_id not in {"deepseek", "glm", "voyage"}:
            raise ValueError(f"unsupported billing provider: {provider!r}")
        account_id = provider_account_id.strip()
        if not account_id:
            raise ValueError("provider_account_id is required")
        if len(account_id) > 128:
            raise ValueError("provider_account_id exceeds 128 characters")
        if len(billing_timezone) > 64:
            raise ValueError("billing_timezone exceeds 64 characters")
        _billing_zone(billing_timezone)
        if period_end < period_start:
            raise ValueError("statement period_end must be on or after period_start")
        external_id = external_statement_id.strip()
        if not external_id:
            raise ValueError("external_statement_id is required")
        if len(external_id) > 256:
            raise ValueError("external_statement_id exceeds 256 characters")
        safe_revision = int(revision)
        if safe_revision < 1:
            raise ValueError("statement revision must be at least 1")
        if safe_revision == 1 and supersedes_statement_id is not None:
            raise ValueError("revision 1 cannot supersede another statement")
        if safe_revision > 1 and not supersedes_statement_id:
            raise ValueError("statement revisions after 1 must identify supersedes")
        digest = source_digest.strip().lower()
        if not _SOURCE_DIGEST_RE.fullmatch(digest):
            raise ValueError("source_digest must be a lowercase SHA-256 hex digest")
        currency_id = currency.strip().upper()
        if currency_id != "USD":
            raise ValueError("provider billing statements must be normalized to USD")
        canonical_lines = tuple(lines)
        if not canonical_lines:
            raise ValueError("provider billing statement requires at least one line")
        line_ids = [line.external_line_id for line in canonical_lines]
        if len(line_ids) != len(set(line_ids)):
            raise ValueError(
                "provider statement external_line_id values must be unique"
            )
        gross = sum(line.gross_cost_usd_ticks for line in canonical_lines)
        credits = sum(line.provider_credit_usd_ticks for line in canonical_lines)
        net = sum(line.net_cost_usd_ticks for line in canonical_lines)
        meta = dict(metadata or {})
        hash_payload = {
            "provider": provider_id,
            "provider_account_id": account_id,
            "billing_timezone": billing_timezone,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "external_statement_id": external_id,
            "revision": safe_revision,
            "source_digest": digest,
            "supersedes_statement_id": supersedes_statement_id,
            "lines": [line.hash_payload() for line in canonical_lines],
            "gross_cost_usd_ticks": gross,
            "provider_credit_usd_ticks": credits,
            "net_cost_usd_ticks": net,
            "currency": currency_id,
            "metadata": meta,
        }
        return cls(
            provider=provider_id,  # type: ignore[arg-type]
            provider_account_id=account_id,
            billing_timezone=billing_timezone,
            period_start=period_start,
            period_end=period_end,
            external_statement_id=external_id,
            revision=safe_revision,
            source_digest=digest,
            supersedes_statement_id=supersedes_statement_id,
            lines=canonical_lines,
            gross_cost_usd_ticks=gross,
            provider_credit_usd_ticks=credits,
            net_cost_usd_ticks=net,
            currency=currency_id,
            metadata=meta,
            payload_hash=_payload_hash(hash_payload),
        )


async def _load_statement_lines(
    session: AsyncSession,
    statement_id: str,
) -> list[dict[str, Any]]:
    rows = (
        (
            await session.execute(
                text(
                    """
                    SELECT *
                    FROM provider_billing_statement_lines
                    WHERE statement_id = :statement_id
                    ORDER BY external_line_id
                    """
                ),
                {"statement_id": statement_id},
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


async def record_provider_billing_statement(
    draft: ProviderBillingStatementDraft,
    *,
    imported_by: str,
) -> dict[str, Any]:
    """Import one canonical statement revision and its immutable line facts."""

    with ledger_database_role_scope("credit_admin"):
        async with session_scope() as session:
            await session.execute(
                text(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtextextended(:lock_identity, 0)
                    )
                    """
                ),
                {
                    "lock_identity": (
                        f"vestry-credit-statement:{draft.provider}:"
                        f"{draft.provider_account_id}"
                    )
                },
            )
            by_digest = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT *
                            FROM provider_billing_statements
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND source_digest = :source_digest
                            FOR SHARE
                            """
                        ),
                        {
                            "provider": draft.provider,
                            "provider_account_id": draft.provider_account_id,
                            "source_digest": draft.source_digest,
                        },
                    )
                )
                .mappings()
                .one_or_none()
            )
            if by_digest is not None:
                if str(by_digest["payload_hash"]) != draft.payload_hash:
                    raise ProviderStatementConflictError(
                        "provider source digest already belongs to another "
                        "statement payload"
                    )
                payload = dict(by_digest)
                payload["lines"] = await _load_statement_lines(
                    session,
                    str(by_digest["id"]),
                )
                payload["inserted"] = False
                return payload

            same_revision = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT *
                            FROM provider_billing_statements
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND external_statement_id = :external_statement_id
                              AND revision = :revision
                            FOR SHARE
                            """
                        ),
                        {
                            "provider": draft.provider,
                            "provider_account_id": draft.provider_account_id,
                            "external_statement_id": draft.external_statement_id,
                            "revision": draft.revision,
                        },
                    )
                )
                .mappings()
                .one_or_none()
            )
            if same_revision is not None:
                raise ProviderStatementConflictError(
                    "provider statement revision already exists with a "
                    "different source digest"
                )

            active_overlaps = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT *
                            FROM provider_billing_statements
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND statement_kind = 'invoice'
                              AND status = 'active'
                              AND period_start <= :period_end
                              AND period_end >= :period_start
                            FOR UPDATE
                            """
                        ),
                        {
                            "provider": draft.provider,
                            "provider_account_id": draft.provider_account_id,
                            "period_start": draft.period_start,
                            "period_end": draft.period_end,
                        },
                    )
                )
                .mappings()
                .all()
            )
            if draft.revision == 1:
                if active_overlaps:
                    raise ProviderStatementConflictError(
                        "an active provider invoice already overlaps this period"
                    )
            else:
                superseded = next(
                    (
                        row
                        for row in active_overlaps
                        if str(row["id"]) == draft.supersedes_statement_id
                    ),
                    None,
                )
                if superseded is None:
                    raise ProviderStatementConflictError(
                        "supersedes_statement_id is not the active overlapping invoice"
                    )
                if (
                    str(superseded["external_statement_id"])
                    != draft.external_statement_id
                    or int(superseded["revision"]) + 1 != draft.revision
                ):
                    raise ProviderStatementConflictError(
                        "statement revision must follow the active external invoice"
                    )
                other_overlaps = [
                    row
                    for row in active_overlaps
                    if str(row["id"]) != draft.supersedes_statement_id
                ]
                if other_overlaps:
                    raise ProviderStatementConflictError(
                        "statement revision overlaps another active invoice"
                    )
                await session.execute(
                    text(
                        """
                        UPDATE provider_billing_statements
                        SET status = 'superseded',
                            superseded_at = now()
                        WHERE id = :id
                          AND status = 'active'
                        """
                    ),
                    {"id": draft.supersedes_statement_id},
                )

            statement_id = str(uuid4())
            row = (
                (
                    await session.execute(
                        text(
                            """
                            INSERT INTO provider_billing_statements (
                                id, provider, provider_account_id,
                                billing_timezone, period_start, period_end,
                                external_statement_id, statement_kind, revision,
                                source_digest, status, supersedes_statement_id,
                                gross_cost_usd_ticks,
                                provider_credit_usd_ticks, net_cost_usd_ticks,
                                currency, metadata, payload_hash, imported_by
                            ) VALUES (
                                :id, :provider, :provider_account_id,
                                :billing_timezone, :period_start, :period_end,
                                :external_statement_id, 'invoice', :revision,
                                :source_digest, 'active', :supersedes_statement_id,
                                :gross_cost_usd_ticks,
                                :provider_credit_usd_ticks, :net_cost_usd_ticks,
                                :currency, CAST(:metadata AS jsonb),
                                :payload_hash, :imported_by
                            )
                            RETURNING *
                            """
                        ),
                        {
                            "id": statement_id,
                            "provider": draft.provider,
                            "provider_account_id": draft.provider_account_id,
                            "billing_timezone": draft.billing_timezone,
                            "period_start": draft.period_start,
                            "period_end": draft.period_end,
                            "external_statement_id": draft.external_statement_id,
                            "revision": draft.revision,
                            "source_digest": draft.source_digest,
                            "supersedes_statement_id": draft.supersedes_statement_id,
                            "gross_cost_usd_ticks": draft.gross_cost_usd_ticks,
                            "provider_credit_usd_ticks": (
                                draft.provider_credit_usd_ticks
                            ),
                            "net_cost_usd_ticks": draft.net_cost_usd_ticks,
                            "currency": draft.currency,
                            "metadata": json.dumps(
                                dict(draft.metadata),
                                ensure_ascii=False,
                                separators=(",", ":"),
                            ),
                            "payload_hash": draft.payload_hash,
                            "imported_by": imported_by,
                        },
                    )
                )
                .mappings()
                .one()
            )
            for line in draft.lines:
                await session.execute(
                    text(
                        """
                        INSERT INTO provider_billing_statement_lines (
                            id, statement_id, external_line_id, model,
                            usage_kind, input_type, gross_cost_usd_ticks,
                            provider_credit_usd_ticks, net_cost_usd_ticks,
                            metadata
                        ) VALUES (
                            :id, :statement_id, :external_line_id, :model,
                            :usage_kind, :input_type, :gross_cost_usd_ticks,
                            :provider_credit_usd_ticks, :net_cost_usd_ticks,
                            CAST(:metadata AS jsonb)
                        )
                        """
                    ),
                    {
                        "id": str(uuid4()),
                        "statement_id": statement_id,
                        **line.hash_payload(),
                        "metadata": json.dumps(
                            dict(line.metadata),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                    },
                )
            payload = dict(row)
            payload["lines"] = await _load_statement_lines(session, statement_id)
            payload["inserted"] = True
            return payload


def _period_utc_bounds(
    *,
    period_start: date,
    period_end: date,
    billing_timezone: str,
) -> tuple[datetime, datetime]:
    zone = _billing_zone(billing_timezone)
    start_local = datetime.combine(period_start, time.min, tzinfo=zone)
    end_local = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=zone)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


async def load_provider_reconciliation(
    *,
    provider: CreditProvider,
    provider_account_id: str,
    period_start: date,
    period_end: date,
    billing_timezone: str,
) -> dict[str, Any]:
    """Compare one exact active invoice with provider-occurrence Credit facts."""

    if period_end < period_start:
        raise ValueError("period_end must be on or after period_start")
    account_id = provider_account_id.strip()
    if not account_id:
        raise ValueError("provider_account_id is required")
    _billing_zone(billing_timezone)
    with ledger_database_role_scope("credit_admin"):
        async with session_scope() as session:
            statement = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT *
                            FROM provider_billing_statements
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND statement_kind = 'invoice'
                              AND status = 'active'
                              AND period_start = :period_start
                              AND period_end = :period_end
                            """
                        ),
                        {
                            "provider": provider,
                            "provider_account_id": account_id,
                            "period_start": period_start,
                            "period_end": period_end,
                        },
                    )
                )
                .mappings()
                .one_or_none()
            )
            effective_timezone = (
                str(statement["billing_timezone"])
                if statement is not None
                else billing_timezone
            )
            occurred_from, occurred_to = _period_utc_bounds(
                period_start=period_start,
                period_end=period_end,
                billing_timezone=effective_timezone,
            )
            query_params = {
                "provider": provider,
                "provider_account_id": account_id,
                "occurred_from": occurred_from,
                "occurred_to": occurred_to,
            }
            receipt_row = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT
                                COUNT(*)::bigint AS receipt_count,
                                COALESCE(SUM(cost_usd_ticks), 0)::bigint
                                    AS metered_gross_cost_usd_ticks,
                                COALESCE(SUM(credit_microcredits), 0)::bigint
                                    AS shadow_credit_microcredits,
                                COALESCE(SUM(total_tokens), 0)::bigint
                                    AS total_tokens
                            FROM credit_cost_receipts
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND provider_occurred_at >= :occurred_from
                              AND provider_occurred_at < :occurred_to
                            """
                        ),
                        query_params,
                    )
                )
                .mappings()
                .one()
            )
            attempt_row = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT
                                COUNT(*) FILTER (
                                    WHERE status IN ('started', 'uncertain')
                                )::bigint AS pending_attempt_count,
                                COUNT(*) FILTER (
                                    WHERE status = 'uncertain'
                                )::bigint AS uncertain_attempt_count
                            FROM provider_usage_attempts
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND COALESCE(
                                    provider_occurred_at,
                                    request_started_at
                                  ) >= :occurred_from
                              AND COALESCE(
                                    provider_occurred_at,
                                    request_started_at
                                  ) < :occurred_to
                            """
                        ),
                        query_params,
                    )
                )
                .mappings()
                .one()
            )
            breakdown_rows = (
                (
                    await session.execute(
                        text(
                            """
                            SELECT
                                model,
                                usage_kind,
                                input_type,
                                billing_scope,
                                COUNT(*)::bigint AS receipt_count,
                                COALESCE(SUM(total_tokens), 0)::bigint
                                    AS total_tokens,
                                COALESCE(SUM(cost_usd_ticks), 0)::bigint
                                    AS gross_cost_usd_ticks,
                                COALESCE(SUM(credit_microcredits), 0)::bigint
                                    AS shadow_credit_microcredits
                            FROM credit_cost_receipts
                            WHERE provider = :provider
                              AND provider_account_id = :provider_account_id
                              AND provider_occurred_at >= :occurred_from
                              AND provider_occurred_at < :occurred_to
                            GROUP BY model, usage_kind, input_type, billing_scope
                            ORDER BY gross_cost_usd_ticks DESC, model, input_type
                            """
                        ),
                        query_params,
                    )
                )
                .mappings()
                .all()
            )
            statement_lines = (
                await _load_statement_lines(session, str(statement["id"]))
                if statement is not None
                else []
            )

    metered_gross = int(receipt_row["metered_gross_cost_usd_ticks"] or 0)
    statement_gross = (
        int(statement["gross_cost_usd_ticks"]) if statement is not None else 0
    )
    gross_delta = statement_gross - metered_gross
    pending_attempt_count = int(attempt_row["pending_attempt_count"] or 0)
    if statement is None:
        status: ReconciliationStatus = "missing_statement"
    elif pending_attempt_count:
        status = "pending_attempts"
    elif abs(gross_delta) <= RECONCILIATION_TOLERANCE_USD_TICKS:
        status = "matched"
    else:
        status = "mismatch"
    statement_payloads: list[dict[str, Any]] = []
    if statement is not None:
        statement_payloads.append(
            {
                "id": str(statement["id"]),
                "provider_account_id": str(statement["provider_account_id"]),
                "billing_timezone": str(statement["billing_timezone"]),
                "period_start": statement["period_start"].isoformat(),
                "period_end": statement["period_end"].isoformat(),
                "external_statement_id": str(statement["external_statement_id"]),
                "revision": int(statement["revision"]),
                "source_digest": str(statement["source_digest"]),
                "supersedes_statement_id": (
                    str(statement["supersedes_statement_id"])
                    if statement["supersedes_statement_id"] is not None
                    else None
                ),
                "gross_cost_usd_ticks": int(statement["gross_cost_usd_ticks"]),
                "provider_credit_usd_ticks": int(
                    statement["provider_credit_usd_ticks"]
                ),
                "net_cost_usd_ticks": int(statement["net_cost_usd_ticks"]),
                "imported_by": str(statement["imported_by"]),
                "created_at": statement["created_at"].isoformat(),
                "lines": [
                    {
                        **dict(line),
                        "id": str(line["id"]),
                        "statement_id": str(line["statement_id"]),
                        "created_at": line["created_at"].isoformat(),
                    }
                    for line in statement_lines
                ],
            }
        )
    return {
        "provider": provider,
        "provider_account_id": account_id,
        "billing_timezone": effective_timezone,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "occurred_from": occurred_from.isoformat(),
        "occurred_to": occurred_to.isoformat(),
        "status": status,
        "receipt_count": int(receipt_row["receipt_count"] or 0),
        "statement_count": 1 if statement is not None else 0,
        "pending_attempt_count": pending_attempt_count,
        "uncertain_attempt_count": int(attempt_row["uncertain_attempt_count"] or 0),
        "total_tokens": int(receipt_row["total_tokens"] or 0),
        "shadow_credit_microcredits": int(
            receipt_row["shadow_credit_microcredits"] or 0
        ),
        "metered_gross_cost_usd_ticks": metered_gross,
        "statement_gross_cost_usd_ticks": statement_gross,
        "provider_credit_usd_ticks": (
            int(statement["provider_credit_usd_ticks"]) if statement is not None else 0
        ),
        "statement_net_cost_usd_ticks": (
            int(statement["net_cost_usd_ticks"]) if statement is not None else 0
        ),
        "gross_delta_usd_ticks": gross_delta,
        "tolerance_usd_ticks": RECONCILIATION_TOLERANCE_USD_TICKS,
        "breakdown": [
            {
                "model": str(row["model"]),
                "usage_kind": str(row["usage_kind"]),
                "input_type": row["input_type"],
                "billing_scope": str(row["billing_scope"]),
                "receipt_count": int(row["receipt_count"] or 0),
                "total_tokens": int(row["total_tokens"] or 0),
                "gross_cost_usd_ticks": int(row["gross_cost_usd_ticks"] or 0),
                "shadow_credit_microcredits": int(
                    row["shadow_credit_microcredits"] or 0
                ),
            }
            for row in breakdown_rows
        ],
        "statements": statement_payloads,
    }


__all__ = [
    "CREDIT_PRICING_VERSION",
    "CreditCostReceipt",
    "CreditCostReceiptDraft",
    "CreditInputType",
    "CreditProvider",
    "CreditReceiptConflictError",
    "CreditUsageKind",
    "ProviderAttemptConflictError",
    "ProviderBillingStatementDraft",
    "ProviderStatementConflictError",
    "ProviderStatementLineDraft",
    "ProviderUsageAttempt",
    "canonical_source_digest",
    "finalize_provider_usage_attempt",
    "load_provider_reconciliation",
    "mark_provider_usage_attempt_uncertain",
    "persist_credit_cost_receipt",
    "record_provider_billing_statement",
    "start_provider_usage_attempt",
    "usd_decimal_to_ticks",
    "usd_ticks_to_credit_microcredits",
    "usd_ticks_to_decimal_string",
]
