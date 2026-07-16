"""Deterministic baseline analysis for uploaded transaction CSV files."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import PurePath
from uuid import UUID

from vestry.config import settings
from vestry.imports.ai_mapping import CSV_MAPPING_PRIVACY_NOTICE, CsvMappingResult
from vestry.imports.contracts import CsvImportRow, CsvImportSession, CsvImportStatus
from vestry.imports.matching import (
    AccountCandidate,
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
    SourceCategoryPath,
    TransactionCandidate,
    detect_transaction_duplicates,
    resolve_account,
    resolve_category,
    transaction_fingerprint,
)
from vestry.imports.normalization import (
    CsvNormalizationDefaults,
    decode_base64_json_metadata,
    normalize_csv_row,
)
from vestry.imports.parser import CsvColumnKind, CsvProfile, parse_csv
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    CsvSemanticClassification,
    select_semantic_review_rows,
)
from vestry.imports.store import CsvImportStore

_HEADER_SYNONYMS: dict[str, frozenset[str]] = {
    "date": frozenset(
        {
            "date",
            "transactiondate",
            "posteddate",
            "bookingdate",
            "valuedate",
            "日期",
            "交易日期",
            "记账日期",
            "時間",
            "时间",
        }
    ),
    "description": frozenset(
        {
            "description",
            "details",
            "memo",
            "merchant",
            "payee",
            "narration",
            "reference",
            "描述",
            "摘要",
            "商户",
            "商戶",
            "备注",
            "備註",
        }
    ),
    "amount": frozenset(
        {"amount", "transactionamount", "value", "netamount", "金额", "金額"}
    ),
    "debit": frozenset({"debit", "withdrawal", "outflow", "paidout", "支出", "借方"}),
    "credit": frozenset(
        {"credit", "deposit", "inflow", "paidin", "收入", "贷方", "貸方"}
    ),
    "currency": frozenset({"currency", "currencycode", "ccy", "币种", "幣種", "貨幣"}),
    "account": frozenset(
        {
            "account",
            "accountname",
            "accountnumber",
            "card",
            "wallet",
            "账户",
            "賬戶",
            "卡号",
            "卡號",
            "钱包",
        }
    ),
    "category": frozenset(
        {"category", "subcategory", "分类", "分類", "一级分类", "二级分类"}
    ),
    "external_id": frozenset(
        {
            "id",
            "transactionid",
            "referenceid",
            "流水号",
            "流水號",
            "交易编号",
        }
    ),
    "balance": frozenset(
        {"balance", "runningbalance", "availablebalance", "余额", "餘額"}
    ),
}


def _normalize_header(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.casefold(), flags=re.UNICODE)


def _schema_fingerprint(profile: CsvProfile) -> str:
    payload = [
        [column.header, column.inferred_kind.value] for column in profile.columns
    ]
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def infer_column_mapping(profile: CsvProfile) -> dict:
    """Infer safe structural fields; semantic AI may later revise this plan."""

    mapping: dict[str, dict] = {}
    unmatched = list(profile.columns)
    for field, synonyms in _HEADER_SYNONYMS.items():
        match = next(
            (
                column
                for column in unmatched
                if _normalize_header(column.header) in synonyms
            ),
            None,
        )
        if match is None:
            continue
        mapping[field] = {"column": match.header, "confidence": 1.0}
        unmatched.remove(match)

    normalized_headers = {
        _normalize_header(column.header): column.header for column in profile.columns
    }
    primary_category = next(
        (
            normalized_headers[name]
            for name in ("category", "一级分类", "一級分類", "主分类", "主分類")
            if name in normalized_headers
        ),
        None,
    )
    secondary_category = next(
        (
            normalized_headers[name]
            for name in ("subcategory", "二级分类", "二級分類", "子分类", "子分類")
            if name in normalized_headers
        ),
        None,
    )
    if primary_category and secondary_category:
        mapping["category"] = {
            "column": primary_category,
            "columns": [primary_category, secondary_category],
            "source_columns": [primary_category, secondary_category],
            "strategy": "combine",
            "confidence": 1.0,
            "deterministic": True,
        }

    if "date" not in mapping:
        date_columns = [
            column
            for column in unmatched
            if column.inferred_kind in {CsvColumnKind.DATE, CsvColumnKind.DATETIME}
        ]
        if len(date_columns) == 1:
            mapping["date"] = {
                "column": date_columns[0].header,
                "confidence": 0.8,
            }
            unmatched.remove(date_columns[0])

    if "amount" not in mapping and not ({"debit", "credit"} <= mapping.keys()):
        numeric_columns = [
            column
            for column in unmatched
            if column.inferred_kind in {CsvColumnKind.INTEGER, CsvColumnKind.DECIMAL}
        ]
        if len(numeric_columns) == 1:
            mapping["amount"] = {
                "column": numeric_columns[0].header,
                "confidence": 0.7,
            }
            unmatched.remove(numeric_columns[0])

    if "description" not in mapping:
        text_columns = [
            column for column in unmatched if column.inferred_kind is CsvColumnKind.TEXT
        ]
        if len(text_columns) == 1:
            mapping["description"] = {
                "column": text_columns[0].header,
                "confidence": 0.7,
            }

    if "amount" in mapping:
        mapping["amount"]["mode"] = "signed"
    elif {"debit", "credit"} <= mapping.keys():
        mapping["amount"] = {
            "mode": "debit_credit",
            "debit_column": mapping.pop("debit")["column"],
            "credit_column": mapping.pop("credit")["column"],
            "confidence": 1.0,
        }

    missing = []
    if "date" not in mapping:
        missing.append("date")
    if "amount" not in mapping:
        missing.append("amount")
    mapping["questions"] = [
        {
            "field": field,
            "question": f"Which CSV column contains the transaction {field}?",
        }
        for field in missing
    ]
    return mapping


@dataclass(frozen=True, slots=True)
class CsvImportAnalysisContext:
    accounts: tuple[ExistingAccount, ...] = ()
    categories: tuple[ExistingCategory, ...] = ()
    transactions: tuple[ExistingTransaction, ...] = ()
    default_currency: str = settings.default_reporting_currency


AnalysisContextProvider = Callable[
    [str, UUID],
    Awaitable[CsvImportAnalysisContext],
]
AiMappingAnalyzer = Callable[[CsvProfile, dict], Awaitable[CsvMappingResult | None]]
SemanticAnalyzer = Callable[
    [tuple[CsvImportRow, ...], dict, CsvImportAnalysisContext],
    Awaitable[CsvSemanticBatchResult | None],
]


async def _empty_context(
    _owner_user_id: str, _ledger_id: UUID
) -> CsvImportAnalysisContext:
    return CsvImportAnalysisContext()


class CsvImportAnalysisService:
    def __init__(
        self,
        *,
        store: CsvImportStore,
        context_provider: AnalysisContextProvider = _empty_context,
        ai_mapping_analyzer: AiMappingAnalyzer | None = None,
        semantic_analyzer: SemanticAnalyzer | None = None,
    ) -> None:
        self._store = store
        self._context_provider = context_provider
        self._ai_mapping_analyzer = ai_mapping_analyzer
        self._semantic_analyzer = semantic_analyzer

    async def analyze_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        session = await self._store.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        raw_bytes = await self._store.get_raw_bytes(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None or raw_bytes is None or session.version != version:
            raise KeyError(session_id)

        async def initialize_mapping(profile: CsvProfile) -> tuple[str, dict]:
            schema_fingerprint = _schema_fingerprint(profile)
            mapping = infer_column_mapping(profile)
            learned_mapping = await self._store.get_learned_mapping(
                owner_user_id=owner_user_id,
                ledger_id=session.ledger_id,
                schema_fingerprint=schema_fingerprint,
            )
            if learned_mapping:
                _merge_confirmed_mapping(mapping, learned_mapping)
            _merge_session_mapping(mapping, session.mapping)
            mapping["questions"] = []
            return schema_fingerprint, mapping

        profile = parse_csv(raw_bytes, filename=session.filename)
        schema_fingerprint, mapping = await initialize_mapping(profile)
        if self._ai_mapping_analyzer is not None:
            try:
                ai_result = await self._ai_mapping_analyzer(profile, mapping)
            except Exception:
                mapping["ai_warnings"] = [
                    "AI file-schema analysis was unavailable."
                ]
                _block_schema_execution(
                    mapping,
                    "AI file-schema analysis failed; review the mapping before import.",
                )
            else:
                if ai_result is not None:
                    header_selection = ai_result.plan.header_selection
                    if header_selection is None:
                        _block_schema_execution(
                            mapping,
                            "AI did not identify the CSV header and data boundary.",
                        )
                    elif (
                        header_selection.header_row_index is not None
                        and header_selection.header_row_index
                        >= len(profile.source_prefix_rows)
                    ):
                        _block_schema_execution(
                            mapping,
                            (
                                "AI selected a header row outside the inspected "
                                "source prefix."
                            ),
                        )
                    elif header_selection.header_row_index != profile.header_row_index:
                        profile = parse_csv(
                            raw_bytes,
                            filename=session.filename,
                            header_row_index=header_selection.header_row_index,
                        )
                        schema_fingerprint, mapping = await initialize_mapping(profile)
                    _merge_ai_mapping(mapping, ai_result, profile)
                    _validate_schema_plan(
                        mapping=mapping,
                        result=ai_result,
                        profile=profile,
                    )
        missing = [field for field in ("date", "amount") if field not in mapping]
        mapping["questions"] = [
            {
                "field": field,
                "question": f"Which CSV column contains the transaction {field}?",
            }
            for field in missing
        ] + list(mapping.get("questions", []))
        context = await self._context_provider(owner_user_id, session.ledger_id)
        _detect_structured_external_id_mapping(profile=profile, mapping=mapping)
        if mapping.get("default_account_id") and not any(
            account.account_id == str(mapping["default_account_id"])
            for account in context.accounts
        ):
            mapping.pop("default_account_id", None)
        _prepare_default_account_mapping(
            mapping=mapping,
            filename=session.filename,
            context=context,
        )
        staged_rows, account_matches, category_matches = _analyze_rows(
            profile=profile,
            mapping=mapping,
            context=context,
        )
        semantic_rows = select_semantic_review_rows(staged_rows, mapping=mapping)
        if semantic_rows and self._semantic_analyzer is not None:
            try:
                semantic_result = await self._semantic_analyzer(
                    semantic_rows,
                    mapping,
                    context,
                )
            except Exception:
                semantic_result = None
            staged_rows = _apply_semantic_result(
                staged_rows,
                selected_rows=semantic_rows,
                result=semantic_result,
                context=context,
                analysis_layer=2,
            )
            deep_review_rows = tuple(
                row
                for row in staged_rows
                if row.relationship is not None and row.decision == "pending"
            )
            deep_review_triggered = (
                len(deep_review_rows)
                > settings.csv_import_semantic_escalation_threshold
            )
            if deep_review_triggered:
                review_mapping = {
                    **mapping,
                    "semantic_review_round": 3,
                }
                try:
                    deep_review_result = await self._semantic_analyzer(
                        deep_review_rows,
                        review_mapping,
                        context,
                    )
                except Exception:
                    deep_review_result = None
                staged_rows = _apply_semantic_result(
                    staged_rows,
                    selected_rows=deep_review_rows,
                    result=deep_review_result,
                    context=context,
                    analysis_layer=3,
                )
            mapping["semantic_analysis"] = {
                "layer": 2,
                "selected": len(semantic_rows),
                "resolved": sum(
                    row.relationship is not None
                    and row.relationship.get("status") == "auto_resolved"
                    for row in staged_rows
                ),
                "needs_confirmation": sum(
                    row.relationship is not None
                    and row.relationship.get("status") == "needs_confirmation"
                    for row in staged_rows
                ),
                "mirrored_rows_excluded": sum(
                    row.relationship is not None
                    and row.relationship.get("status") == "mirrored_row_excluded"
                    for row in staged_rows
                ),
                "deep_review_triggered": deep_review_triggered,
                "deep_review_selected": (
                    len(deep_review_rows) if deep_review_triggered else 0
                ),
                "manual_confirmation": sum(
                    row.relationship is not None and row.decision == "pending"
                    for row in staged_rows
                ),
            }
        normalized_dates = [
            str(row.normalized_data["date"])
            for row in staged_rows
            if row.normalized_data.get("date")
        ]
        if normalized_dates:
            mapping["date_range"] = {
                "start": min(normalized_dates),
                "end": max(normalized_dates),
            }
        mapping["currencies"] = sorted(
            {
                str(row.normalized_data["currency"])
                for row in staged_rows
                if row.normalized_data.get("currency")
            }
        )
        if any(row.decision == "pending" for row in staged_rows):
            mapping["questions"].append(
                {
                    "field": "rows",
                    "question": (
                        "Resolve the issues on pending rows before import."
                    ),
                }
            )
        status = (
            CsvImportStatus.NEEDS_INPUT
            if mapping["questions"]
            else CsvImportStatus.READY
        )
        return await self._store.complete_analysis(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
            profile=profile,
            schema_fingerprint=schema_fingerprint,
            mapping=mapping,
            status=status,
            rows=staged_rows,
            account_matches=account_matches,
            category_matches=category_matches,
        )


def _detect_structured_external_id_mapping(
    *,
    profile: CsvProfile,
    mapping: dict,
) -> None:
    """Detect a column whose non-empty values are base64 JSON objects with ids."""

    if mapping.get("external_id"):
        return
    for column_index, header in enumerate(profile.headers):
        non_empty_count = 0
        all_values_have_ids = True
        for row in profile.rows:
            if column_index >= len(row.values):
                continue
            value = row.values[column_index].strip()
            if not value:
                continue
            non_empty_count += 1
            payload = decode_base64_json_metadata(value)
            if (
                not isinstance(payload, dict)
                or not isinstance(payload.get("id"), str)
                or not payload["id"].strip()
            ):
                all_values_have_ids = False
                break
        if non_empty_count and all_values_have_ids:
            mapping["external_id"] = {
                "column": header,
                "source_columns": [header],
                "strategy": "base64_json_id",
                "confidence": 1.0,
                "deterministic": True,
            }
            return


_DIRECTION_ISSUE_CODES = {
    "neutral_transaction",
    "unknown_transaction_direction",
    "excluded_source_direction",
}


def _semantic_relationship(decision, *, status: str, layer: int) -> dict:
    return {
        "layer": layer,
        "status": status,
        "classification": decision.classification.value,
        "confidence": decision.confidence,
        "reason": decision.reason,
        "related_row_numbers": list(decision.related_row_numbers),
        "source_account": decision.source_account,
        "destination_account": decision.destination_account,
    }


def _manual_semantic_row(
    row: CsvImportRow,
    *,
    message: str,
    layer: int,
) -> CsvImportRow:
    issues = (
        *(
            issue
            for issue in row.issues
            if not isinstance(issue, dict)
            or issue.get("code")
            not in {
                "semantic_analysis_unresolved",
                "semantic_confirmation_required",
            }
        ),
        {
            "code": "semantic_analysis_unresolved",
            "message": message,
            "field": "relationship",
        },
    )
    return replace(
        row,
        decision="pending",
        issues=issues,
        relationship={
            "layer": layer,
            "status": "needs_confirmation",
            "classification": "unknown",
            "confidence": 0.0,
            "reason": message,
            "related_row_numbers": [],
            "source_account": None,
            "destination_account": None,
        },
    )


def _apply_semantic_result(
    rows: tuple[CsvImportRow, ...],
    *,
    selected_rows: tuple[CsvImportRow, ...],
    result: CsvSemanticBatchResult | None,
    context: CsvImportAnalysisContext,
    analysis_layer: int,
) -> tuple[CsvImportRow, ...]:
    selected_numbers = {row.row_number for row in selected_rows}
    decisions = (
        {decision.row_number: decision for decision in result.decisions}
        if result is not None
        else {}
    )
    unresolved = set(result.unresolved_row_numbers if result is not None else ())
    output: list[CsvImportRow] = []
    for row in rows:
        if row.row_number not in selected_numbers:
            output.append(row)
            continue
        decision = decisions.get(row.row_number)
        if decision is None or row.row_number in unresolved:
            output.append(
                _manual_semantic_row(
                    row,
                    message=(
                        "AI semantic analysis could not resolve this row; "
                        "confirm it manually."
                    ),
                    layer=analysis_layer + 1,
                )
            )
            continue

        normalized_data = dict(row.normalized_data)
        is_transfer = decision.classification in {
            CsvSemanticClassification.TRANSFER,
            CsvSemanticClassification.CREDIT_CARD_PAYMENT,
        }
        source_account = None
        destination_account = None
        if is_transfer:
            normalized_data.pop("category", None)
            source_account = _resolve_semantic_account_shape(
                decision.source_account,
                rows=rows,
                context=context,
            )
            destination_account = _resolve_semantic_account_shape(
                decision.destination_account,
                rows=rows,
                context=context,
            )
            if source_account is not None:
                normalized_data["account"] = source_account
            if destination_account is not None:
                normalized_data["counter_account"] = destination_account
        else:
            posting_account_name = (
                decision.source_account
                if decision.classification is CsvSemanticClassification.EXPENSE
                else decision.destination_account
            )
            posting_account = _resolve_semantic_account_shape(
                posting_account_name,
                rows=rows,
                context=context,
            )
            if posting_account is not None:
                normalized_data["account"] = posting_account

        transfer_is_complete = (
            not is_transfer
            or (
                source_account is not None
                and destination_account is not None
                and (
                    source_account.get("id") or source_account.get("proposal_key")
                )
                != (
                    destination_account.get("id")
                    or destination_account.get("proposal_key")
                )
            )
        )
        auto_resolved = (
            decision.confidence >= 0.9
            and not decision.requires_user_confirmation
            and decision.classification is not CsvSemanticClassification.UNKNOWN
            and transfer_is_complete
        )
        relationship = _semantic_relationship(
            decision,
            status="auto_resolved" if auto_resolved else "needs_confirmation",
            layer=analysis_layer,
        )
        if decision.classification in {
            CsvSemanticClassification.EXPENSE,
            CsvSemanticClassification.INCOME,
            CsvSemanticClassification.REFUND,
        }:
            normalized_data["transaction_type"] = (
                "income"
                if decision.classification
                in {CsvSemanticClassification.INCOME, CsvSemanticClassification.REFUND}
                else "expense"
            )
        elif decision.classification in {
            CsvSemanticClassification.TRANSFER,
            CsvSemanticClassification.CREDIT_CARD_PAYMENT,
        }:
            normalized_data["transaction_type"] = "transfer"

        account_shape = normalized_data.get("account")
        account_is_resolved = isinstance(account_shape, dict) and bool(
            account_shape.get("id") or account_shape.get("proposal_key")
        )
        superseded_issue_codes = {
            *_DIRECTION_ISSUE_CODES,
            "semantic_analysis_unresolved",
            "semantic_confirmation_required",
        }
        if account_is_resolved:
            superseded_issue_codes.add("unresolved_account")
        remaining_issues = tuple(
            issue
            for issue in row.issues
            if not isinstance(issue, dict)
            or issue.get("code") not in superseded_issue_codes
        )
        if (
            decision.classification is CsvSemanticClassification.EXCLUDE
            and auto_resolved
        ):
            next_decision = "exclude"
        elif auto_resolved and not remaining_issues:
            next_decision = "include"
        else:
            next_decision = "pending"
            remaining_issues = (
                *remaining_issues,
                {
                    "code": "semantic_confirmation_required",
                    "message": (
                        f"AI suggests {decision.classification.value}: "
                        f"{decision.reason}"
                    ),
                    "field": "relationship",
                },
            )
        output.append(
            replace(
                row,
                normalized_data=normalized_data,
                confidence=min(float(row.confidence or 1.0), decision.confidence),
                decision=next_decision,
                issues=remaining_issues,
                relationship=relationship,
            )
        )
    return _collapse_linked_transfer_rows(
        original_rows=rows,
        analyzed_rows=tuple(output),
        decisions=decisions,
    )


def _source_transfer_ids(row: CsvImportRow) -> tuple[str, ...]:
    linked: list[str] = []
    for value in row.raw_data.values():
        metadata = decode_base64_json_metadata(str(value or "").strip())
        if metadata is None:
            continue
        for related_id in metadata.get("transferBillsId") or ():
            normalized = str(related_id).strip()
            if normalized:
                linked.append(normalized)
    return tuple(linked)


def _collapse_linked_transfer_rows(
    *,
    original_rows: tuple[CsvImportRow, ...],
    analyzed_rows: tuple[CsvImportRow, ...],
    decisions: dict,
) -> tuple[CsvImportRow, ...]:
    """Collapse mutually linked two-sided rows into one deterministic transfer."""

    analyzed_by_number = {row.row_number: row for row in analyzed_rows}
    by_external_id = {
        str(row.normalized_data.get("external_id")): row
        for row in original_rows
        if row.normalized_data.get("external_id")
    }
    transfer_classes = {
        CsvSemanticClassification.TRANSFER,
        CsvSemanticClassification.CREDIT_CARD_PAYMENT,
    }
    handled: set[int] = set()
    for row in original_rows:
        if row.row_number in handled:
            continue
        linked_rows = [
            by_external_id[external_id]
            for external_id in _source_transfer_ids(row)
            if external_id in by_external_id
        ]
        for related in linked_rows:
            if row.row_number == related.row_number:
                continue
            row_external_id = str(row.normalized_data.get("external_id") or "")
            if row_external_id not in _source_transfer_ids(related):
                continue
            row_decision = decisions.get(row.row_number)
            related_decision = decisions.get(related.row_number)
            if (
                row_decision is None
                or related_decision is None
                or row_decision.classification not in transfer_classes
                or related_decision.classification not in transfer_classes
                or min(row_decision.confidence, related_decision.confidence) < 0.9
            ):
                continue
            pair = (row, related)
            source = next(
                (
                    candidate
                    for candidate in pair
                    if candidate.normalized_data.get("transaction_type") == "expense"
                ),
                None,
            )
            destination = next(
                (
                    candidate
                    for candidate in pair
                    if candidate.normalized_data.get("transaction_type") == "income"
                ),
                None,
            )
            if source is None or destination is None:
                continue
            if (
                source.normalized_data.get("amount")
                != destination.normalized_data.get("amount")
                or source.normalized_data.get("currency")
                != destination.normalized_data.get("currency")
            ):
                continue
            source_account = source.normalized_data.get("account")
            destination_account = destination.normalized_data.get("account")
            if not isinstance(source_account, dict) or not isinstance(
                destination_account, dict
            ):
                continue
            source_identity = source_account.get("id") or source_account.get(
                "proposal_key"
            )
            destination_identity = destination_account.get(
                "id"
            ) or destination_account.get("proposal_key")
            if not source_identity or not destination_identity:
                continue
            if source_identity == destination_identity:
                continue

            analyzed_source = analyzed_by_number[source.row_number]
            source_data = dict(analyzed_source.normalized_data)
            source_data.pop("category", None)
            source_data.update(
                {
                    "transaction_type": "transfer",
                    "account": dict(source_account),
                    "counter_account": dict(destination_account),
                }
            )
            source_issues = tuple(
                issue
                for issue in analyzed_source.issues
                if not isinstance(issue, dict)
                or issue.get("code") != "semantic_confirmation_required"
            )
            confidence = min(row_decision.confidence, related_decision.confidence)
            analyzed_by_number[source.row_number] = replace(
                analyzed_source,
                normalized_data=source_data,
                confidence=confidence,
                decision="pending" if source_issues else "include",
                issues=source_issues,
                relationship={
                    "layer": 2,
                    "status": "auto_resolved",
                    "classification": row_decision.classification.value,
                    "confidence": confidence,
                    "reason": (
                        "Mutual source metadata links both sides of one transfer."
                    ),
                    "related_row_numbers": [destination.row_number],
                    "source_account": source_account.get("name"),
                    "destination_account": destination_account.get("name"),
                },
            )
            analyzed_destination = analyzed_by_number[destination.row_number]
            analyzed_by_number[destination.row_number] = replace(
                analyzed_destination,
                decision="exclude",
                issues=tuple(
                    issue
                    for issue in analyzed_destination.issues
                    if not isinstance(issue, dict)
                    or issue.get("code") != "semantic_confirmation_required"
                ),
                relationship={
                    "layer": 2,
                    "status": "mirrored_row_excluded",
                    "classification": "exclude",
                    "confidence": confidence,
                    "reason": "The linked source row represents this transfer once.",
                    "related_row_numbers": [source.row_number],
                    "source_account": source_account.get("name"),
                    "destination_account": destination_account.get("name"),
                },
            )
            handled.update({source.row_number, destination.row_number})
            break
    return tuple(analyzed_by_number[row.row_number] for row in original_rows)


def _resolve_semantic_account_shape(
    name: str | None,
    *,
    rows: tuple[CsvImportRow, ...],
    context: CsvImportAnalysisContext,
) -> dict | None:
    normalized_name = str(name or "").strip().casefold()
    if not normalized_name:
        return None
    account = next(
        (
            account
            for account in context.accounts
            if account.name.strip().casefold() == normalized_name
        ),
        None,
    )
    if account is not None:
        return {"id": account.account_id, "name": account.name}
    for row in rows:
        shape = row.normalized_data.get("account")
        if not isinstance(shape, dict):
            continue
        candidates = (shape.get("name"), shape.get("source_value"))
        if any(
            str(value or "").strip().casefold() == normalized_name
            for value in candidates
        ):
            return dict(shape)
    return None


def _merge_confirmed_mapping(target: dict, learned: dict) -> None:
    field_names = {
        "date",
        "description",
        "amount",
        "currency",
        "account",
        "category",
        "external_id",
        "balance",
        "direction",
    }
    for field in field_names:
        value = learned.get(field)
        if isinstance(value, dict):
            target[field] = {**value, "confirmed": True}
    for field in (
        "date_format",
        "decimal_separator",
        "default_currency",
        "default_account_id",
        "default_category_id",
    ):
        if learned.get(field) is not None:
            target[field] = learned[field]


def _merge_session_mapping(target: dict, session_mapping: dict) -> None:
    for field, value in session_mapping.items():
        if field == "questions" or not isinstance(value, dict):
            continue
        if value.get("confirmed") is True:
            target[field] = dict(value)
    for field in (
        "date_format",
        "decimal_separator",
        "default_currency",
        "default_account_id",
        "default_category_id",
        "currency_aliases",
    ):
        if session_mapping.get(field) is not None:
            target[field] = session_mapping[field]
    if isinstance(session_mapping.get("clarification_answers"), dict):
        target["clarification_answers"] = dict(
            session_mapping["clarification_answers"]
        )


def _block_schema_execution(mapping: dict, message: str) -> None:
    mapping["execution_blocked"] = True
    mapping["execution_block_issue"] = {
        "code": "incomplete_schema_plan",
        "message": message,
        "field": "mapping",
    }
    questions = mapping.setdefault("questions", [])
    if not any(item.get("id") == "review-schema-plan" for item in questions):
        questions.append(
            {
                "id": "review-schema-plan",
                "field": "mapping",
                "question": message,
            }
        )


def _validate_schema_plan(
    *,
    mapping: dict,
    result: CsvMappingResult,
    profile: CsvProfile,
) -> None:
    if result.status != "ready":
        _block_schema_execution(
            mapping,
            "AI file-schema analysis needs review before deterministic import.",
        )
    header_selection = result.plan.header_selection
    if (
        header_selection is None
        or header_selection.header_row_index != profile.header_row_index
    ):
        _block_schema_execution(
            mapping,
            "The selected header boundary could not be validated against the file.",
        )

    target_fields = {item.target_field.value for item in result.plan.field_mappings}
    has_date = bool({"transaction_date", "posted_date"} & target_fields)
    has_amount = "amount" in target_fields or {
        "debit_amount",
        "credit_amount",
    } <= target_fields
    if not has_date or not has_amount:
        _block_schema_execution(
            mapping,
            "AI did not provide complete date and amount column mappings.",
        )

    direction_rule = result.plan.direction_rule
    if direction_rule is not None:
        if direction_rule.source_header not in profile.headers:
            _block_schema_execution(
                mapping,
                "The direction rule references a column outside the selected header.",
            )
            return
        column_index = profile.headers.index(direction_rule.source_header)
        observed = {
            unicodedata.normalize("NFKC", row.values[column_index]).strip().casefold()
            for row in profile.rows
            if column_index < len(row.values) and row.values[column_index].strip()
        }
        covered = {
            unicodedata.normalize("NFKC", value).strip().casefold()
            for value in direction_rule.value_map
        }
        if observed - covered:
            _block_schema_execution(
                mapping,
                (
                    "The direction rule does not cover every value found in its "
                    "source column."
                ),
            )

    amount_mapping = next(
        (
            item
            for item in result.plan.field_mappings
            if item.target_field.value == "amount"
        ),
        None,
    )
    if amount_mapping is None or amount_mapping.strategy.value != "decimal_parse":
        return
    amount_headers = [
        header for header in amount_mapping.source_headers if header in profile.headers
    ]
    if not amount_headers:
        return
    amount_index = profile.headers.index(amount_headers[0])
    amount_values = [
        unicodedata.normalize("NFKC", row.values[amount_index]).strip()
        for row in profile.rows
        if amount_index < len(row.values) and row.values[amount_index].strip()
    ]
    has_explicit_negative = any(
        value.startswith(("-", "\N{MINUS SIGN}", "(")) for value in amount_values
    )
    if amount_values and not has_explicit_negative and direction_rule is None:
        _block_schema_execution(
            mapping,
            "Unsigned amounts require a complete source-direction relationship.",
        )


def _merge_ai_mapping(
    mapping: dict,
    result: CsvMappingResult,
    profile: CsvProfile,
) -> None:
    known_headers = set(profile.headers)
    mapping["ai_schema_status"] = result.status
    if result.plan.header_selection is not None:
        mapping["header_selection"] = result.plan.header_selection.model_dump(
            mode="json"
        )
    target_names = {
        "transaction_date": "date",
        "posted_date": "date",
        "description": "description",
        "merchant": "description",
        "amount": "amount",
        "currency": "currency",
        "account": "account",
        "category": "category",
        "source_transaction_id": "external_id",
        "balance": "balance",
        "reference": "description",
        "notes": "description",
    }
    debit_mapping = None
    credit_mapping = None
    for suggestion in result.plan.field_mappings:
        source_headers = [
            header for header in suggestion.source_headers if header in known_headers
        ]
        if suggestion.strategy.value != "constant" and not source_headers:
            continue
        target_name = suggestion.target_field.value
        if target_name == "debit_amount":
            debit_mapping = suggestion
            continue
        if target_name == "credit_amount":
            credit_mapping = suggestion
            continue
        target = target_names.get(target_name)
        if target is None:
            continue
        if suggestion.strategy.value == "constant":
            if target == "currency" and suggestion.constant_value:
                mapping["default_currency"] = suggestion.constant_value.upper()
            continue
        current = mapping.get(target)
        current_confidence = (
            float(current.get("confidence", 0.0)) if isinstance(current, dict) else 0.0
        )
        if isinstance(current, dict) and current.get("confirmed"):
            continue
        if current is not None and current_confidence >= suggestion.confidence:
            continue
        rule = {
            "column": source_headers[0],
            "source_columns": source_headers,
            "strategy": suggestion.strategy.value,
            "confidence": suggestion.confidence,
            "ai_suggested": True,
        }
        if target == "amount":
            rule["mode"] = "signed"
        if target == "date" and suggestion.format_hint:
            mapping["date_format"] = suggestion.format_hint
        mapping[target] = rule

    if debit_mapping is not None and credit_mapping is not None:
        debit_headers = [
            header for header in debit_mapping.source_headers if header in known_headers
        ]
        credit_headers = [
            header
            for header in credit_mapping.source_headers
            if header in known_headers
        ]
        confidence = min(debit_mapping.confidence, credit_mapping.confidence)
        current = mapping.get("amount")
        current_confidence = (
            float(current.get("confidence", 0.0)) if isinstance(current, dict) else 0.0
        )
        if (
            debit_headers
            and credit_headers
            and not (isinstance(current, dict) and current.get("confirmed"))
            and confidence > current_confidence
        ):
            mapping["amount"] = {
                "mode": "debit_credit",
                "debit_column": debit_headers[0],
                "credit_column": credit_headers[0],
                "source_columns": [debit_headers[0], credit_headers[0]],
                "confidence": confidence,
                "ai_suggested": True,
            }

    direction_rule = result.plan.direction_rule
    if direction_rule is not None and direction_rule.source_header in known_headers:
        mapping["direction"] = {
            "column": direction_rule.source_header,
            "values": {
                source_value: target.value
                for source_value, target in direction_rule.value_map.items()
            },
            "amount_sign": direction_rule.amount_sign.value,
            "confidence": direction_rule.confidence,
            "ai_suggested": True,
        }
        amount_rule = mapping.get("amount")
        if (
            isinstance(amount_rule, dict)
            and not amount_rule.get("confirmed")
            and direction_rule.amount_sign.value == "absolute"
        ):
            amount_rule["mode"] = "absolute_with_direction"

    description_rule = result.plan.description_rule
    if description_rule is not None:
        source_headers = [
            header
            for header in description_rule.source_headers
            if header in known_headers
        ]
        current_description = mapping.get("description")
        if source_headers and not (
            isinstance(current_description, dict)
            and current_description.get("confirmed")
        ):
            mapping["description"] = {
                "columns": source_headers,
                "source_columns": source_headers,
                "strategy": description_rule.strategy,
                "placeholders": list(description_rule.placeholders),
                "confidence": description_rule.confidence,
                "ai_suggested": True,
            }

    mapping["ai_privacy_notice"] = CSV_MAPPING_PRIVACY_NOTICE
    mapping["ai_account_candidates"] = [
        candidate.model_dump(mode="json")
        for candidate in result.plan.account_candidates
    ]
    mapping["ai_category_candidates"] = [
        candidate.model_dump(mode="json")
        for candidate in result.plan.category_candidates
    ]
    mapping["currency_aliases"] = {
        candidate.source_value: candidate.iso_code
        for candidate in result.plan.currency_candidates
    }
    mapping["candidate_proposals"] = {
        "subscriptions": [
            candidate.model_dump(mode="json")
            for candidate in result.plan.subscription_candidates
        ],
        "installments": [
            candidate.model_dump(mode="json")
            for candidate in result.plan.installment_candidates
        ],
    }
    mapping["relationships"] = [
        candidate.model_dump(mode="json")
        for candidate in result.plan.relationship_candidates
    ]
    answered_question_ids = {
        str(key) for key in dict(mapping.get("clarification_answers") or {})
    }
    mapping["questions"].extend(
        {
            "id": question.question_id,
            "question": question.prompt,
            "options": [
                {"value": option, "label": option} for option in question.options
            ],
        }
        for question in result.plan.questions
        if question.question_id not in answered_question_ids
    )
    mapping["ai_warnings"] = [
        *result.plan.warnings,
        *(issue.message for issue in result.errors),
    ]


def _source_account_name(filename: str) -> str:
    stem = PurePath(filename).stem
    cleaned = re.sub(r"[_-]+", " ", stem)
    cleaned = " ".join(cleaned.split())
    return cleaned or "Imported account"


def _account_metadata(source_name: str, currency: str) -> dict:
    normalized = source_name.casefold()
    is_credit_card = any(
        token in normalized
        for token in ("credit card", "visa", "mastercard", "amex", "信用卡")
    )
    digits = "".join(character for character in source_name if character.isdigit())
    return {
        "currency": currency,
        "account_type": "liability" if is_credit_card else "asset",
        "subtype": "credit_card" if is_credit_card else None,
        "card_last4": digits[-4:] if len(digits) >= 4 else None,
    }


def _prepare_default_account_mapping(
    *,
    mapping: dict,
    filename: str,
    context: CsvImportAnalysisContext,
) -> None:
    if mapping.get("account") or mapping.get("default_account_id"):
        return
    source_name = _source_account_name(filename)
    metadata = _account_metadata(source_name, context.default_currency)
    resolution = resolve_account(
        AccountCandidate(
            name=source_name,
            currency=context.default_currency,
            account_type=metadata["account_type"],
            card_last4=metadata["card_last4"],
        ),
        context.accounts,
    )
    if resolution.account_id:
        account = next(
            item
            for item in context.accounts
            if item.account_id == resolution.account_id
        )
        mapping["default_account_id"] = resolution.account_id
        mapping["default_account_match"] = {
            "source_value": source_name,
            "entity_id": resolution.account_id,
            "entity_name": account.name,
            "resolution": "reuse",
            "confidence": resolution.confidence,
        }
        return

    ambiguous = any(item.code == "ambiguous_match" for item in resolution.evidence)
    if ambiguous:
        mapping["default_account_match"] = {
            "source_value": source_name,
            "entity_id": None,
            "entity_name": None,
            "resolution": "unresolved",
            "confidence": 0.0,
        }
        mapping["questions"].append(
            {
                "field": "default_account",
                "question": "Which existing account should receive these transactions?",
                "options": [
                    {"value": account.account_id, "label": account.name}
                    for account in context.accounts
                ],
            }
        )
        return

    proposal = _account_proposal(
        source_value=source_name,
        currency=context.default_currency,
        context=context,
        mapping=mapping,
    )
    reuse = _reuse_ai_suggested_account(
        proposal=proposal,
        source_value=source_name,
        context=context,
    )
    if reuse is not None:
        mapping["default_account_id"] = reuse["entity_id"]
        mapping["default_account_match"] = reuse
        return
    proposal["proposal_key"] = "default-account"
    mapping["default_account_match"] = proposal
    mapping["default_account_proposal"] = {
        **proposal,
        "opening_balance": 0,
    }


def _account_proposal(
    *,
    source_value: str,
    currency: str,
    context: CsvImportAnalysisContext,
    mapping: dict,
) -> dict:
    metadata = _account_metadata(source_value, currency)
    ai_candidate = next(
        (
            candidate
            for candidate in mapping.get("ai_account_candidates", [])
            if str(candidate.get("source_name") or "").strip().casefold()
            == source_value.strip().casefold()
        ),
        None,
    )
    entity_name = source_value
    confidence = 1.0 if not context.accounts else 0.75
    if isinstance(ai_candidate, dict):
        entity_name = str(ai_candidate.get("suggested_name") or source_value).strip()
        confidence = float(ai_candidate.get("confidence") or confidence)
        ai_account_type = str(ai_candidate.get("account_type") or "").casefold()
        if "credit" in ai_account_type or ai_account_type == "liability":
            metadata["account_type"] = "liability"
            metadata["subtype"] = "credit_card" if "credit" in ai_account_type else None
        elif ai_account_type in {"asset", "liability"}:
            metadata["account_type"] = ai_account_type
        if ai_candidate.get("currency"):
            metadata["currency"] = str(ai_candidate["currency"]).upper()
        if ai_candidate.get("last4"):
            metadata["card_last4"] = str(ai_candidate["last4"])
    digest = hashlib.sha256(source_value.casefold().encode("utf-8")).hexdigest()[:16]
    return {
        "source_value": source_value,
        "entity_id": None,
        "entity_name": entity_name,
        "resolution": "create",
        "confidence": confidence,
        **metadata,
        "proposal_key": f"account-{digest}",
    }


def _category_proposal(
    *,
    source_value: str,
    source_path: tuple[str, ...],
    category_type: str,
    mapping: dict,
) -> dict:
    ai_candidate = next(
        (
            candidate
            for candidate in mapping.get("ai_category_candidates", [])
            if str(candidate.get("source_name") or "").strip().casefold()
            == source_value.strip().casefold()
        ),
        None,
    )
    if isinstance(ai_candidate, dict):
        suggested_path = tuple(
            str(value).strip()
            for value in ai_candidate.get("suggested_path", [])
            if str(value).strip()
        )
        if suggested_path:
            source_path = suggested_path
        category_type = str(ai_candidate.get("transaction_type") or category_type)
        confidence = float(ai_candidate.get("confidence") or 1.0)
    else:
        confidence = 1.0
    identity = f"{category_type}:{'/'.join(source_path)}"
    digest = hashlib.sha256(identity.casefold().encode("utf-8")).hexdigest()[:16]
    return {
        "source_value": source_value,
        "entity_id": None,
        "entity_name": source_path[-1] if source_path else source_value,
        "path": list(source_path),
        "resolution": "create",
        "confidence": confidence,
        "category_type": category_type,
        "proposal_key": f"category-{digest}",
    }


def _reuse_ai_suggested_account(
    *,
    proposal: dict,
    source_value: str,
    context: CsvImportAnalysisContext,
) -> dict | None:
    resolution = resolve_account(
        AccountCandidate(
            name=str(proposal["entity_name"]),
            currency=str(proposal.get("currency") or context.default_currency),
            account_type=str(proposal.get("account_type") or "") or None,
            card_last4=proposal.get("card_last4"),
        ),
        context.accounts,
    )
    if resolution.account_id is None:
        return None
    account = next(
        item for item in context.accounts if item.account_id == resolution.account_id
    )
    return {
        "source_value": source_value,
        "entity_id": resolution.account_id,
        "entity_name": account.name,
        "resolution": "reuse",
        "confidence": min(
            float(proposal.get("confidence") or 0.0),
            resolution.confidence,
        ),
        "matched_via": "ai_suggestion",
    }


def _reuse_ai_suggested_category(
    *,
    proposal: dict,
    context: CsvImportAnalysisContext,
) -> dict | None:
    resolution = resolve_category(
        SourceCategoryPath(
            path=tuple(str(value) for value in proposal.get("path", [])),
            category_type=str(proposal.get("category_type") or "") or None,
        ),
        context.categories,
    )
    if resolution.category_id is None:
        return None
    category = next(
        item
        for item in context.categories
        if item.category_id == resolution.category_id
    )
    return {
        "source_value": proposal["source_value"],
        "entity_id": resolution.category_id,
        "entity_name": category.name,
        "path": list(proposal.get("path") or []),
        "resolution": "reuse",
        "confidence": min(
            float(proposal.get("confidence") or 0.0),
            resolution.confidence,
        ),
        "matched_via": "ai_suggestion",
    }


def _analyze_rows(
    *,
    profile: CsvProfile,
    mapping: dict,
    context: CsvImportAnalysisContext,
) -> tuple[tuple[CsvImportRow, ...], tuple[dict, ...], tuple[dict, ...]]:
    rows: list[CsvImportRow] = []
    account_match_by_source: dict[str, dict] = {}
    category_match_by_source: dict[str, dict] = {}
    default_account_match = mapping.get("default_account_match")
    if isinstance(default_account_match, dict):
        account_match_by_source[str(default_account_match["source_value"])] = dict(
            default_account_match
        )
    if mapping.get("execution_blocked"):
        issue = dict(
            mapping.get("execution_block_issue")
            or {
                "code": "incomplete_schema_plan",
                "message": "Review the file-schema plan before import.",
                "field": "mapping",
            }
        )
        return (
            tuple(
                CsvImportRow(
                    id=uuid.uuid4(),
                    row_number=row_number,
                    raw_data=dict(
                        zip(profile.headers, parsed.values, strict=False)
                    ),
                    normalized_data={},
                    confidence=0.0,
                    decision="pending",
                    issues=(issue,),
                    duplicate=None,
                    relationship=None,
                    fingerprint=None,
                    transaction_id=None,
                )
                for row_number, parsed in enumerate(profile.rows, start=1)
            ),
            (),
            (),
        )
    duplicate_candidates = list(context.transactions)

    for row_number, parsed in enumerate(profile.rows, start=1):
        raw = dict(zip(profile.headers, parsed.values, strict=False))
        normalized = normalize_csv_row(
            mapping,
            raw,
            CsvNormalizationDefaults(
                currency=(
                    str(mapping.get("default_currency") or "")
                    or context.default_currency
                ),
                account_id=mapping.get("default_account_id"),
                category_id=mapping.get("default_category_id"),
            ),
        )
        issues = [
            {"code": issue.code, "message": issue.message, "field": issue.field}
            for issue in normalized.issues
        ]
        normalized_data: dict = {}
        confidence_values = [
            float(value.get("confidence", 0.5))
            for value in mapping.values()
            if isinstance(value, dict) and value.get("column")
        ]
        confidence = min(confidence_values, default=0.5)
        fingerprint = None
        duplicate: dict | None = None

        if normalized.draft is not None:
            draft = normalized.draft
            direction_value = (
                draft.direction.value if draft.direction is not None else "unknown"
            )
            normalized_data = {
                "date": draft.transaction_date.isoformat(),
                "description": draft.description or "Imported transaction",
                "amount": float(draft.amount),
                "currency": draft.currency,
                "transaction_type": direction_value,
                "external_id": draft.external_id,
            }
            account_id = draft.account_id
            account_scope_id = account_id
            account_shape: dict | None = None
            if draft.account_source_value:
                resolution = resolve_account(
                    AccountCandidate(
                        name=draft.account_source_value,
                        currency=draft.currency,
                    ),
                    context.accounts,
                )
                account_id = resolution.account_id
                account_scope_id = account_id
                if account_id:
                    account = next(
                        item
                        for item in context.accounts
                        if item.account_id == account_id
                    )
                    match = {
                        "source_value": draft.account_source_value,
                        "entity_id": account_id,
                        "entity_name": account.name,
                        "resolution": "reuse",
                        "confidence": resolution.confidence,
                    }
                    account_shape = {"id": account_id, "name": account.name}
                elif any(
                    item.code == "ambiguous_match" for item in resolution.evidence
                ):
                    match = {
                        "source_value": draft.account_source_value,
                        "entity_id": None,
                        "entity_name": None,
                        "resolution": "unresolved",
                        "confidence": 0.0,
                    }
                    issues.append(
                        {
                            "code": "unresolved_account",
                            "message": (
                                "Multiple existing accounts may match this value."
                            ),
                            "field": "account",
                        }
                    )
                else:
                    proposal = _account_proposal(
                        source_value=draft.account_source_value,
                        currency=draft.currency,
                        context=context,
                        mapping=mapping,
                    )
                    reuse = _reuse_ai_suggested_account(
                        proposal=proposal,
                        source_value=draft.account_source_value,
                        context=context,
                    )
                    if reuse is not None:
                        match = reuse
                        account_id = str(reuse["entity_id"])
                        account_scope_id = account_id
                        account_shape = {
                            "id": account_id,
                            "name": reuse["entity_name"],
                        }
                    else:
                        match = proposal
                        account_scope_id = str(match["proposal_key"])
                        account_shape = {
                            "id": None,
                            "name": match["entity_name"],
                            "source_value": draft.account_source_value,
                            "proposal_key": match["proposal_key"],
                        }
                account_match_by_source[draft.account_source_value] = match
                confidence = min(confidence, float(match["confidence"]))
            elif isinstance(default_account_match, dict):
                if default_account_match.get("resolution") == "reuse":
                    account_scope_id = str(default_account_match["entity_id"])
                    account_shape = {
                        "id": default_account_match["entity_id"],
                        "name": default_account_match["entity_name"],
                    }
                elif default_account_match.get("resolution") == "create":
                    account_scope_id = str(default_account_match["proposal_key"])
                    account_shape = {
                        "id": None,
                        "name": default_account_match["entity_name"],
                        "source_value": default_account_match["source_value"],
                        "proposal_key": default_account_match["proposal_key"],
                    }
                else:
                    issues.append(
                        {
                            "code": "unresolved_account",
                            "message": "Choose an account for these transactions.",
                            "field": "account",
                        }
                    )
            elif account_id:
                account = next(
                    (
                        item
                        for item in context.accounts
                        if item.account_id == account_id
                    ),
                    None,
                )
                account_shape = {
                    "id": account_id,
                    "name": account.name if account else str(account_id),
                }
            else:
                issues.append(
                    {
                        "code": "unresolved_account",
                        "message": "Choose an account for these transactions.",
                        "field": "account",
                    }
                )
            if account_shape:
                normalized_data["account"] = account_shape

            category_id = draft.category_id
            if draft.category_source_value and direction_value in {
                "expense",
                "income",
            }:
                source_path = tuple(
                    part.strip()
                    for part in re.split(r"\s*(?:/|>)\s*", draft.category_source_value)
                    if part.strip()
                )
                resolution = resolve_category(
                    SourceCategoryPath(
                        path=source_path,
                        category_type=direction_value,
                    ),
                    context.categories,
                )
                category_id = resolution.category_id
                if category_id:
                    category = next(
                        item
                        for item in context.categories
                        if item.category_id == category_id
                    )
                    match = {
                        "source_value": draft.category_source_value,
                        "entity_id": category_id,
                        "entity_name": category.name,
                        "path": list(source_path),
                        "resolution": "reuse",
                        "confidence": resolution.confidence,
                    }
                    normalized_data["category"] = {
                        "id": category_id,
                        "name": category.name,
                        "path": list(source_path),
                    }
                else:
                    proposal = _category_proposal(
                        source_value=draft.category_source_value,
                        source_path=source_path,
                        category_type=direction_value,
                        mapping=mapping,
                    )
                    reuse = _reuse_ai_suggested_category(
                        proposal=proposal,
                        context=context,
                    )
                    if reuse is not None:
                        match = reuse
                        category_id = str(reuse["entity_id"])
                        normalized_data["category"] = {
                            "id": category_id,
                            "name": reuse["entity_name"],
                            "path": list(reuse.get("path") or []),
                        }
                    else:
                        match = proposal
                        proposed_path = list(match["path"])
                        normalized_data["category"] = {
                            "id": None,
                            "name": match["entity_name"],
                            "path": proposed_path,
                            "source_value": draft.category_source_value,
                            "proposal_key": match["proposal_key"],
                        }
                category_match_by_source[draft.category_source_value] = match
                confidence = min(confidence, float(match["confidence"]))
            elif category_id:
                category = next(
                    (
                        item
                        for item in context.categories
                        if item.category_id == category_id
                    ),
                    None,
                )
                normalized_data["category"] = {
                    "id": category_id,
                    "name": category.name if category else str(category_id),
                }

            if account_scope_id:
                candidate = TransactionCandidate(
                    account_id=str(account_scope_id),
                    booked_on=draft.transaction_date,
                    amount=draft.amount,
                    currency=draft.currency,
                    description=normalized_data["description"],
                    external_id=draft.external_id,
                )
                fingerprint = transaction_fingerprint(candidate)
                candidate = TransactionCandidate(
                    account_id=candidate.account_id,
                    booked_on=candidate.booked_on,
                    amount=candidate.amount,
                    currency=candidate.currency,
                    description=candidate.description,
                    external_id=candidate.external_id,
                    fingerprint=fingerprint,
                )
                detection = detect_transaction_duplicates(
                    candidate,
                    duplicate_candidates,
                )
                if detection.exact_matches:
                    duplicate = {
                        "status": "exact",
                        "matches": [
                            {
                                "transaction_id": match.transaction_id,
                                "kind": match.match_kind,
                                "confidence": match.confidence,
                            }
                            for match in detection.exact_matches
                        ],
                    }
                elif detection.fuzzy_matches:
                    duplicate = {
                        "status": "possible",
                        "matches": [
                            {
                                "transaction_id": match.transaction_id,
                                "kind": match.match_kind,
                                "confidence": match.confidence,
                            }
                            for match in detection.fuzzy_matches
                        ],
                    }
                    issues.append(
                        {
                            "code": "possible_duplicate",
                            "message": "A similar transaction already exists.",
                            "field": "duplicate",
                        }
                    )
                duplicate_candidates.append(
                    ExistingTransaction(
                        transaction_id=f"csv-row:{row_number}",
                        account_id=candidate.account_id,
                        booked_on=candidate.booked_on,
                        amount=candidate.amount,
                        currency=candidate.currency,
                        description=candidate.description,
                        external_id=candidate.external_id,
                        fingerprint=fingerprint,
                    )
                )

        decision = (
            "exclude"
            if duplicate and duplicate["status"] == "exact"
            else ("pending" if issues else "include")
        )
        rows.append(
            CsvImportRow(
                id=uuid.uuid4(),
                row_number=row_number,
                raw_data=raw,
                normalized_data=normalized_data,
                confidence=round(confidence, 4),
                decision=decision,
                issues=tuple(issues),
                duplicate=duplicate,
                relationship=None,
                fingerprint=fingerprint,
                transaction_id=None,
            )
        )
    return (
        tuple(rows),
        tuple(account_match_by_source[key] for key in sorted(account_match_by_source)),
        tuple(
            category_match_by_source[key] for key in sorted(category_match_by_source)
        ),
    )


__all__ = [
    "CsvImportAnalysisContext",
    "CsvImportAnalysisService",
    "infer_column_mapping",
]
