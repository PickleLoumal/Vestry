"""Admin endpoints for canonical provider statements and Credit reconciliation."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.config import settings
from vestry.infrastructure.credit_costs import (
    ProviderBillingStatementDraft,
    ProviderStatementConflictError,
    ProviderStatementLineDraft,
    load_provider_reconciliation,
    record_provider_billing_statement,
    usd_decimal_to_ticks,
    usd_ticks_to_decimal_string,
)
from vestry.presentation.dependencies.auth import (
    AdminPrincipal,
    require_csrf_header,
    verify_admin_principal,
)

router = APIRouter(
    prefix="/admin/credit-billing",
    tags=["Admin", "Credit Billing"],
    dependencies=[Depends(verify_admin_principal)],
)

Provider = Literal["deepseek", "glm", "voyage"]
UsageKind = Literal["inference", "embedding"]
InputType = Literal["query", "document"]


class _BillingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProviderStatementLineRequest(_BillingModel):
    external_line_id: str = Field(min_length=1, max_length=256)
    model: str | None = Field(default=None, max_length=160)
    usage_kind: UsageKind | None = None
    input_type: InputType | None = None
    gross_cost_usd: Decimal = Field(ge=0)
    provider_credit_usd: Decimal = Field(default=Decimal("0"), ge=0)
    net_cost_usd: Decimal = Field(ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProviderStatementRequest(_BillingModel):
    provider: Provider
    provider_account_id: str | None = Field(default=None, max_length=128)
    billing_timezone: str | None = Field(default=None, max_length=64)
    period_start: date
    period_end: date
    external_statement_id: str = Field(min_length=1, max_length=256)
    revision: int = Field(default=1, ge=1)
    source_digest: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )
    supersedes_statement_id: UUID | None = None
    lines: list[ProviderStatementLineRequest] = Field(min_length=1)
    currency: Literal["USD"] = "USD"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_period(self) -> ProviderStatementRequest:
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        return self


class ProviderStatementLineResponse(_BillingModel):
    id: UUID
    statement_id: UUID
    external_line_id: str
    model: str | None = None
    usage_kind: UsageKind | None = None
    input_type: InputType | None = None
    gross_cost_usd_ticks: int = Field(ge=0)
    provider_credit_usd_ticks: int = Field(ge=0)
    net_cost_usd_ticks: int = Field(ge=0)
    metadata: dict[str, Any]
    created_at: datetime


class ProviderStatementResponse(_BillingModel):
    id: UUID
    provider: Provider
    provider_account_id: str
    billing_timezone: str
    period_start: date
    period_end: date
    external_statement_id: str
    revision: int = Field(ge=1)
    source_digest: str
    status: Literal["active", "superseded"]
    supersedes_statement_id: UUID | None = None
    superseded_at: datetime | None = None
    gross_cost_usd_ticks: int
    provider_credit_usd_ticks: int
    net_cost_usd_ticks: int
    gross_cost_usd: str
    provider_credit_usd: str
    net_cost_usd: str
    currency: Literal["USD"]
    payload_hash: str
    metadata: dict[str, Any]
    imported_by: str
    created_at: datetime
    lines: list[ProviderStatementLineResponse]
    inserted: bool


class ReconciliationBreakdownRow(_BillingModel):
    model: str
    usage_kind: UsageKind
    input_type: InputType | None = None
    billing_scope: Literal["user", "platform"]
    receipt_count: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    gross_cost_usd_ticks: int = Field(ge=0)
    shadow_credit_microcredits: int = Field(ge=0)


class ReconciledStatementRow(_BillingModel):
    id: UUID
    provider_account_id: str
    billing_timezone: str
    period_start: date
    period_end: date
    external_statement_id: str
    revision: int = Field(ge=1)
    source_digest: str
    supersedes_statement_id: UUID | None = None
    gross_cost_usd_ticks: int = Field(ge=0)
    provider_credit_usd_ticks: int = Field(ge=0)
    net_cost_usd_ticks: int = Field(ge=0)
    imported_by: str
    created_at: datetime
    lines: list[ProviderStatementLineResponse]


class ProviderReconciliationResponse(_BillingModel):
    provider: Provider
    provider_account_id: str
    billing_timezone: str
    period_start: date
    period_end: date
    occurred_from: datetime
    occurred_to: datetime
    status: Literal[
        "matched",
        "mismatch",
        "missing_statement",
        "pending_attempts",
    ]
    receipt_count: int = Field(ge=0)
    statement_count: int = Field(ge=0)
    pending_attempt_count: int = Field(ge=0)
    uncertain_attempt_count: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    shadow_credit_microcredits: int = Field(ge=0)
    metered_gross_cost_usd_ticks: int = Field(ge=0)
    statement_gross_cost_usd_ticks: int = Field(ge=0)
    provider_credit_usd_ticks: int = Field(ge=0)
    statement_net_cost_usd_ticks: int = Field(ge=0)
    gross_delta_usd_ticks: int
    tolerance_usd_ticks: int = Field(ge=0)
    metered_gross_cost_usd: str
    statement_gross_cost_usd: str
    provider_credit_usd: str
    statement_net_cost_usd: str
    gross_delta_usd: str
    breakdown: list[ReconciliationBreakdownRow]
    statements: list[ReconciledStatementRow]


def _provider_defaults(provider: Provider) -> tuple[str, str]:
    if provider == "deepseek":
        return (
            settings.deepseek_provider_account_id,
            settings.deepseek_provider_billing_timezone,
        )
    if provider == "glm":
        return (
            settings.glm_provider_account_id,
            settings.glm_provider_billing_timezone,
        )
    return (
        settings.voyage_provider_account_id,
        settings.voyage_provider_billing_timezone,
    )


def _statement_response(row: dict[str, Any]) -> ProviderStatementResponse:
    payload = dict(row)
    for key in (
        "gross_cost_usd_ticks",
        "provider_credit_usd_ticks",
        "net_cost_usd_ticks",
    ):
        payload[key] = int(payload[key])
    payload.update(
        {
            "gross_cost_usd": usd_ticks_to_decimal_string(
                payload["gross_cost_usd_ticks"]
            ),
            "provider_credit_usd": usd_ticks_to_decimal_string(
                payload["provider_credit_usd_ticks"]
            ),
            "net_cost_usd": usd_ticks_to_decimal_string(payload["net_cost_usd_ticks"]),
        }
    )
    return ProviderStatementResponse.model_validate(payload)


@router.post(
    "/statements",
    response_model=ProviderStatementResponse,
    dependencies=[Depends(require_csrf_header)],
)
async def import_provider_statement(
    request: ProviderStatementRequest,
    principal: Annotated[AdminPrincipal, Depends(verify_admin_principal)],
) -> ProviderStatementResponse:
    default_account_id, default_timezone = _provider_defaults(request.provider)
    try:
        lines = [
            ProviderStatementLineDraft.create(
                external_line_id=line.external_line_id,
                model=line.model,
                usage_kind=line.usage_kind,
                input_type=line.input_type,
                gross_cost_usd_ticks=usd_decimal_to_ticks(line.gross_cost_usd),
                provider_credit_usd_ticks=usd_decimal_to_ticks(
                    line.provider_credit_usd
                ),
                net_cost_usd_ticks=usd_decimal_to_ticks(line.net_cost_usd),
                metadata=line.metadata,
            )
            for line in request.lines
        ]
        draft = ProviderBillingStatementDraft.create(
            provider=request.provider,
            provider_account_id=(request.provider_account_id or default_account_id),
            billing_timezone=request.billing_timezone or default_timezone,
            period_start=request.period_start,
            period_end=request.period_end,
            external_statement_id=request.external_statement_id,
            revision=request.revision,
            source_digest=request.source_digest,
            supersedes_statement_id=(
                str(request.supersedes_statement_id)
                if request.supersedes_statement_id is not None
                else None
            ),
            lines=lines,
            currency=request.currency,
            metadata=request.metadata,
        )
        row = await record_provider_billing_statement(
            draft,
            imported_by=principal.sub,
        )
    except ProviderStatementConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _statement_response(row)


@router.get("/reconciliation", response_model=ProviderReconciliationResponse)
async def get_provider_reconciliation(
    provider: Annotated[Provider, Query()],
    period_start: Annotated[date, Query()],
    period_end: Annotated[date, Query()],
    provider_account_id: Annotated[str | None, Query()] = None,
    billing_timezone: Annotated[str | None, Query()] = None,
) -> ProviderReconciliationResponse:
    default_account_id, default_timezone = _provider_defaults(provider)
    try:
        payload = await load_provider_reconciliation(
            provider=provider,
            provider_account_id=provider_account_id or default_account_id,
            period_start=period_start,
            period_end=period_end,
            billing_timezone=billing_timezone or default_timezone,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    payload.update(
        {
            "metered_gross_cost_usd": usd_ticks_to_decimal_string(
                payload["metered_gross_cost_usd_ticks"]
            ),
            "statement_gross_cost_usd": usd_ticks_to_decimal_string(
                payload["statement_gross_cost_usd_ticks"]
            ),
            "provider_credit_usd": usd_ticks_to_decimal_string(
                payload["provider_credit_usd_ticks"]
            ),
            "statement_net_cost_usd": usd_ticks_to_decimal_string(
                payload["statement_net_cost_usd_ticks"]
            ),
            "gross_delta_usd": (
                ("-" if payload["gross_delta_usd_ticks"] < 0 else "")
                + usd_ticks_to_decimal_string(abs(payload["gross_delta_usd_ticks"]))
            ),
        }
    )
    return ProviderReconciliationResponse.model_validate(payload)
