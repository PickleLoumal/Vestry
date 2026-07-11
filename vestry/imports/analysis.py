"""Deterministic baseline analysis for uploaded transaction CSV files."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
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
from vestry.imports.normalization import CsvNormalizationDefaults, normalize_csv_row
from vestry.imports.parser import CsvColumnKind, CsvProfile, parse_csv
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
    ) -> None:
        self._store = store
        self._context_provider = context_provider
        self._ai_mapping_analyzer = ai_mapping_analyzer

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

        profile = parse_csv(raw_bytes, filename=session.filename)
        schema_fingerprint = _schema_fingerprint(profile)
        mapping = infer_column_mapping(profile)
        learned_mapping = await self._store.get_learned_mapping(
            owner_user_id=owner_user_id,
            ledger_id=session.ledger_id,
            schema_fingerprint=schema_fingerprint,
        )
        if learned_mapping:
            _merge_confirmed_mapping(mapping, learned_mapping)
        for field, value in session.mapping.items():
            if field == "questions" or not isinstance(value, dict):
                continue
            if value.get("confirmed") is True:
                mapping[field] = dict(value)
        for field in (
            "date_format",
            "decimal_separator",
            "default_currency",
            "default_account_id",
            "default_category_id",
            "currency_aliases",
        ):
            if session.mapping.get(field) is not None:
                mapping[field] = session.mapping[field]
        if isinstance(session.mapping.get("clarification_answers"), dict):
            mapping["clarification_answers"] = dict(
                session.mapping["clarification_answers"]
            )
        mapping["questions"] = []
        if self._ai_mapping_analyzer is not None:
            try:
                ai_result = await self._ai_mapping_analyzer(profile, mapping)
            except Exception:
                mapping["ai_warnings"] = [
                    "AI mapping was unavailable; deterministic analysis continued."
                ]
            else:
                if ai_result is not None:
                    _merge_ai_mapping(mapping, ai_result, profile)
        missing = [field for field in ("date", "amount") if field not in mapping]
        mapping["questions"] = [
            {
                "field": field,
                "question": f"Which CSV column contains the transaction {field}?",
            }
            for field in missing
        ] + list(mapping.get("questions", []))
        context = await self._context_provider(owner_user_id, session.ledger_id)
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
        if any(row.issues for row in staged_rows):
            mapping["questions"].append(
                {
                    "field": "rows",
                    "question": (
                        "Resolve the account or category issues on pending rows."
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


def _merge_ai_mapping(
    mapping: dict,
    result: CsvMappingResult,
    profile: CsvProfile,
) -> None:
    known_headers = set(profile.headers)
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
            normalized_data = {
                "date": draft.transaction_date.isoformat(),
                "description": draft.description or "Imported transaction",
                "amount": float(draft.amount),
                "currency": draft.currency,
                "transaction_type": draft.direction.value,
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
            if draft.category_source_value:
                source_path = tuple(
                    part.strip()
                    for part in re.split(r"\s*(?:/|>)\s*", draft.category_source_value)
                    if part.strip()
                )
                resolution = resolve_category(
                    SourceCategoryPath(
                        path=source_path,
                        category_type=draft.direction.value,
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
                        category_type=draft.direction.value,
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
