"""API schemas for conversational CSV imports."""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.imports.contracts import (
    MAX_CSV_REVIEW_RESOLUTION_ROWS,
    CsvImportRowPage,
    CsvImportSession,
    CsvReviewResolutionItem,
    CsvReviewResolutionRun,
)
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.recurring import (
    pending_recurring_review_count,
    recurring_candidate_entries,
    recurring_review_confirmed_fields,
    recurring_review_is_complete,
    recurring_review_required_fields,
)
from vestry.imports.row_readiness import compute_row_readiness, duplicate_decision


class CsvImportProgressResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    stage: Literal[
        "upload",
        "parse",
        "profile",
        "analyze",
        "resolve",
        "validate",
        "commit",
        "complete",
    ]
    completed: int
    total: int
    percent: float
    message: str | None = None


class CsvImportCountsResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    total: int
    importable: int
    included: int
    excluded: int
    duplicates: int
    exceptions: int
    to_review: int = 0
    pending: int = 0
    committed: int | None = None


class CsvImportFieldMappingResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    canonical_field: str
    source_columns: list[str]
    transformation: str | None = None
    confidence: float | None = None


class CsvImportMappingResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    fields: list[CsvImportFieldMappingResponse]
    date_format: str | None = None
    decimal_separator: Literal[".", ","] | None = None
    amount_direction: str | None = None
    default_currency: str | None = None
    default_account_id: str | None = None
    answers: dict[str, str] = Field(default_factory=dict)
    requires_historical_fx_input: bool = False


class CsvImportEntityMatchResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    source_value: str
    entity_id: str | None = None
    entity_name: str | None = None
    path: list[str] | None = None
    resolution: Literal["reuse", "create", "unresolved"]
    confidence: float | None = None
    proposal_key: str | None = None
    entity_type: str | None = None
    currency: str | None = None
    # Included CSV rows that resolved to this match (category confirm table).
    transaction_count: int | None = None


class CsvImportQuestionResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    prompt: str
    options: list[dict[str, str]] = Field(default_factory=list)


class CsvImportProposalGroupReferenceResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    group_id: str
    kind: str
    title: str
    status: str
    item_count: int


class CsvImportRecurringCandidateResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    detected_kind: Literal["subscription", "installment"]
    review_status: Literal["pending", "confirmed"]
    classification: Literal["subscription", "installment", "not_recurring"] | None
    merchant: str
    cadence: str
    amount: float | None = None
    currency: str | None = None
    confidence: float
    occurrences: int
    row_numbers: list[int]
    details: dict[str, Any]
    confirmed_fields: list[str]
    required_fields: list[str]


class CsvImportReconciliationAccountResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    account_id: str
    name: str


class CsvImportEntitySetupResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    mapping_confirmed_at: str | None = None
    accounts_confirmed_at: str | None = None
    categories_confirmed_at: str | None = None
    category_source: Literal["csv", "strategy"] | None = None
    strategy_id: str | None = None


class CsvImportSessionResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    status: Literal[
        "uploaded",
        "queued",
        "parsing",
        "analyzing",
        "needs_input",
        "ready",
        "committing",
        "committed",
        "failed",
    ]
    version: int
    ai_enabled: bool
    ai_used: bool
    filename: str
    file_size: int
    row_count: int | None
    date_range: dict[str, str] | None = None
    currencies: list[str]
    counts: CsvImportCountsResponse
    progress: CsvImportProgressResponse
    mapping: CsvImportMappingResponse | None
    account_matches: list[CsvImportEntityMatchResponse]
    category_matches: list[CsvImportEntityMatchResponse]
    entity_setup: CsvImportEntitySetupResponse
    questions: list[CsvImportQuestionResponse]
    recurring_candidates: list[CsvImportRecurringCandidateResponse]
    proposal_groups: list[CsvImportProposalGroupReferenceResponse]
    proposal_warnings: list[str]
    reconciliation_accounts: list[CsvImportReconciliationAccountResponse]
    allowed_actions: list[str]
    error: str | None
    failed_operation: Literal["analysis", "commit"] | None = None
    created_at: datetime
    updated_at: datetime

    # Traceability fields used by support and deterministic re-analysis.
    content_type: str | None
    file_sha256: str
    schema_fingerprint: str | None
    encoding: str | None
    delimiter: str | None
    header_row: int | None
    task_id: str | None
    raw_expires_at: datetime

    @classmethod
    def from_domain(cls, session: CsvImportSession) -> CsvImportSessionResponse:
        counts = _public_counts(session.counts, mapping=session.mapping)
        return cls.model_validate(
            {
                "id": session.id,
                "status": session.status.value,
                "version": session.version,
                "ai_enabled": session.mapping.get("ai_enabled") is True,
                "ai_used": bool(
                    session.mapping.get("analysis_strategy", {}).get("ai_used")
                    or session.mapping.get("semantic_analysis", {}).get("ai_used")
                ),
                "filename": session.filename,
                "file_size": session.file_size_bytes,
                "row_count": counts["total"] if counts["total"] > 0 else None,
                "date_range": _date_range(session.mapping),
                "currencies": _currencies(session.mapping),
                "counts": counts,
                "progress": _public_progress(session),
                "mapping": _public_mapping(session.mapping),
                "account_matches": _public_entity_matches(session.account_matches),
                "category_matches": _public_entity_matches(session.category_matches),
                "entity_setup": _public_entity_setup(session.entity_setup),
                "questions": _public_questions(session.mapping),
                "recurring_candidates": _public_recurring_candidates(session.mapping),
                "proposal_groups": list(session.mapping.get("proposal_groups") or []),
                "proposal_warnings": [
                    str(value)
                    for value in session.mapping.get("proposal_generation_warnings", [])
                ],
                "reconciliation_accounts": list(
                    session.mapping.get("reconciliation_accounts") or []
                ),
                "allowed_actions": list(session.allowed_actions),
                "error": session.last_error,
                "failed_operation": (
                    session.mapping.get("failed_operation")
                    if session.mapping.get("failed_operation") in {"analysis", "commit"}
                    else None
                ),
                "created_at": session.created_at,
                "updated_at": session.updated_at,
                "content_type": session.content_type,
                "file_sha256": session.file_sha256,
                "schema_fingerprint": session.schema_fingerprint,
                "encoding": session.encoding,
                "delimiter": session.delimiter,
                "header_row": session.header_row,
                "task_id": session.task_id,
                "raw_expires_at": session.raw_expires_at,
            }
        )


class CsvImportRowEntityResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str | None = None
    name: str
    path: list[str] | None = None
    type: Literal["expense", "income"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )


class CsvImportRowSemanticResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    layer: int
    status: str
    classification: str
    confidence: float
    reason: str
    related_row_numbers: list[int]
    source_account: str | None = None
    destination_account: str | None = None


class CsvImportRowDuplicateMatchResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    transaction_id: str
    kind: str
    confidence: float
    description: str | None = None
    date: str | None = None
    amount: float | None = None
    currency: str | None = None
    decision: Literal["none", "not_duplicate", "confirmed_duplicate"] = "none"


class CsvImportRowIssueResponse(BaseModel):
    """Structured row issue: ``code`` drives behaviour, ``field`` anchors UI."""

    model_config = ConfigDict(strict=True)

    code: str
    message: str
    field: str | None = None


class CsvImportRowReadinessBlockerResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    code: str
    label: str


class CsvImportRowReadinessItemResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    label: str
    done: bool


class CsvImportRowReadinessResponse(BaseModel):
    """Server-computed Status checklist and Include gate for one row."""

    model_config = ConfigDict(strict=True)

    complete: bool
    blockers: list[CsvImportRowReadinessBlockerResponse] = Field(default_factory=list)
    checklist: list[CsvImportRowReadinessItemResponse] = Field(default_factory=list)


class CsvReviewResolutionItemResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    run_id: UUID
    row_id: UUID
    checklist_id: str
    field: Literal[
        "currency",
        "transaction_type",
        "category",
        "counter_account",
        "settlement_confirmation",
        "recurring_review",
    ]
    proposed_value: dict[str, Any]
    source: Literal["deterministic", "ai", "resolution_agent"]
    provider: str | None = None
    model: str | None = None
    confidence: float | None
    evidence: str | None
    status: Literal["resolved", "needs_user", "accepted", "rejected", "stale"]

    @classmethod
    def from_domain(
        cls,
        item: CsvReviewResolutionItem,
        *,
        provider: str | None = None,
        model: str | None = None,
    ) -> CsvReviewResolutionItemResponse:
        return cls.model_validate(
            {
                "id": item.id,
                "run_id": item.run_id,
                "row_id": item.row_id,
                "checklist_id": item.checklist_id,
                "field": item.field,
                "proposed_value": item.proposed_value,
                "source": item.source,
                "provider": provider,
                "model": model,
                "confidence": item.confidence,
                "evidence": item.evidence,
                "status": item.status.value,
            }
        )


CsvReviewResolutionRowStatus = Literal[
    "unprocessed",
    "queued",
    "working",
    "ready",
    "needs_user",
    "accepted",
    "stale",
    "failed",
]


class CsvReviewResolutionRunResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    session_id: UUID
    base_session_version: int
    selection_hash: str
    selected_row_ids: list[UUID]
    status: Literal["queued", "working", "ready", "failed"]
    provider: str | None
    model: str | None
    row_statuses: dict[str, CsvReviewResolutionRowStatus]
    token_usage: dict[str, int]
    trajectory: list[dict[str, Any]]
    prompt_version: str | None
    error: str | None
    items: list[CsvReviewResolutionItemResponse]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, run: CsvReviewResolutionRun) -> CsvReviewResolutionRunResponse:
        return cls.model_validate(
            {
                "id": run.id,
                "session_id": run.session_id,
                "base_session_version": run.base_session_version,
                "selection_hash": run.selection_hash,
                "selected_row_ids": list(run.selected_row_ids),
                "status": run.status.value,
                "provider": run.provider,
                "model": run.model,
                "row_statuses": run.row_statuses,
                "token_usage": run.token_usage,
                "trajectory": [dict(event) for event in run.trajectory],
                "prompt_version": run.prompt_version,
                "error": run.error,
                "items": [
                    CsvReviewResolutionItemResponse.from_domain(
                        item,
                        provider=run.provider,
                        model=run.model,
                    )
                    for item in run.items
                ],
                "created_at": run.created_at,
                "updated_at": run.updated_at,
            }
        )


class CsvImportRowResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    row_number: int
    date: str | None
    description: str | None
    amount: float | None
    currency: str | None
    settled_amount: float | None
    settled_currency: str | None
    account: CsvImportRowEntityResponse | None
    counter_account: CsvImportRowEntityResponse | None
    category: CsvImportRowEntityResponse | None
    transaction_type: str | None
    semantic: CsvImportRowSemanticResponse | None
    recurring: CsvImportRecurringCandidateResponse | None = None
    decision: Literal["include", "exclude"]
    duplicate_status: Literal["none", "exact", "possible"]
    duplicate_decision: Literal["none", "not_duplicate", "confirmed_duplicate"] = "none"
    duplicate_matches: list[CsvImportRowDuplicateMatchResponse] = Field(
        default_factory=list
    )
    confidence: float
    issues: list[str]
    issue_details: list[CsvImportRowIssueResponse] = Field(default_factory=list)
    readiness: CsvImportRowReadinessResponse
    ai_resolution_status: CsvReviewResolutionRowStatus | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    suggestions: list[CsvReviewResolutionItemResponse] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
    )
    raw: dict[str, str | None]


class CsvImportRowPageResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[CsvImportRowResponse]
    page: int
    page_size: int
    total: int
    pages: int
    transaction_type_counts: dict[str, int]
    recurring_count: int
    resolution_status_counts: dict[str, int]

    @classmethod
    def from_domain(
        cls,
        result: CsvImportRowPage,
        *,
        mapping: dict[str, Any],
        account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
        transaction_lookup: dict[str, dict[str, Any]] | None = None,
        resolution_statuses: dict[UUID, str] | None = None,
        resolution_items: dict[UUID, tuple[CsvReviewResolutionItem, ...]] | None = None,
    ) -> CsvImportRowPageResponse:
        confidence_values = [
            float(value.get("confidence", 0.5))
            for value in mapping.values()
            if isinstance(value, dict) and value.get("column")
        ]
        mapping_confidence = min(confidence_values, default=0.5)
        recurring_by_row_number = {
            row_number: candidate
            for candidate in _public_recurring_candidates(mapping)
            for row_number in candidate["row_numbers"]
        }
        items = []
        for row in result.items:
            # Reconcile on read so derivable issues (missing_category, …) stay
            # authoritative for Review/Status even on sessions analyzed before
            # the issue was introduced — without requiring a reanalyze write.
            row = reconcile_row_issues(
                row,
                account_matches=account_matches,
                edited=False,
            )
            normalized = row.normalized_data
            raw = {
                str(key): _string_or_none(value) for key, value in row.raw_data.items()
            }
            duplicate_status = "none"
            duplicate_matches: list[dict[str, Any]] = []
            if row.duplicate:
                duplicate_status = str(row.duplicate.get("status") or "possible")
                if duplicate_status not in {"exact", "possible"}:
                    duplicate_status = "possible"
                raw_matches = row.duplicate.get("matches")
                if isinstance(raw_matches, list):
                    for match in raw_matches:
                        if not isinstance(match, dict):
                            continue
                        transaction_id = str(match.get("transaction_id") or "")
                        hydrated = (transaction_lookup or {}).get(transaction_id, {})
                        match_decision = str(match.get("decision") or "none")
                        if match_decision not in {
                            "none",
                            "not_duplicate",
                            "confirmed_duplicate",
                        }:
                            match_decision = "none"
                        duplicate_matches.append(
                            {
                                "transaction_id": transaction_id,
                                "kind": str(match.get("kind") or "unknown"),
                                "confidence": float(match.get("confidence") or 0.0),
                                "description": _string_or_none(
                                    match.get("description")
                                    or hydrated.get("description")
                                ),
                                "date": _string_or_none(
                                    match.get("date") or hydrated.get("date")
                                ),
                                "amount": (
                                    float(match["amount"])
                                    if match.get("amount") is not None
                                    else (
                                        float(hydrated["amount"])
                                        if hydrated.get("amount") is not None
                                        else None
                                    )
                                ),
                                "currency": _string_or_none(
                                    match.get("currency") or hydrated.get("currency")
                                ),
                                "decision": match_decision,
                            }
                        )
            recurring = recurring_by_row_number.get(row.row_number)
            readiness = compute_row_readiness(row, account_matches=account_matches)
            is_recurring_representative = bool(
                recurring and recurring.get("row_numbers", [None])[0] == row.row_number
            )
            recurring_issues: list[dict[str, Any]] = []
            if is_recurring_representative and recurring:
                readiness = _with_recurring_readiness(readiness, recurring)
                recurring_issues = _recurring_review_issue_details(recurring)
            items.append(
                {
                    "id": row.id,
                    "row_number": row.row_number,
                    "date": normalized.get("date")
                    or _mapped_value(raw, mapping, "date"),
                    "description": normalized.get("description")
                    or _mapped_value(raw, mapping, "description"),
                    "amount": normalized.get("amount")
                    if normalized.get("amount") is not None
                    else _mapped_amount(raw, mapping),
                    "currency": normalized.get("currency")
                    or _mapped_value(raw, mapping, "currency")
                    or mapping.get("default_currency"),
                    "settled_amount": normalized.get("settled_amount"),
                    "settled_currency": normalized.get("settled_currency"),
                    "account": _row_entity(normalized.get("account")),
                    "counter_account": _row_entity(normalized.get("counter_account")),
                    "category": _row_entity(normalized.get("category")),
                    "transaction_type": normalized.get("transaction_type"),
                    "semantic": (
                        dict(row.relationship) if row.relationship is not None else None
                    ),
                    "recurring": recurring,
                    "decision": row.decision,
                    "duplicate_status": duplicate_status,
                    "duplicate_decision": duplicate_decision(row),
                    "duplicate_matches": duplicate_matches,
                    "confidence": row.confidence
                    if row.confidence is not None
                    else mapping_confidence,
                    "issues": [
                        *[_issue_message(issue) for issue in row.issues],
                        *[issue["message"] for issue in recurring_issues],
                    ],
                    "issue_details": [
                        *[_issue_detail(issue) for issue in row.issues],
                        *recurring_issues,
                    ],
                    "readiness": readiness,
                    "ai_resolution_status": (resolution_statuses or {}).get(row.id),
                    "suggestions": [
                        CsvReviewResolutionItemResponse.from_domain(item)
                        for item in (resolution_items or {}).get(row.id, ())
                    ],
                    "raw": raw,
                }
            )
        return cls.model_validate(
            {
                "items": items,
                "page": result.page,
                "page_size": result.page_size,
                "total": result.total,
                "pages": result.pages,
                "transaction_type_counts": result.transaction_type_counts,
                "recurring_count": result.recurring_count,
                "resolution_status_counts": result.resolution_status_counts,
            }
        )


class CsvImportRowDecision(BaseModel):
    model_config = ConfigDict(strict=False)

    row_id: UUID
    decision: Literal["include", "exclude"]


class CsvImportRowDecisionsRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    decisions: list[CsvImportRowDecision] = Field(min_length=1, max_length=1000)


class CsvImportRowUpdateRequest(BaseModel):
    """Row PATCH: edit the description and/or decide the transaction type.

    ``transaction_type`` covers all three direction issues
    (``neutral_transaction`` / ``unknown_transaction_direction`` /
    ``excluded_source_direction``) — including ``transfer``, which Chinese
    payment exports (WeChat/Alipay) need for credit-card repayments and
    wallet withdrawals.
    """

    model_config = ConfigDict(strict=False, str_strip_whitespace=True)

    version: int = Field(ge=1)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    transaction_type: Literal["expense", "income", "transfer"] | None = None

    @model_validator(mode="after")
    def _require_an_edit(self) -> CsvImportRowUpdateRequest:
        if self.description is None and self.transaction_type is None:
            raise ValueError("Provide a description or a transaction_type to update")
        return self


class CsvImportRowDuplicateDecisionRequest(BaseModel):
    """Duplicate decision for one or many rows.

    When ``match_transaction_id`` is set, only that Related match is decided;
    otherwise the decision applies to every match on each selected row (bulk).
    """

    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    row_ids: list[UUID] = Field(min_length=1, max_length=1000)
    decision: Literal["not_duplicate", "confirmed_duplicate"]
    match_transaction_id: str | None = None


class CsvImportRowCurrencyUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value


class CsvImportRowSettlementUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    settled_amount: Decimal = Field(gt=0)
    settled_currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")

    @field_validator("settled_currency", mode="before")
    @classmethod
    def _normalize_settled_currency(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value


class CsvImportRowsAssignmentRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    row_ids: list[UUID] = Field(min_length=1, max_length=1000)
    field: Literal["account", "counter_account", "category"]
    entity_id: UUID | None = None
    proposal_key: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def _require_one_target(self) -> CsvImportRowsAssignmentRequest:
        if bool(self.entity_id) == bool(self.proposal_key):
            raise ValueError("Provide exactly one of entity_id or proposal_key")
        return self


class CsvImportMappingUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    mapping: dict[str, Any]

    def to_domain_mapping(
        self,
        *,
        base_mapping: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply public workspace edits without discarding domain-only rules."""

        fields = self.mapping.get("fields")
        if not isinstance(fields, list):
            # Internal callers and older persisted sessions already use the domain
            # shape. Keep accepting it so re-analysis remains backward compatible,
            # while retaining metadata already attached to the import session.
            result = deepcopy(base_mapping or {})
            for key, value in self.mapping.items():
                if key == "clarification_answers" and isinstance(value, dict):
                    answers = dict(result.get("clarification_answers") or {})
                    answers.update(
                        {
                            str(answer_key): str(answer)
                            for answer_key, answer in value.items()
                        }
                    )
                    result[key] = answers
                else:
                    result[key] = deepcopy(value)
            return result

        result: dict[str, Any] = deepcopy(base_mapping or {})
        simple_target_names = {
            "transaction_id": "external_id",
            "merchant": "description",
        }
        public_targets = (
            "date",
            "description",
            "amount",
            "settled_amount",
            "settled_currency",
            "executed_fx_rate",
            "direction",
            "currency",
            "account",
            "category",
            "external_id",
            "balance",
        )
        base_public_rules = {
            target: deepcopy(result[target])
            for target in public_targets
            if isinstance(result.get(target), dict)
        }
        # ``fields`` is the user's complete column contract, not a partial patch.
        # Clear every public source rule first so choosing "Not imported" really
        # removes an AI preselection instead of silently retaining it from the
        # base mapping. Domain-only status and relationship hints remain untouched.
        for target in public_targets:
            result.pop(target, None)
        debit_column: str | None = None
        credit_column: str | None = None
        debit_confidence: float | None = None
        credit_confidence: float | None = None
        for raw_field in fields:
            if not isinstance(raw_field, dict):
                continue
            canonical = str(raw_field.get("canonical_field") or "").strip()
            source_columns = [
                str(value).strip()
                for value in raw_field.get("source_columns", [])
                if str(value).strip()
            ]
            if not canonical or not source_columns:
                continue
            if canonical == "debit":
                debit_column = source_columns[0]
                debit_confidence = _optional_float(raw_field.get("confidence"))
                continue
            if canonical == "credit":
                credit_column = source_columns[0]
                credit_confidence = _optional_float(raw_field.get("confidence"))
                continue
            target = simple_target_names.get(canonical, canonical)
            existing_rule = base_public_rules.get(target)
            rule: dict[str, Any] = (
                deepcopy(existing_rule) if isinstance(existing_rule, dict) else {}
            )
            if target == "direction" and isinstance(existing_rule, dict):
                previous_sources = [
                    str(value) for value in existing_rule.get("source_columns", [])
                ]
                if not previous_sources and existing_rule.get("column"):
                    previous_sources = [str(existing_rule["column"])]
                if previous_sources != source_columns:
                    for key in (
                        "values",
                        "value_aliases",
                        "deterministic",
                        "strategy",
                    ):
                        rule.pop(key, None)
            transformation = raw_field.get("transformation")
            if target == "amount":
                amount_mode = str(
                    self.mapping.get("amount_direction")
                    or transformation
                    or rule.get("mode")
                    or "signed"
                )
                rule["mode"] = amount_mode
                if amount_mode == "debit_credit" and len(source_columns) >= 2:
                    rule.pop("column", None)
                    rule["debit_column"] = source_columns[0]
                    rule["credit_column"] = source_columns[1]
                else:
                    rule["column"] = source_columns[0]
                    if amount_mode != "debit_credit":
                        rule.pop("debit_column", None)
                        rule.pop("credit_column", None)
            else:
                rule["column"] = source_columns[0]
                if transformation and "strategy" not in rule:
                    rule["strategy"] = str(transformation)
            rule["source_columns"] = source_columns
            confidence = _optional_float(raw_field.get("confidence"))
            if confidence is not None:
                rule["confidence"] = confidence
            elif "confidence" not in rule:
                rule["confidence"] = 1.0
            rule["confirmed"] = True
            result[target] = rule

        if debit_column or credit_column:
            existing_amount = base_public_rules.get("amount")
            amount_rule = (
                deepcopy(existing_amount) if isinstance(existing_amount, dict) else {}
            )
            resolved_debit = debit_column or _string_or_none(
                amount_rule.get("debit_column")
            )
            resolved_credit = credit_column or _string_or_none(
                amount_rule.get("credit_column")
            )
            if resolved_debit and resolved_credit:
                amount_rule.pop("column", None)
                amount_rule.update(
                    {
                        "mode": "debit_credit",
                        "debit_column": resolved_debit,
                        "credit_column": resolved_credit,
                        "source_columns": [resolved_debit, resolved_credit],
                        "confirmed": True,
                    }
                )
                confidences = [
                    value
                    for value in (debit_confidence, credit_confidence)
                    if value is not None
                ]
                if confidences:
                    amount_rule["confidence"] = min(confidences)
                elif "confidence" not in amount_rule:
                    amount_rule["confidence"] = 1.0
                result["amount"] = amount_rule

        for key in (
            "date_format",
            "decimal_separator",
            "default_currency",
            "default_account_id",
        ):
            value = self.mapping.get(key)
            if value is not None:
                result[key] = value
        answers = self.mapping.get("answers")
        if isinstance(answers, dict):
            clarification_answers = dict(result.get("clarification_answers") or {})
            clarification_answers.update(
                {str(key): str(value) for key, value in answers.items()}
            )
            result["clarification_answers"] = clarification_answers
        return result


class CsvImportAccountConfirmation(BaseModel):
    model_config = ConfigDict(strict=False, str_strip_whitespace=True)

    source_value: str = Field(min_length=1, max_length=255)
    proposal_key: str | None = Field(default=None, min_length=1, max_length=128)
    merge_key: str | None = Field(default=None, min_length=1, max_length=128)
    entity_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)
    account_type: Literal["asset", "liability", "credit_card"] | None = None
    currency: str | None = Field(
        default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$"
    )
    card_network: (
        Literal["generic", "visa", "mastercard", "amex", "unionpay", "jcb"] | None
    ) = None
    card_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    statement_day: int | None = Field(default=None, ge=1, le=31)
    payment_due_day: int | None = Field(default=None, ge=1, le=31)

    @field_validator("currency", mode="before")
    @classmethod
    def _normalize_currency(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _require_link_or_details(self) -> CsvImportAccountConfirmation:
        if self.entity_id is None and not (self.name or "").strip():
            raise ValueError("Each confirmed account needs an entity_id or a name")
        return self

    def to_domain(self) -> dict[str, Any]:
        return {
            "source_value": self.source_value,
            "proposal_key": self.proposal_key,
            "merge_key": self.merge_key,
            "entity_id": str(self.entity_id) if self.entity_id else None,
            "name": self.name,
            "account_type": self.account_type,
            "currency": self.currency,
            "card_network": self.card_network,
            "card_last4": self.card_last4,
            "statement_day": self.statement_day,
            "payment_due_day": self.payment_due_day,
        }


class CsvImportAccountsConfirmRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    accounts: list[CsvImportAccountConfirmation] = Field(max_length=200)


class CsvImportCategoryTreeNodeRequest(BaseModel):
    model_config = ConfigDict(strict=False, str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    category_type: Literal["expense", "income"]
    entity_id: UUID | None = None
    source_values: list[str] = Field(default_factory=list, max_length=500)
    children: list[CsvImportCategoryTreeNodeRequest] = Field(
        default_factory=list, max_length=200
    )

    def to_domain(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category_type": self.category_type,
            "entity_id": str(self.entity_id) if self.entity_id else None,
            "source_values": list(self.source_values),
            "children": [child.to_domain() for child in self.children],
        }


class CsvImportCategoriesConfirmRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    source: Literal["csv", "strategy"]
    strategy_id: str | None = Field(default=None, min_length=1, max_length=64)
    tree: list[CsvImportCategoryTreeNodeRequest] = Field(max_length=200)


class CsvImportCategoryStrategyNodeResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    category_type: Literal["expense", "income"]
    children: list[CsvImportCategoryStrategyNodeResponse] = Field(default_factory=list)


class CsvImportCategoryStrategyResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    name: str
    description: str
    tree: list[CsvImportCategoryStrategyNodeResponse]


class CsvImportVersionRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)


class CsvImportRecurringReviewRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    classification: Literal["subscription", "installment", "not_recurring"]
    details: dict[str, Any] = Field(default_factory=dict)
    confirmed_fields: list[str] | None = None


class CsvReviewResolutionStartRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    row_ids: list[UUID] = Field(
        min_length=1,
        max_length=MAX_CSV_REVIEW_RESOLUTION_ROWS,
    )

    @field_validator("row_ids")
    @classmethod
    def _unique_row_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("row_ids must be unique")
        return value


class CsvImportRowsBatchRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    row_ids: list[UUID] = Field(
        min_length=1,
        max_length=MAX_CSV_REVIEW_RESOLUTION_ROWS,
    )

    @field_validator("row_ids")
    @classmethod
    def _unique_row_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("row_ids must be unique")
        return value


class CsvReviewResolutionRowsAcceptRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    row_ids: list[UUID] = Field(
        min_length=1,
        max_length=MAX_CSV_REVIEW_RESOLUTION_ROWS,
    )

    @field_validator("row_ids")
    @classmethod
    def _unique_row_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("row_ids must be unique")
        return value


class CsvReviewResolutionAcceptResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    session: CsvImportSessionResponse
    run: CsvReviewResolutionRunResponse


class CsvReviewResolutionRowsAcceptResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    session: CsvImportSessionResponse
    accepted_item_count: int


class CsvImportApproveRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=255)


def _public_counts(
    counts: dict[str, int],
    *,
    mapping: Mapping[str, Any] | None = None,
) -> dict[str, int | None]:
    total = int(counts.get("total", 0))
    included = int(counts.get("included", 0))
    excluded = int(counts.get("excluded", 0))
    duplicates = int(counts.get("duplicates", 0))
    exceptions = int(counts.get("issues", counts.get("exceptions", 0)))
    # Prefer explicit Status-incomplete count; fall back for older sessions.
    to_review = int(
        counts.get(
            "to_review",
            max(0, total - included - excluded),
        )
    )
    if "to_review" not in counts:
        to_review += pending_recurring_review_count(mapping or {})
    return {
        "total": total,
        "importable": max(0, total - duplicates - exceptions),
        "included": included,
        "excluded": excluded,
        "duplicates": duplicates,
        "exceptions": exceptions,
        "to_review": to_review,
        "pending": int(
            counts.get(
                "pending",
                max(0, included - int(counts.get("committed", 0))),
            )
        ),
        "committed": counts.get("committed"),
    }


def _public_progress(session: CsvImportSession) -> dict[str, Any]:
    stage_by_status = {
        "uploaded": "upload",
        "queued": "upload",
        "parsing": "parse",
        "analyzing": "analyze",
        "needs_input": "validate",
        "ready": "validate",
        "committing": "commit",
        "committed": "complete",
        "failed": "validate",
    }
    total = max(1, session.progress.total)
    return {
        "stage": stage_by_status[session.status.value],
        "completed": session.progress.completed,
        "total": total,
        "percent": min(100.0, max(0.0, session.progress.completed / total * 100)),
        "message": session.progress.stage.replace("_", " ").capitalize(),
    }


def _public_recurring_candidates(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for candidate_id, kind, value, review in recurring_candidate_entries(mapping):
        review_details = review.get("details") if isinstance(review, Mapping) else None
        review_details = review_details if isinstance(review_details, Mapping) else {}
        merchant = str(value.get("merchant") or "").strip()
        cadence = (
            str(
                value.get("cadence")
                or value.get("frequency")
                or review_details.get("frequency")
                or "monthly"
            )
            .strip()
            .casefold()
        )
        if not merchant or not cadence:
            continue
        row_numbers: list[int] = []
        for raw_index in value.get("row_indexes", []):
            try:
                row_number = int(raw_index) + 1
            except (TypeError, ValueError):
                continue
            if row_number > 0 and row_number not in row_numbers:
                row_numbers.append(row_number)
        if not row_numbers:
            continue
        raw_amount = value.get("amount") or value.get("payment_amount")
        try:
            amount = float(Decimal(str(raw_amount))) if raw_amount is not None else None
        except (InvalidOperation, ValueError):
            amount = None
        evidence = value.get("evidence")
        occurrences = (
            int(evidence.get("occurrences") or len(row_numbers))
            if isinstance(evidence, dict)
            else len(row_numbers)
        )
        default_details: dict[str, Any] = {
            "name": merchant,
            "currency": str(value.get("currency") or "").strip().upper(),
        }
        if kind == "subscription":
            default_details["amount"] = str(value.get("amount") or "")
            if isinstance(evidence, Mapping) and evidence.get("first_import_date"):
                from vestry.application.services.subscription_schedule_contract import (
                    schedule_from_occurrence_date,
                )
                from vestry.ledger.business_date import (
                    get_actor_timezone,
                    normalize_timezone_name,
                )

                default_details["schedule"] = schedule_from_occurrence_date(
                    frequency=cadence,
                    effective_from=date.fromisoformat(
                        str(evidence["first_import_date"])
                    ),
                    timezone=normalize_timezone_name(get_actor_timezone()),
                )
        else:
            default_details["frequency"] = cadence
            raw_total = value.get("installment_count")
            try:
                installments_total = max(2, int(raw_total))
            except (TypeError, ValueError):
                installments_total = 12
            raw_paid = value.get("installments_paid")
            try:
                installments_paid = int(raw_paid)
            except (TypeError, ValueError):
                installments_paid = min(max(0, occurrences), installments_total - 1)
            default_details.update(
                {
                    "amount_basis": "repayment_per_period",
                    "amount": str(
                        value.get("payment_amount") or value.get("amount") or ""
                    ),
                    "fee_basis": (
                        "per_period"
                        if value.get("fee_per_period") is not None
                        else "total"
                        if value.get("fee_total") is not None
                        else "none"
                    ),
                    "fee_amount": (
                        value.get("fee_per_period")
                        if value.get("fee_per_period") is not None
                        else value.get("fee_total")
                    ),
                    "installments_total": installments_total,
                    "installments_paid": installments_paid,
                }
            )
            if isinstance(evidence, Mapping) and evidence.get("first_date"):
                default_details["start_date"] = str(evidence["first_date"])
        default_details.update(review_details)
        classification = (
            str(review.get("classification"))
            if isinstance(review, Mapping) and review.get("classification")
            else None
        )
        effective_classification = classification or kind
        confirmed_fields = list(recurring_review_confirmed_fields(review))
        required_fields = list(
            recurring_review_required_fields(effective_classification)
        )
        result.append(
            {
                "id": candidate_id,
                "detected_kind": kind,
                "review_status": (
                    "confirmed" if recurring_review_is_complete(review) else "pending"
                ),
                "classification": classification,
                "merchant": merchant,
                "cadence": cadence,
                "amount": amount,
                "currency": str(value.get("currency") or "").strip().upper() or None,
                "confidence": float(value.get("confidence") or 0.0),
                "occurrences": max(occurrences, len(row_numbers)),
                "row_numbers": row_numbers,
                "details": default_details,
                "confirmed_fields": confirmed_fields,
                "required_fields": required_fields,
            }
        )
    return result


def _with_recurring_readiness(
    readiness: dict[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """Append recurring flags to the representative row's normal checklist."""

    labels = {
        "recurring_type": "Recurring type",
        "frequency": "Cadence",
        "schedule": "Schedule",
        "amount_basis": "Amount basis",
        "amount": "Installment amount",
        "fee_basis": "Fee basis",
        "fee_amount": "Fee amount",
        "installments_total": "Total installments",
        "installments_paid": "Already paid",
    }
    confirmed = {str(value) for value in candidate.get("confirmed_fields", [])}
    required = [str(value) for value in candidate.get("required_fields", [])]
    checklist = list(readiness.get("checklist") or [])
    blockers = list(readiness.get("blockers") or [])
    for field in required:
        done = field in confirmed
        checklist.append(
            {
                "id": f"recurring_{field}",
                "label": labels.get(field, field.replace("_", " ").title()),
                "done": done,
            }
        )
        if not done:
            blockers.append(
                {
                    "code": f"recurring_{field}",
                    "label": labels.get(field, field.replace("_", " ").title()),
                }
            )
    return {
        "complete": all(bool(item.get("done")) for item in checklist),
        "blockers": blockers,
        "checklist": checklist,
    }


def _recurring_review_issue_details(
    candidate: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Expose pending recurring flags through the row's normal Review surface."""

    messages = {
        "recurring_type": "Confirm recurring type.",
        "frequency": "Confirm how often this recurring series is charged.",
        "schedule": "Confirm the effective recurring schedule.",
        "amount_basis": "Confirm whether the amount is repayment or principal, total or per period.",
        "amount": "Confirm the installment amount.",
        "fee_basis": "Confirm whether the fee is absent, total, or per period.",
        "fee_amount": "Confirm the fee amount.",
        "installments_total": "Confirm the total number of installments.",
        "installments_paid": ("Confirm how many installments have already been paid."),
    }
    confirmed = {str(value) for value in candidate.get("confirmed_fields", [])}
    return [
        {
            "code": f"recurring_{field}",
            "field": field,
            "message": messages.get(
                field,
                f"Confirm {field.replace('_', ' ')} for this recurring series.",
            ),
        }
        for field in (str(value) for value in candidate.get("required_fields", []))
        if field not in confirmed
    ]


def _public_mapping(mapping: dict[str, Any]) -> dict[str, Any] | None:
    if not mapping:
        return None
    if isinstance(mapping.get("fields"), list):
        return mapping
    fields = []
    public_fields = {
        "date",
        "description",
        "amount",
        "settled_amount",
        "settled_currency",
        "executed_fx_rate",
        "direction",
        "currency",
        "account",
        "category",
        "external_id",
        "balance",
    }
    for target, value in mapping.items():
        if target not in public_fields:
            continue
        if not isinstance(value, dict):
            continue
        source_columns = []
        if value.get("column"):
            source_columns.append(str(value["column"]))
        source_columns.extend(str(item) for item in value.get("source_columns", []))
        for key in ("debit_column", "credit_column"):
            if value.get(key):
                source_columns.append(str(value[key]))
        fields.append(
            {
                "canonical_field": (
                    "transaction_id" if target == "external_id" else target
                ),
                "source_columns": list(dict.fromkeys(source_columns)),
                "transformation": value.get("mode") or value.get("strategy"),
                "confidence": (
                    float(value["confidence"])
                    if value.get("confidence") is not None
                    else None
                ),
            }
        )
    return {
        "fields": fields,
        "date_format": mapping.get("date_format"),
        "decimal_separator": mapping.get("decimal_separator"),
        "amount_direction": (
            mapping.get("amount", {}).get("mode")
            if isinstance(mapping.get("amount"), dict)
            else None
        ),
        "default_currency": mapping.get("default_currency"),
        "default_account_id": mapping.get("default_account_id"),
        "answers": dict(mapping.get("clarification_answers") or {}),
        "requires_historical_fx_input": bool(
            mapping.get("requires_historical_fx_input")
            or (mapping.get("fx_preflight") or {}).get("missing_rows")
        ),
    }


def _public_entity_matches(values: tuple[dict, ...]) -> list[dict[str, Any]]:
    result = []
    for value in values:
        source = str(value.get("source_value") or value.get("source_name") or "Unknown")
        resolution = str(value.get("resolution") or "unresolved")
        if resolution not in {"reuse", "create", "unresolved"}:
            resolution = "unresolved"
        currency = str(value.get("currency") or "").strip().upper() or None
        raw_count = value.get("transaction_count")
        transaction_count = (
            int(raw_count)
            if isinstance(raw_count, (int, float)) and not isinstance(raw_count, bool)
            else None
        )
        result.append(
            {
                "source_value": source,
                "entity_id": value.get("entity_id"),
                "entity_name": value.get("entity_name") or value.get("suggested_name"),
                "path": list(value["path"]) if value.get("path") else None,
                "resolution": resolution,
                "confidence": value.get("confidence"),
                "proposal_key": value.get("proposal_key"),
                "entity_type": value.get("category_type") or value.get("account_type"),
                "currency": currency,
                "transaction_count": transaction_count,
            }
        )
    return result


def _public_entity_setup(entity_setup: dict[str, Any]) -> dict[str, Any]:
    category_source = entity_setup.get("category_source")
    if category_source not in {"csv", "strategy"}:
        category_source = None
    return {
        "mapping_confirmed_at": _string_or_none(
            entity_setup.get("mapping_confirmed_at")
        ),
        "accounts_confirmed_at": _string_or_none(
            entity_setup.get("accounts_confirmed_at")
        ),
        "categories_confirmed_at": _string_or_none(
            entity_setup.get("categories_confirmed_at")
        ),
        "category_source": category_source,
        "strategy_id": _string_or_none(entity_setup.get("strategy_id")),
    }


def _public_questions(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    questions = []
    for index, value in enumerate(mapping.get("questions", [])):
        if not isinstance(value, dict):
            continue
        questions.append(
            {
                "id": str(value.get("id") or value.get("field") or index),
                "prompt": str(
                    value.get("prompt") or value.get("question") or "Clarify mapping"
                ),
                "options": list(value.get("options") or []),
            }
        )
    return questions


def _date_range(mapping: dict[str, Any]) -> dict[str, str] | None:
    value = mapping.get("date_range")
    return dict(value) if isinstance(value, dict) else None


def _currencies(mapping: dict[str, Any]) -> list[str]:
    values = mapping.get("currencies")
    if isinstance(values, list):
        return [str(value) for value in values]
    default = mapping.get("default_currency")
    return [str(default)] if default else []


def _mapped_value(
    raw: dict[str, str | None], mapping: dict[str, Any], key: str
) -> str | None:
    rule = mapping.get(key)
    if not isinstance(rule, dict) or not rule.get("column"):
        return None
    return raw.get(str(rule["column"]))


def _mapped_amount(raw: dict[str, str | None], mapping: dict[str, Any]) -> float | None:
    rule = mapping.get("amount")
    if not isinstance(rule, dict):
        return None
    if rule.get("mode") == "debit_credit":
        debit = _decimal_value(raw.get(str(rule.get("debit_column", ""))))
        credit = _decimal_value(raw.get(str(rule.get("credit_column", ""))))
        value = credit if credit is not None else debit
    else:
        value = _decimal_value(raw.get(str(rule.get("column", ""))))
    return float(value) if value is not None else None


def _decimal_value(value: str | None) -> Decimal | None:
    if not value:
        return None
    normalized = value.strip()
    negative = normalized.startswith("(") and normalized.endswith(")")
    normalized = normalized.strip("()").replace(",", "")
    normalized = re.sub(r"[^0-9+\-.]", "", normalized)
    try:
        result = Decimal(normalized)
    except InvalidOperation:
        return None
    return -result if negative else result


def _row_entity(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value.get("name"):
        return None
    return {
        "id": str(value["id"]) if value.get("id") else None,
        "name": str(value["name"]),
        "path": list(value["path"]) if value.get("path") else None,
        "type": (
            str(value.get("type") or value.get("category_type"))
            if str(value.get("type") or value.get("category_type") or "")
            in {"expense", "income"}
            else None
        ),
    }


def _issue_message(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("message") or value.get("code") or "Mapping issue")
    return str(value)


def _issue_detail(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        field = str(value.get("field") or "") or None
        return {
            "code": str(value.get("code") or "unknown"),
            "message": _issue_message(value),
            "field": field,
        }
    return {"code": "unknown", "message": str(value), "field": None}


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
