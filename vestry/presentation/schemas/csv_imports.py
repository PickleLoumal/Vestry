"""API schemas for conversational CSV imports."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from vestry.imports.contracts import CsvImportRowPage, CsvImportSession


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


class CsvImportEntityMatchResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    source_value: str
    entity_id: str | None = None
    entity_name: str | None = None
    path: list[str] | None = None
    resolution: Literal["reuse", "create", "unresolved"]
    confidence: float | None = None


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


class CsvImportReconciliationAccountResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    account_id: str
    name: str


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
    questions: list[CsvImportQuestionResponse]
    proposal_groups: list[CsvImportProposalGroupReferenceResponse]
    proposal_warnings: list[str]
    reconciliation_accounts: list[CsvImportReconciliationAccountResponse]
    allowed_actions: list[str]
    error: str | None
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
        counts = _public_counts(session.counts)
        return cls.model_validate(
            {
                "id": session.id,
                "status": session.status.value,
                "version": session.version,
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
                "questions": _public_questions(session.mapping),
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


class CsvImportRowResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    row_number: int
    date: str | None
    description: str | None
    amount: float | None
    currency: str | None
    account: CsvImportRowEntityResponse | None
    counter_account: CsvImportRowEntityResponse | None
    category: CsvImportRowEntityResponse | None
    transaction_type: str | None
    semantic: CsvImportRowSemanticResponse | None
    decision: Literal["pending", "include", "exclude"]
    duplicate_status: Literal["none", "exact", "possible"]
    confidence: float
    issues: list[str]
    raw: dict[str, str | None]


class CsvImportRowPageResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[CsvImportRowResponse]
    page: int
    page_size: int
    total: int
    pages: int

    @classmethod
    def from_domain(
        cls,
        result: CsvImportRowPage,
        *,
        mapping: dict[str, Any],
    ) -> CsvImportRowPageResponse:
        confidence_values = [
            float(value.get("confidence", 0.5))
            for value in mapping.values()
            if isinstance(value, dict) and value.get("column")
        ]
        mapping_confidence = min(confidence_values, default=0.5)
        items = []
        for row in result.items:
            normalized = row.normalized_data
            raw = {
                str(key): _string_or_none(value) for key, value in row.raw_data.items()
            }
            duplicate_status = "none"
            if row.duplicate:
                duplicate_status = str(row.duplicate.get("status") or "possible")
                if duplicate_status not in {"exact", "possible"}:
                    duplicate_status = "possible"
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
                    "account": _row_entity(normalized.get("account")),
                    "counter_account": _row_entity(
                        normalized.get("counter_account")
                    ),
                    "category": _row_entity(normalized.get("category")),
                    "transaction_type": normalized.get("transaction_type"),
                    "semantic": (
                        dict(row.relationship) if row.relationship is not None else None
                    ),
                    "decision": row.decision,
                    "duplicate_status": duplicate_status,
                    "confidence": row.confidence
                    if row.confidence is not None
                    else mapping_confidence,
                    "issues": [_issue_message(issue) for issue in row.issues],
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


class CsvImportMappingUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    mapping: dict[str, Any]

    def to_domain_mapping(self) -> dict[str, Any]:
        """Translate the public workspace shape into deterministic mapping rules."""

        fields = self.mapping.get("fields")
        if not isinstance(fields, list):
            # Internal callers and older persisted sessions already use the domain
            # shape. Keep accepting it so re-analysis remains backward compatible.
            return dict(self.mapping)

        result: dict[str, Any] = {
            "questions": [],
        }
        simple_target_names = {
            "transaction_id": "external_id",
            "merchant": "description",
        }
        debit_column: str | None = None
        credit_column: str | None = None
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
                continue
            if canonical == "credit":
                credit_column = source_columns[0]
                continue
            target = simple_target_names.get(canonical, canonical)
            rule: dict[str, Any] = {
                "column": source_columns[0],
                "source_columns": source_columns,
                "confidence": float(raw_field.get("confidence") or 1.0),
                "confirmed": True,
            }
            transformation = raw_field.get("transformation")
            if transformation:
                rule["strategy"] = str(transformation)
            if target == "amount":
                rule["mode"] = str(
                    self.mapping.get("amount_direction") or transformation or "signed"
                )
            result[target] = rule

        if debit_column and credit_column:
            result["amount"] = {
                "mode": "debit_credit",
                "debit_column": debit_column,
                "credit_column": credit_column,
                "source_columns": [debit_column, credit_column],
                "confidence": 1.0,
                "confirmed": True,
            }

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
            result["clarification_answers"] = {
                str(key): str(value) for key, value in answers.items()
            }
        return result


class CsvImportVersionRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)


class CsvImportApproveRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=255)


def _public_counts(counts: dict[str, int]) -> dict[str, int | None]:
    total = int(counts.get("total", 0))
    included = int(counts.get("included", 0))
    duplicates = int(counts.get("duplicates", 0))
    exceptions = int(counts.get("issues", counts.get("exceptions", 0)))
    return {
        "total": total,
        "importable": max(0, total - duplicates - exceptions),
        "included": included,
        "excluded": int(counts.get("excluded", 0)),
        "duplicates": duplicates,
        "exceptions": exceptions,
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
    }


def _public_entity_matches(values: tuple[dict, ...]) -> list[dict[str, Any]]:
    result = []
    for value in values:
        source = str(value.get("source_value") or value.get("source_name") or "Unknown")
        resolution = str(value.get("resolution") or "unresolved")
        if resolution not in {"reuse", "create", "unresolved"}:
            resolution = "unresolved"
        result.append(
            {
                "source_value": source,
                "entity_id": value.get("entity_id"),
                "entity_name": value.get("entity_name") or value.get("suggested_name"),
                "path": list(value["path"]) if value.get("path") else None,
                "resolution": resolution,
                "confidence": value.get("confidence"),
            }
        )
    return result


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
    }


def _issue_message(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("message") or value.get("code") or "Mapping issue")
    return str(value)


def _string_or_none(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)
