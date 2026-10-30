"""Snapshot-scoped, evidence-grounded Dream profile consolidation."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal
from uuid import UUID, uuid5

import asyncpg

from vestry.application.services.dream_profile_document import (
    DreamProfileDocument,
    DreamProfileDocumentChange,
    DreamProfileOperation,
    canonical_text_hash,
    normalize_dream_operations,
)
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.canonical_json import canonical_json_hash
from vestry.domain.financial_metrics import SavingsRate
from vestry.infrastructure.runtime_store.dream_profile import (
    DreamProfileBlock,
    DreamProfileConflictError,
    DreamProfileService,
)
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.db import ledger_read_snapshot_scope
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.market.tools import MarketDataProvider

DreamEvaluationDecision = Literal["update", "no_change", "blocked"]
DreamEvaluationStatus = Literal["planned", "recorded", "committed"]
DreamCommitIssueCode = Literal[
    "snapshot_not_found",
    "stale_profile_revision",
    "concurrent_revision",
]
DreamProfileMaintenanceReason = Literal[
    "deduplicate",
    "remove_stale",
    "narrow_claim",
    "restructure",
]

_DREAM_EVALUATION_NAMESPACE = UUID("ab57fe96-04cf-46cc-8c86-44ed1ee263ce")


def _required_financial_float(
    payload: dict[str, Any],
    key: str,
    *,
    context: str,
) -> float:
    value = payload.get(key)
    if value is None or isinstance(value, bool):
        raise RuntimeError(f"{context} {key} is missing")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{context} {key} is not numeric") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"{context} {key} is not finite")
    return number


class DreamEvaluationNotFoundError(LookupError):
    """Raised when an evaluation does not belong to the active Dream owner."""


class DreamEvaluationStateError(RuntimeError):
    """Raised when an evaluation cannot transition to the requested state."""


@dataclass(frozen=True, slots=True)
class DreamContextSection:
    key: str
    availability: Literal["available", "unavailable"]
    source: str
    as_of: str
    observed_at: datetime
    value: Any = None
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "availability": self.availability,
            "source": self.source,
            "as_of": self.as_of,
            "observed_at": self.observed_at.isoformat(),
            "value": _json_value(self.value),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class DreamContextSnapshot:
    user_id: str
    ledger_id: str
    as_of: str
    timezone: str
    observed_at: datetime
    sections: tuple[DreamContextSection, ...]

    @property
    def available_keys(self) -> frozenset[str]:
        return frozenset(
            section.key
            for section in self.sections
            if section.availability == "available"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "ledger_id": self.ledger_id,
            "as_of": self.as_of,
            "timezone": self.timezone,
            "observed_at": self.observed_at.isoformat(),
            "sections": {section.key: section.to_dict() for section in self.sections},
        }


@dataclass(frozen=True, slots=True)
class DreamProfileEvaluation:
    id: UUID
    user_id: str
    base_revision_id: UUID | None
    base_revision_no: int
    decision: DreamEvaluationDecision
    status: DreamEvaluationStatus
    candidate_title: str | None
    candidate_content_markdown: str | None
    evaluated_claims: tuple[str, ...]
    conflicts: tuple[str, ...]
    stale_claims: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    context_snapshot: dict[str, Any]
    snapshot_id: str | None
    change_set_hash: str | None
    operations: tuple[dict[str, Any], ...]
    automation_id: str | None
    automation_run_id: str | None
    automation_attempt_id: str | None
    committed_revision_id: UUID | None
    created_at: datetime
    committed_at: datetime | None


@dataclass(frozen=True, slots=True)
class DreamConsolidationSnapshot:
    snapshot_id: str
    profile: DreamProfileBlock
    document: DreamProfileDocument
    context: DreamContextSnapshot
    context_fingerprint: str

    def to_storage_dict(self) -> dict[str, Any]:
        """Serialize the complete immutable input needed by a later commit."""

        return {
            "schema_version": 1,
            "snapshot_id": self.snapshot_id,
            "profile": {
                "user_id": self.profile.user_id,
                "title": self.profile.title,
                "content_markdown": self.profile.content_markdown,
                "current_revision_id": (
                    str(self.profile.current_revision_id)
                    if self.profile.current_revision_id is not None
                    else None
                ),
                "current_revision_no": self.profile.current_revision_no or 0,
                "exists": self.profile.exists,
            },
            "context": self.context.to_dict(),
            "context_fingerprint": self.context_fingerprint,
        }

    def to_dict(self) -> dict[str, Any]:
        context_payload = self.context.to_dict()
        context_payload.pop("user_id", None)
        context_payload.pop("ledger_id", None)
        unavailable_count = sum(
            section.availability == "unavailable" for section in self.context.sections
        )
        if unavailable_count == 0:
            availability = "available"
        elif unavailable_count == len(self.context.sections):
            availability = "unavailable"
        else:
            availability = "partial"
        currency_candidates: set[str] = set()
        for section in self.context.sections:
            if section.availability != "available" or not isinstance(
                section.value, dict
            ):
                continue
            raw_currency = (
                section.value.get("reporting_currency")
                if section.key == "financial_position"
                else section.value.get("currency")
                if section.key == "budget_plan"
                else None
            )
            normalized_currency = str(raw_currency or "").strip().upper()
            if normalized_currency:
                currency_candidates.add(normalized_currency)
        if len(currency_candidates) > 1:
            raise RuntimeError("Dream context reporting currencies disagree")
        reporting_currency = next(iter(currency_candidates), None)
        query_scope = scope_payload_with_fingerprint(
            {
                "ledger_id": self.context.ledger_id,
                "entity_scope": f"ledger:{self.context.ledger_id}",
                "as_of": self.context.as_of,
                "timezone": self.context.timezone,
                "reporting_currency": reporting_currency,
                "source_types": [section.source for section in self.context.sections],
            }
        )
        return {
            "schema_version": 3,
            "snapshot_id": self.snapshot_id,
            "availability": availability,
            "profile": {
                "title": self.profile.title,
                "title_hash": self.document.title_hash,
                "current_revision_id": (
                    str(self.profile.current_revision_id)
                    if self.profile.current_revision_id is not None
                    else None
                ),
                "current_revision_no": self.profile.current_revision_no or 0,
                "exists": self.profile.exists,
                "document_hash": self.document.document_hash,
                "blocks": [block.to_dict() for block in self.document.blocks],
            },
            "context": context_payload,
            "context_fingerprint": self.context_fingerprint,
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
        }


@dataclass(frozen=True, slots=True)
class DreamCommitIssue:
    code: DreamCommitIssueCode
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True, slots=True)
class DreamOperationBasis:
    """One explicit reason why a snapshot-scoped profile edit is justified."""

    kind: Literal["snapshot_evidence", "profile_maintenance"]
    refs: tuple[str, ...] = ()
    reason: DreamProfileMaintenanceReason | None = None

    def to_dict(self) -> dict[str, Any]:
        if self.kind == "snapshot_evidence":
            return {"kind": self.kind, "refs": list(self.refs)}
        return {"kind": self.kind, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class DreamConsolidationOperation:
    operation: DreamProfileOperation
    basis: DreamOperationBasis

    def to_dict(self) -> dict[str, Any]:
        return {**self.operation.to_dict(), "basis": self.basis.to_dict()}


@dataclass(frozen=True, slots=True)
class DreamCommitResult:
    decision: DreamEvaluationDecision
    created_revision: bool
    profile: DreamProfileBlock
    evaluation: DreamProfileEvaluation | None = None
    conflicts: tuple[DreamCommitIssue, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "created_revision": self.created_revision,
            "evaluation_id": (
                str(self.evaluation.id) if self.evaluation is not None else None
            ),
            "committed_revision_id": (
                str(self.evaluation.committed_revision_id)
                if self.evaluation is not None
                and self.evaluation.committed_revision_id is not None
                else None
            ),
            "conflicts": [issue.to_dict() for issue in self.conflicts],
            "profile": {
                "title": self.profile.title,
                "current_revision_id": (
                    str(self.profile.current_revision_id)
                    if self.profile.current_revision_id is not None
                    else None
                ),
                "current_revision_no": self.profile.current_revision_no or 0,
                "document_hash": canonical_text_hash(self.profile.content_markdown),
                "exists": self.profile.exists,
            },
        }


class DreamContextReader:
    """Read the current ledger facts allowed to influence a Dream profile."""

    def __init__(self, *, market_data_provider: MarketDataProvider) -> None:
        self._market_data_provider = market_data_provider

    async def read(self, *, user_id: str) -> DreamContextSnapshot:
        observed_at = datetime.now(UTC)
        timezone_name = normalize_timezone_name(get_actor_timezone())
        as_of_date = ledger_business_date()
        keys = ("financial_position", "budget_plan", "installments", "goals")
        sources = (
            "ledger.analytics",
            "ledger.budget_plan",
            "ledger.installments",
            "ledger.goals",
        )
        async with ledger_read_snapshot_scope() as session:
            ledger_id = await LedgerAnalyticsRepository(
                market_data_provider=self._market_data_provider, owner_user_id=user_id
            ).resolved_ledger_id()
            readers = (
                self._financial_position,
                self._budget_plan,
                self._installments,
                self._goals,
            )
            results: list[Any | BaseException] = []
            for reader in readers:
                try:
                    async with session.begin_nested():
                        result = await reader(
                            user_id=user_id,
                            ledger_id=ledger_id,
                            as_of_date=as_of_date,
                        )
                except Exception as exc:
                    results.append(exc)
                else:
                    results.append(result)
        sections: list[DreamContextSection] = []
        for key, source, result in zip(keys, sources, results, strict=True):
            if isinstance(result, BaseException):
                sections.append(
                    DreamContextSection(
                        key=key,
                        availability="unavailable",
                        source=source,
                        as_of=as_of_date.isoformat(),
                        observed_at=observed_at,
                        reason=_safe_error_reason(result),
                    )
                )
                continue
            sections.append(
                DreamContextSection(
                    key=key,
                    availability="available",
                    source=source,
                    as_of=as_of_date.isoformat(),
                    observed_at=observed_at,
                    value=result,
                )
            )
        return DreamContextSnapshot(
            user_id=user_id,
            ledger_id=ledger_id,
            as_of=as_of_date.isoformat(),
            timezone=timezone_name,
            observed_at=observed_at,
            sections=tuple(sections),
        )

    async def _financial_position(
        self, *, user_id: str, ledger_id: str, as_of_date: date
    ) -> dict[str, Any]:
        repository = LedgerAnalyticsRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=user_id,
        )
        scope = FinancialAnalysisScope.create(
            ledger_id=await repository.resolved_ledger_id(),
            reporting_currency=await repository.get_reporting_currency(),
            window=CashFlowWindow.resolve(
                months=3,
                mode=CashFlowWindowMode.COMPLETE_MONTHS,
                as_of=as_of_date,
            ),
        )
        cash_flow = await repository.get_monthly_cashflow(scope=scope)
        count = len(cash_flow)
        average_income = (
            sum(
                _required_financial_float(row, "income", context="cash-flow row")
                for row in cash_flow
            )
            / count
            if count
            else None
        )
        average_expense = (
            sum(
                _required_financial_float(row, "expense", context="cash-flow row")
                for row in cash_flow
            )
            / count
            if count
            else None
        )
        average_net = (
            sum(
                _required_financial_float(row, "net", context="cash-flow row")
                for row in cash_flow
            )
            / count
            if count
            else None
        )
        savings_rate = (
            SavingsRate.from_flows(net=average_net, income=average_income).rounded()
            if average_net is not None and average_income is not None
            else {
                "savings_rate_ratio": None,
                "savings_rate_percent": None,
            }
        )
        net_worth = await repository.get_net_worth(
            avg_monthly_expense=(
                average_expense
                if average_expense is not None and average_expense > 0
                else None
            )
        )
        structure = dict(net_worth.get("financial_structure") or {})
        return {
            "reporting_currency": net_worth.get("reporting_currency"),
            "total_assets": net_worth.get("total_assets"),
            "total_liabilities": net_worth.get("total_liabilities"),
            "net_worth": net_worth.get("net_worth"),
            "liquid_assets": structure.get("liquid_assets"),
            "installment_commitments": structure.get("installment_commitments"),
            "liquidity_coverage": structure.get("liquidity_coverage"),
            "cash_flow_window": {
                "mode": CashFlowWindowMode.COMPLETE_MONTHS.value,
                "months": 3,
                "periods": [row.get("period") for row in cash_flow],
            },
            "cash_flow_availability": "available" if cash_flow else "empty",
            "average_income": (
                round(average_income, 2) if average_income is not None else None
            ),
            "average_expense": (
                round(average_expense, 2) if average_expense is not None else None
            ),
            "average_net": (round(average_net, 2) if average_net is not None else None),
            **savings_rate,
        }

    async def _budget_plan(
        self, *, user_id: str, ledger_id: str, as_of_date: date
    ) -> dict[str, Any]:
        month = f"{as_of_date.year}-{as_of_date.month:02d}"
        plan = await LedgerBudgetRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=user_id,
        ).get_plan(
            month=month,
            as_of_date=as_of_date,
        )
        return {
            "month": month,
            "availability": plan.get("availability"),
            "currency": plan.get("currency"),
            "total_amount": plan.get("total_amount"),
            "source_type": plan.get("source_type"),
            "effective_month": plan.get("effective_month"),
            "has_effective_plan": plan.get("availability") == "available",
            "categories": _stable_json_items(plan.get("categories"))[:100],
            "tags": _stable_json_items(plan.get("tags"))[:100],
        }

    async def _installments(
        self, *, user_id: str, ledger_id: str, as_of_date: date
    ) -> dict[str, Any]:
        del as_of_date
        rows = await LedgerInstallmentRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=user_id,
        ).list(active_only=False)
        stable_rows = _stable_json_items(rows)[:100]
        items_payload: list[dict[str, Any]] = []
        for row in stable_rows:
            if not isinstance(row, dict):
                continue
            total = row.get("installments_total")
            paid = row.get("installments_paid")
            remaining = (
                max(0, int(total) - int(paid))
                if total is not None and paid is not None
                else None
            )
            items_payload.append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "status": row.get("status"),
                    "currency": row.get("currency"),
                    "installments_total": total,
                    "installments_paid": paid,
                    "next_due_date": row.get("next_due_date"),
                    "total_amount": row.get("total_amount"),
                    "remaining_payments": remaining,
                }
            )
        items = _stable_json_items(items_payload)
        return {
            "active_count": sum(1 for item in items if item["status"] == "active"),
            "settled_count": sum(1 for item in items if item["status"] != "active"),
            "items": items,
        }

    async def _goals(
        self, *, user_id: str, ledger_id: str, as_of_date: date
    ) -> dict[str, Any]:
        del as_of_date
        rows = await LedgerGoalRepository(
            ledger_id=ledger_id,
            market_data_provider=self._market_data_provider,
            owner_user_id=user_id,
        ).list(lifecycle_states=("draft", "active", "paused", "archived"))
        stable_rows = _stable_json_items(rows)[:100]
        items = _stable_json_items(
            [
                {
                    "id": row.get("id"),
                    "lifecycle_state": row.get("lifecycle_state"),
                    "definition": row.get("definition"),
                    "assessment": row.get("assessment"),
                    "funding": row.get("funding"),
                }
                for row in stable_rows
                if isinstance(row, dict)
            ]
        )
        return {
            "active_count": sum(
                1 for item in items if item["lifecycle_state"] == "active"
            ),
            "items": items,
        }


class DreamConsolidationService:
    """Own Dream snapshots, validation, idempotency, and atomic commits."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        memory_service: Any,
        profile_service: DreamProfileService,
        context_reader: DreamContextReader | None = None,
    ) -> None:
        self._memory = memory_service
        self._profiles = profile_service
        self._context_reader = context_reader or DreamContextReader(
            market_data_provider=market_data_provider
        )

    async def snapshot(self, *, user_id: str) -> DreamConsolidationSnapshot:
        """Issue one immutable profile-and-context input for a later commit."""

        profile, context = await asyncio.gather(
            self._profiles.get_current(user_id=user_id),
            self._context_reader.read(user_id=user_id),
        )
        snapshot = _build_consolidation_snapshot(profile=profile, context=context)
        await self._profiles.save_consolidation_snapshot(
            user_id=user_id,
            snapshot_id=snapshot.snapshot_id,
            base_revision_id=profile.current_revision_id,
            payload=snapshot.to_storage_dict(),
        )
        return snapshot

    async def get_evaluation(
        self,
        *,
        user_id: str,
        evaluation_id: UUID,
    ) -> DreamProfileEvaluation | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT evaluation.*,
                       COALESCE(
                           snapshot.payload->'context',
                           evaluation.context_snapshot
                       ) AS issued_context_snapshot
                FROM rag_dream_profile_evaluations AS evaluation
                LEFT JOIN rag_dream_consolidation_snapshots AS snapshot
                  ON snapshot.user_id = evaluation.user_id
                 AND snapshot.snapshot_id = evaluation.snapshot_id
                WHERE evaluation.user_id = $1 AND evaluation.id = $2
                """,
                user_id,
                evaluation_id,
            )
        return self._row_to_evaluation(row) if row is not None else None

    async def commit(
        self,
        *,
        user_id: str,
        snapshot_id: str,
        operations: Any,
        automation_id: str | None = None,
        automation_run_id: str | None = None,
        automation_attempt_id: str | None = None,
    ) -> DreamCommitResult:
        normalized_snapshot_id = str(snapshot_id or "").strip()
        if len(normalized_snapshot_id) != 64 or any(
            character not in "0123456789abcdef" for character in normalized_snapshot_id
        ):
            raise ValueError("snapshot_id must be a SHA-256 hex digest")
        normalized_operations = _normalize_consolidation_operations(operations)
        change_set_payload = {
            "schema_version": 4,
            "snapshot_id": normalized_snapshot_id,
            "operations": [operation.to_dict() for operation in normalized_operations],
        }
        change_set_hash = canonical_json_hash(change_set_payload)
        existing = await self._get_evaluation_by_change_set(
            user_id=user_id,
            change_set_hash=change_set_hash,
        )
        if existing is not None and existing.status in {"recorded", "committed"}:
            return DreamCommitResult(
                decision=existing.decision,
                created_revision=existing.status == "committed",
                evaluation=existing,
                profile=_profile_from_evaluation(existing),
            )

        stored = await self._profiles.get_consolidation_snapshot(
            user_id=user_id,
            snapshot_id=normalized_snapshot_id,
        )
        latest_profile = await self._profiles.get_current(user_id=user_id)
        if stored is None:
            return DreamCommitResult(
                decision="blocked",
                created_revision=False,
                profile=latest_profile,
                conflicts=(
                    DreamCommitIssue(
                        code="snapshot_not_found",
                        message="Dream snapshot was not issued for this owner",
                    ),
                ),
            )
        issued = _consolidation_snapshot_from_storage(
            stored.payload,
            expected_user_id=user_id,
            expected_snapshot_id=normalized_snapshot_id,
        )
        base_revision_id = issued.profile.current_revision_id
        if latest_profile.current_revision_id != base_revision_id:
            return DreamCommitResult(
                decision="blocked",
                created_revision=False,
                profile=latest_profile,
                conflicts=(
                    DreamCommitIssue(
                        code="stale_profile_revision",
                        message=(
                            "Dream profile changed after this snapshot was issued; "
                            "read a new snapshot before retrying"
                        ),
                    ),
                ),
            )

        change = issued.document.apply(
            [operation.operation.to_dict() for operation in normalized_operations]
        )
        _validate_operation_bases(normalized_operations, context=issued.context)
        evidence_refs = sorted(
            {
                reference
                for item in normalized_operations
                for reference in item.basis.refs
            }
        )

        try:
            return await self._persist_change(
                user_id=user_id,
                base_revision_id=base_revision_id,
                current=issued,
                change=change,
                commit_operations=normalized_operations,
                evidence_refs=evidence_refs,
                change_set_hash=change_set_hash,
                automation_id=automation_id,
                automation_run_id=automation_run_id,
                automation_attempt_id=automation_attempt_id,
            )
        except DreamProfileConflictError:
            latest = await self._profiles.get_current(user_id=user_id)
            return DreamCommitResult(
                decision="blocked",
                created_revision=False,
                profile=latest,
                conflicts=(
                    DreamCommitIssue(
                        code="concurrent_revision",
                        message=(
                            "Dream profile changed while the structured commit "
                            "was running; read a new snapshot before retrying"
                        ),
                    ),
                ),
            )

    async def _persist_change(
        self,
        *,
        user_id: str,
        base_revision_id: UUID | None,
        current: DreamConsolidationSnapshot,
        change: DreamProfileDocumentChange,
        commit_operations: tuple[DreamConsolidationOperation, ...],
        evidence_refs: list[str],
        change_set_hash: str,
        automation_id: str | None,
        automation_run_id: str | None,
        automation_attempt_id: str | None,
    ) -> DreamCommitResult:
        decision: DreamEvaluationDecision = "update" if change.changed else "no_change"
        status: DreamEvaluationStatus = "planned" if change.changed else "recorded"
        evaluation_id = uuid5(
            _DREAM_EVALUATION_NAMESPACE,
            f"{user_id}:{change_set_hash}",
        )
        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                INSERT INTO rag_dream_profile_evaluations (
                    id, user_id, base_revision_id, base_revision_no, decision, status,
                    candidate_title, candidate_content_markdown, evaluated_claims,
                    conflicts, stale_claims, evidence_refs, context_snapshot,
                    snapshot_id, change_set_hash, operations,
                    automation_id, automation_run_id, automation_attempt_id
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, '[]'::jsonb,
                    '[]'::jsonb, $10::jsonb, $11::jsonb, $12, $13, $14::jsonb,
                    $15, $16, $17
                )
                ON CONFLICT (id) DO NOTHING
                RETURNING *
                """,
                evaluation_id,
                user_id,
                base_revision_id,
                current.profile.current_revision_no or 0,
                decision,
                status,
                change.title,
                change.content_markdown,
                json.dumps(list(change.evaluated_claims), ensure_ascii=False),
                json.dumps(evidence_refs, ensure_ascii=False),
                json.dumps({}, ensure_ascii=False),
                current.snapshot_id,
                change_set_hash,
                json.dumps(
                    [operation.to_dict() for operation in commit_operations],
                    ensure_ascii=False,
                ),
                _clean_optional(automation_id),
                _clean_optional(automation_run_id),
                _clean_optional(automation_attempt_id),
            )
            if row is None:
                row = await conn.fetchrow(
                    """
                    SELECT evaluation.*,
                           COALESCE(
                               snapshot.payload->'context',
                               evaluation.context_snapshot
                           ) AS issued_context_snapshot
                    FROM rag_dream_profile_evaluations AS evaluation
                    LEFT JOIN rag_dream_consolidation_snapshots AS snapshot
                      ON snapshot.user_id = evaluation.user_id
                     AND snapshot.snapshot_id = evaluation.snapshot_id
                    WHERE evaluation.user_id = $1 AND evaluation.id = $2
                    """,
                    user_id,
                    evaluation_id,
                )
                if row is None:
                    raise DreamEvaluationStateError(
                        "Dream commit idempotency record was not visible"
                    )
                evaluation = self._row_to_evaluation(row)
                return DreamCommitResult(
                    decision=evaluation.decision,
                    created_revision=evaluation.status == "committed",
                    evaluation=evaluation,
                    profile=_profile_from_evaluation(evaluation),
                )

            row_data = dict(row)
            row_data["issued_context_snapshot"] = current.context.to_dict()
            evaluation = self._row_to_evaluation(row_data)
            if not change.changed:
                return DreamCommitResult(
                    decision="no_change",
                    created_revision=False,
                    evaluation=evaluation,
                    profile=current.profile,
                )

            block = await self._profiles.write_document(
                user_id=user_id,
                title=change.title,
                base_revision_id=base_revision_id,
                content_markdown=change.content_markdown,
                source="dream_consolidation",
                evaluation_id=evaluation.id,
                conn=conn,
            )
            committed_row = await conn.fetchrow(
                """
                UPDATE rag_dream_profile_evaluations
                SET status = 'committed',
                    committed_revision_id = $3,
                    committed_at = NOW()
                WHERE user_id = $1 AND id = $2 AND status = 'planned'
                RETURNING *
                """,
                user_id,
                evaluation_id,
                block.current_revision_id,
            )
            if committed_row is None:
                raise DreamEvaluationStateError("Dream evaluation commit was lost")
        committed_data = dict(committed_row)
        committed_data["issued_context_snapshot"] = current.context.to_dict()
        committed = self._row_to_evaluation(committed_data)
        return DreamCommitResult(
            decision="update",
            created_revision=True,
            evaluation=committed,
            profile=block,
        )

    async def _get_evaluation_by_change_set(
        self,
        *,
        user_id: str,
        change_set_hash: str,
    ) -> DreamProfileEvaluation | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT evaluation.*,
                       COALESCE(
                           snapshot.payload->'context',
                           evaluation.context_snapshot
                       ) AS issued_context_snapshot
                FROM rag_dream_profile_evaluations AS evaluation
                LEFT JOIN rag_dream_consolidation_snapshots AS snapshot
                  ON snapshot.user_id = evaluation.user_id
                 AND snapshot.snapshot_id = evaluation.snapshot_id
                WHERE evaluation.user_id = $1 AND evaluation.change_set_hash = $2
                """,
                user_id,
                change_set_hash,
            )
        return self._row_to_evaluation(row) if row is not None else None

    @staticmethod
    def _row_to_evaluation(
        row: asyncpg.Record | dict[str, Any],
    ) -> DreamProfileEvaluation:
        data = dict(row)
        return DreamProfileEvaluation(
            id=data["id"],
            user_id=str(data["user_id"]),
            base_revision_id=data.get("base_revision_id"),
            base_revision_no=int(data.get("base_revision_no") or 0),
            decision=data["decision"],
            status=data["status"],
            candidate_title=data.get("candidate_title"),
            candidate_content_markdown=data.get("candidate_content_markdown"),
            evaluated_claims=tuple(_json_array(data.get("evaluated_claims"))),
            conflicts=tuple(_json_array(data.get("conflicts"))),
            stale_claims=tuple(_json_array(data.get("stale_claims"))),
            evidence_refs=tuple(_json_array(data.get("evidence_refs"))),
            context_snapshot=_json_object(
                data.get("issued_context_snapshot") or data.get("context_snapshot")
            ),
            snapshot_id=data.get("snapshot_id"),
            change_set_hash=data.get("change_set_hash"),
            operations=tuple(_json_object_array(data.get("operations"))),
            automation_id=data.get("automation_id"),
            automation_run_id=data.get("automation_run_id"),
            automation_attempt_id=data.get("automation_attempt_id"),
            committed_revision_id=data.get("committed_revision_id"),
            created_at=data["created_at"],
            committed_at=data.get("committed_at"),
        )


def _bounded_strings(values: Any, *, field: str) -> list[str]:
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{field} must be an array")
    if len(values) > 100:
        raise ValueError(f"{field} may contain at most 100 items")
    if any(not isinstance(value, str) for value in values):
        raise ValueError(f"{field} items must be strings")
    normalized = [value.strip() for value in values if value.strip()]
    if any(len(value) > 500 for value in normalized):
        raise ValueError(f"{field} items must be at most 500 characters")
    return list(dict.fromkeys(normalized))


def _normalize_consolidation_operations(
    raw_operations: Any,
) -> tuple[DreamConsolidationOperation, ...]:
    if not isinstance(raw_operations, Sequence) or isinstance(
        raw_operations, (str, bytes, bytearray)
    ):
        raise ValueError("operations must be an array")
    document_inputs: list[dict[str, Any]] = []
    raw_bases: list[Any] = []
    for index, raw in enumerate(raw_operations):
        if not isinstance(raw, Mapping):
            raise ValueError(f"operations[{index}] must be an object")
        document_inputs.append(
            {str(key): value for key, value in raw.items() if key != "basis"}
        )
        raw_bases.append(raw.get("basis"))
    document_operations = normalize_dream_operations(document_inputs)
    normalized: list[DreamConsolidationOperation] = []
    for index, (operation, raw_basis) in enumerate(
        zip(document_operations, raw_bases, strict=True)
    ):
        if not isinstance(raw_basis, Mapping):
            raise ValueError(f"operations[{index}].basis must be an object")
        kind = str(raw_basis.get("kind") or "").strip()
        unknown = set(raw_basis).difference(
            {"kind", "refs"} if kind == "snapshot_evidence" else {"kind", "reason"}
        )
        if unknown:
            fields = ", ".join(sorted(str(field) for field in unknown))
            raise ValueError(
                f"operations[{index}].basis has unsupported fields: {fields}"
            )
        if kind == "snapshot_evidence":
            refs = tuple(
                _bounded_strings(
                    raw_basis.get("refs"),
                    field=f"operations[{index}].basis.refs",
                )
            )
            if not refs:
                raise ValueError(
                    f"operations[{index}].basis.refs requires at least one path"
                )
            basis = DreamOperationBasis(kind="snapshot_evidence", refs=refs)
        elif kind == "profile_maintenance":
            reason = str(raw_basis.get("reason") or "").strip()
            if reason not in {
                "deduplicate",
                "remove_stale",
                "narrow_claim",
                "restructure",
            }:
                raise ValueError(f"operations[{index}].basis.reason is invalid")
            basis = DreamOperationBasis(
                kind="profile_maintenance",
                reason=reason,  # type: ignore[arg-type]
            )
        else:
            raise ValueError(f"operations[{index}].basis.kind is invalid")
        normalized.append(DreamConsolidationOperation(operation=operation, basis=basis))
    if sum(len(operation.basis.refs) for operation in normalized) > 100:
        raise ValueError("Dream operation bases may contain at most 100 evidence refs")
    return tuple(normalized)


def _clean_optional(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _safe_error_reason(error: BaseException) -> str:
    del error
    return "source_unavailable"


def _json_array(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return dict(value) if isinstance(value, dict) else {}


def _json_object_array(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def _context_fingerprint(snapshot: dict[str, Any]) -> str:
    payload = _json_object(snapshot)
    payload.pop("user_id", None)
    return canonical_json_hash(payload)


def _build_consolidation_snapshot(
    *,
    profile: DreamProfileBlock,
    context: DreamContextSnapshot,
) -> DreamConsolidationSnapshot:
    if profile.user_id != context.user_id:
        raise RuntimeError("Dream profile and context owner disagree")
    document = DreamProfileDocument.from_markdown(
        title=profile.title,
        content_markdown=profile.content_markdown,
    )
    context_fingerprint = _context_fingerprint(context.to_dict())
    snapshot_id = canonical_json_hash(
        {
            "schema_version": 3,
            "ledger_id": context.ledger_id,
            "base_revision_id": (
                str(profile.current_revision_id)
                if profile.current_revision_id is not None
                else None
            ),
            "base_revision_no": profile.current_revision_no or 0,
            "title_hash": document.title_hash,
            "document_hash": document.document_hash,
            "context_fingerprint": context_fingerprint,
        }
    )
    return DreamConsolidationSnapshot(
        snapshot_id=snapshot_id,
        profile=profile,
        document=document,
        context=context,
        context_fingerprint=context_fingerprint,
    )


def _consolidation_snapshot_from_storage(
    payload: dict[str, Any],
    *,
    expected_user_id: str,
    expected_snapshot_id: str,
) -> DreamConsolidationSnapshot:
    if payload.get("schema_version") != 1:
        raise RuntimeError("stored Dream snapshot schema is unsupported")
    raw_profile = _json_object(payload.get("profile"))
    raw_context = _json_object(payload.get("context"))
    if str(raw_profile.get("user_id") or "") != expected_user_id:
        raise RuntimeError("stored Dream snapshot owner is invalid")
    raw_revision_id = raw_profile.get("current_revision_id")
    try:
        revision_id = UUID(str(raw_revision_id)) if raw_revision_id else None
        observed_at = datetime.fromisoformat(str(raw_context["observed_at"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("stored Dream snapshot identity is invalid") from exc
    raw_sections = raw_context.get("sections")
    if not isinstance(raw_sections, dict):
        raise RuntimeError("stored Dream snapshot sections are invalid")
    sections: list[DreamContextSection] = []
    for key, candidate in raw_sections.items():
        section = _json_object(candidate)
        availability = section.get("availability")
        if availability not in {"available", "unavailable"}:
            raise RuntimeError("stored Dream snapshot availability is invalid")
        try:
            section_observed_at = datetime.fromisoformat(str(section["observed_at"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("stored Dream snapshot observation is invalid") from exc
        sections.append(
            DreamContextSection(
                key=str(key),
                availability=availability,
                source=str(section.get("source") or ""),
                as_of=str(section.get("as_of") or ""),
                observed_at=section_observed_at,
                value=section.get("value"),
                reason=(
                    str(section["reason"])
                    if section.get("reason") is not None
                    else None
                ),
            )
        )
    profile = DreamProfileBlock(
        user_id=expected_user_id,
        title=str(raw_profile.get("title") or ""),
        content_markdown=str(raw_profile.get("content_markdown") or ""),
        current_revision_id=revision_id,
        current_revision_no=int(raw_profile.get("current_revision_no") or 0),
        exists=bool(raw_profile.get("exists")),
    )
    context = DreamContextSnapshot(
        user_id=expected_user_id,
        ledger_id=str(raw_context.get("ledger_id") or ""),
        as_of=str(raw_context.get("as_of") or ""),
        timezone=str(raw_context.get("timezone") or ""),
        observed_at=observed_at,
        sections=tuple(sections),
    )
    snapshot = _build_consolidation_snapshot(profile=profile, context=context)
    if (
        payload.get("snapshot_id") != expected_snapshot_id
        or snapshot.snapshot_id != expected_snapshot_id
        or payload.get("context_fingerprint") != snapshot.context_fingerprint
    ):
        raise RuntimeError("stored Dream snapshot integrity check failed")
    return snapshot


def _validate_operation_bases(
    operations: tuple[DreamConsolidationOperation, ...],
    *,
    context: DreamContextSnapshot,
) -> None:
    sections = {section.key: section for section in context.sections}
    invalid: list[str] = []
    for index, operation in enumerate(operations):
        if operation.basis.kind == "profile_maintenance":
            continue
        for reference in operation.basis.refs:
            root, *path = reference.split(".")
            section = sections.get(root)
            if section is None or section.availability != "available" or not path:
                invalid.append(f"operations[{index}]:{reference}")
                continue
            value = section.value
            for token in path:
                if isinstance(value, dict) and token in value:
                    value = value[token]
                    continue
                if (
                    isinstance(value, list)
                    and token.isdigit()
                    and int(token) < len(value)
                ):
                    value = value[int(token)]
                    continue
                invalid.append(f"operations[{index}]:{reference}")
                break
            else:
                if isinstance(value, (dict, list, tuple)) or value is None:
                    invalid.append(f"operations[{index}]:{reference}")
    if invalid:
        raise ValueError(
            "snapshot evidence bases must reference scalar paths in the current "
            "Dream snapshot: " + ", ".join(sorted(invalid))
        )


def _profile_from_evaluation(evaluation: DreamProfileEvaluation) -> DreamProfileBlock:
    revision_no = evaluation.base_revision_no + (
        1 if evaluation.status == "committed" else 0
    )
    return DreamProfileBlock(
        user_id=evaluation.user_id,
        title=evaluation.candidate_title or "Dream financial profile",
        content_markdown=evaluation.candidate_content_markdown or "",
        current_revision_id=(
            evaluation.committed_revision_id
            if evaluation.status == "committed"
            else evaluation.base_revision_id
        ),
        current_revision_no=revision_no,
        exists=bool(evaluation.base_revision_id or evaluation.committed_revision_id),
        source="dream_consolidation",
    )


def _json_value(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Dream context contains a non-finite number")
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Dream context contains a non-finite decimal")
        return str(value)
    if isinstance(value, (date, datetime, UUID)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    if isinstance(value, Enum):
        return _json_value(value.value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _json_value(model_dump(mode="json"))
    return str(value)


def _stable_json_items(value: Any) -> list[Any]:
    if not isinstance(value, (list, tuple)):
        return []
    normalized = [_json_value(item) for item in value]
    return sorted(
        normalized,
        key=lambda item: json.dumps(
            item,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
    )


__all__ = [
    "DreamCommitIssue",
    "DreamCommitResult",
    "DreamConsolidationService",
    "DreamConsolidationSnapshot",
    "DreamContextReader",
    "DreamContextSection",
    "DreamContextSnapshot",
    "DreamEvaluationNotFoundError",
    "DreamEvaluationStateError",
    "DreamProfileEvaluation",
]
