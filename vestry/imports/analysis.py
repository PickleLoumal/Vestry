"""Deterministic baseline analysis for uploaded transaction CSV files."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from uuid import UUID

from vestry.config import settings
from vestry.imports.ai_mapping import CSV_MAPPING_PRIVACY_NOTICE, CsvMappingResult
from vestry.imports.cash_flow_summary import summarize_csv_cash_flow
from vestry.imports.contracts import CsvImportRow, CsvImportSession, CsvImportStatus
from vestry.imports.fx_preflight import (
    HistoricalFxRateProvider,
    apply_historical_fx_preflight,
    empty_historical_fx_rates,
)
from vestry.imports.ledger_precheck import apply_ledger_precheck
from vestry.imports.matching import (
    AccountCandidate,
    DuplicateMatch,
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
    EXTERNAL_ID_HEADERS,
    CsvNormalizationDefaults,
    currency_from_amount_text,
    decode_base64_json_metadata,
    normalize_csv_row,
)
from vestry.imports.onboarding_extraction import (
    OnboardingEntities,
    extract_onboarding_entities,
)
from vestry.imports.parser import CsvColumnKind, CsvColumnProfile, CsvProfile, parse_csv
from vestry.imports.reconcile import reconcile_rows
from vestry.imports.recurring import (
    detect_deterministic_subscription_candidates,
    pending_recurring_review_count,
)
from vestry.imports.row_readiness import count_rows_to_review
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    CsvSemanticClassification,
    select_semantic_review_rows,
)
from vestry.imports.store import CsvImportStore
from vestry.ledger.currencies import (
    is_supported_currency,
    supported_currency_codes,
)
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS

_HEADER_SYNONYMS: dict[str, frozenset[str]] = {
    "date": frozenset(
        {
            "date",
            "transactiondate",
            "posteddate",
            "bookingdate",
            "valuedate",
            "transactiontime",
            "recordtime",
            "日期",
            "交易日期",
            "记账日期",
            "交易时间",
            "记录时间",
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
            "商品",
        }
    ),
    "amount": frozenset(
        {
            "amount",
            "transactionamount",
            "value",
            "netamount",
            "金额",
            "金額",
            "金额元",
        }
    ),
    "settled_amount": frozenset(
        {
            "settledamount",
            "settlementamount",
            "convertedamount",
            "billingamount",
            "actualamount",
            "结算金额",
            "結算金額",
            "入账金额",
            "入賬金額",
        }
    ),
    "settled_currency": frozenset(
        {
            "settledcurrency",
            "settlementcurrency",
            "billingcurrency",
            "结算币种",
            "結算幣種",
            "入账币种",
            "入賬幣種",
        }
    ),
    "executed_fx_rate": frozenset(
        {
            "executedfxrate",
            "exchangerate",
            "fxrate",
            "conversionrate",
            "实际汇率",
            "實際匯率",
            "兑换汇率",
            "兌換匯率",
        }
    ),
    "direction": frozenset(
        {
            "direction",
            "transactiontype",
            "incomeexpense",
            "收支",
            "收支类型",
            "收支類型",
        }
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
            "卡包",
            "支付方式",
        }
    ),
    "category": frozenset(
        {
            "category",
            "categories",
            "subcategory",
            "subcategories",
            "分类",
            "分類",
            "类别",
            "類別",
            "科目",
            "一级分类",
            "一級分類",
            "二级分类",
            "二級分類",
            "主分类",
            "主分類",
            "子分类",
            "子分類",
            "父分类",
            "父分類",
            "parentcategory",
            "childcategory",
            "primarycategory",
            "secondarycategory",
        }
    ),
    "external_id": EXTERNAL_ID_HEADERS,
    "balance": frozenset(
        {"balance", "runningbalance", "availablebalance", "余额", "餘額"}
    ),
    "transaction_kind": frozenset(
        {
            "type",
            "kind",
            "transactionkind",
            "transactiontype",
            "交易类型",
            "交易類型",
            "业务类型",
            "業務類型",
        }
    ),
    "transaction_status": frozenset(
        {
            "status",
            "state",
            "transactionstatus",
            "当前状态",
            "當前狀態",
            "交易状态",
            "交易狀態",
        }
    ),
    "counterparty": frozenset(
        {"counterparty", "payee", "payer", "交易对方", "交易對方", "对方", "對方"}
    ),
    "source_label": frozenset({"source", "origin", "来源", "來源"}),
    "tags_source": frozenset({"tags", "tag", "budgettag", "标签", "標籤", "预算标签", "預算標籤", "账本标签", "帳本標籤"}),
}

_SOURCE_DIRECTION_ALIASES = {
    "expense": "expense",
    "debit": "expense",
    "withdrawal": "expense",
    "outflow": "expense",
    "支出": "expense",
    "出": "expense",
    "income": "income",
    "credit": "income",
    "deposit": "income",
    "inflow": "income",
    "收入": "income",
    "入": "income",
    "transfer": "transfer",
    "transfers": "transfer",
    "bank transfer": "transfer",
    "internal transfer": "transfer",
    "转账": "transfer",
    "轉賬": "transfer",
    "转帐": "transfer",
    "轉帳": "transfer",
    "划转": "transfer",
    "劃轉": "transfer",
    "neutral": "neutral",
    "不计收支": "neutral",
    "不計收支": "neutral",
    "/": "neutral",
    "exclude": "exclude",
    "excluded": "exclude",
    "忽略": "exclude",
}


def _normalize_header(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.casefold(), flags=re.UNICODE)


# Hierarchy markers for parent/child category column pairing. Detection is
# source-agnostic: any headers that share a category stem and differ by these
# ranks (parent/child, primary/secondary, 1/2, 一/二, 主/子) become a combine pair.
_CATEGORY_HIERARCHY_STEMS = (
    "categories",
    "category",
    "分类",
    "分類",
    "类别",
    "類別",
    "科目",
)
_CATEGORY_PARENT_MARKERS = (
    "parent",
    "primary",
    "main",
    "first",
    "level1",
    "l1",
    "1st",
    "一级",
    "一級",
    "主分类",
    "主分類",
    "父分类",
    "父分類",
)
_CATEGORY_CHILD_MARKERS = (
    "subcategories",
    "subcategory",
    "secondary",
    "child",
    "second",
    "level2",
    "l2",
    "2nd",
    "二级",
    "二級",
    "子分类",
    "子分類",
)


def _category_hierarchy_stem(normalized: str) -> str | None:
    for stem in _CATEGORY_HIERARCHY_STEMS:
        if stem in normalized:
            return stem
    return None


def _category_hierarchy_rank(normalized: str) -> str | None:
    """Return parent/child/neutral for a category-like header, else None."""

    stem = _category_hierarchy_stem(normalized)
    if stem is None:
        return None
    # Prefer longer/more specific child markers first (subcategory before sub).
    if any(marker in normalized for marker in _CATEGORY_CHILD_MARKERS):
        return "child"
    if any(marker in normalized for marker in _CATEGORY_PARENT_MARKERS):
        return "parent"
    # Compact CJK prefixes must sit immediately before the stem so headers
    # like 电子分类 are not misread as 子+分类.
    if f"子{stem}" in normalized or f"副{stem}" in normalized:
        return "child"
    if f"主{stem}" in normalized or f"父{stem}" in normalized:
        return "parent"
    # Numbered variants: Category1 / Category 2 / 分类1 / 分类2.
    if f"{stem}2" in normalized or f"2{stem}" in normalized:
        return "child"
    if f"{stem}1" in normalized or f"1{stem}" in normalized:
        return "parent"
    return "neutral"


def detect_category_hierarchy_pair(
    headers: Sequence[str],
) -> tuple[str | None, str | None]:
    """Detect a parent/child category column pair from arbitrary CSV headers.

    Returns ``(parent_header, child_header)`` when two category-like columns
    form a hierarchy (e.g. Category/Subcategory, Parent/Child Category,
    一级分类/二级分类). Otherwise ``(None, None)``.
    """

    ranked: list[tuple[str, str, str]] = []
    for header in headers:
        text = str(header or "").strip()
        if not text:
            continue
        rank = _category_hierarchy_rank(_normalize_header(text))
        if rank is None:
            continue
        ranked.append((text, _normalize_header(text), rank))

    parents = [item for item in ranked if item[2] == "parent"]
    children = [item for item in ranked if item[2] == "child"]
    neutrals = [item for item in ranked if item[2] == "neutral"]

    if parents and children:
        return parents[0][0], children[0][0]
    if neutrals and children:
        return neutrals[0][0], children[0][0]
    return None, None


def _schema_fingerprint(profile: CsvProfile) -> str:
    row_count = max(profile.row_count, 1)
    payload = {
        "delimiter": profile.delimiter,
        "header_row_index": profile.header_row_index,
        "columns": [
            {
                "header": _normalize_header(column.header),
                "kind": column.inferred_kind.value,
                "empty_bucket": round(column.empty_count / row_count, 1),
                "distinct_bucket": round(column.distinct_count / row_count, 1),
                "observed_kinds": sorted(
                    count.kind.value for count in column.kind_counts
                ),
                "domain": (
                    hashlib.sha256(
                        json.dumps(
                            sorted(
                                unicodedata.normalize("NFKC", value).strip().casefold()
                                for value in column.sample_values
                            ),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ).encode("utf-8")
                    ).hexdigest()[:12]
                    if column.distinct_count <= 20
                    else None
                ),
            }
            for column in profile.columns
        ],
    }
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _observed_direction_values(
    profile: CsvProfile,
    direction_rule: dict,
) -> set[str] | None:
    header = str(direction_rule.get("column") or "")
    if header not in profile.headers:
        return None
    column_index = profile.headers.index(header)
    return {
        unicodedata.normalize("NFKC", row.values[column_index]).strip()
        for row in profile.rows
        if column_index < len(row.values) and row.values[column_index].strip()
    }


def _infer_complete_direction_values(
    profile: CsvProfile,
    direction_rule: dict,
) -> dict[str, str] | None:
    observed = _observed_direction_values(profile, direction_rule)
    if not observed:
        return None
    values: dict[str, str] = {}
    for source_value in observed:
        normalized = source_value.casefold()
        mapped = _SOURCE_DIRECTION_ALIASES.get(normalized)
        if mapped is None:
            return None
        values[source_value] = mapped
    return values or None


def _compile_profile_mapping(profile: CsvProfile, mapping: dict) -> None:
    """Compile merged source rules into an executable normalization plan.

    Structural inference, learned mappings, session corrections, and AI suggestions
    all merge into the same mapping. Rules copied from a public column selection
    only carry source columns, while row normalization requires a closed direction
    value map. Compile that profile-dependent domain after every merge boundary so
    no mapping source can bypass the executable-plan invariant.
    """

    direction_rule = mapping.get("direction")
    if not isinstance(direction_rule, dict):
        return

    raw_configured_values = direction_rule.get("values")
    configured_values = (
        {
            str(source): str(target).strip().casefold()
            for source, target in raw_configured_values.items()
        }
        if isinstance(raw_configured_values, dict)
        else {}
    )
    configured_by_source = {
        unicodedata.normalize("NFKC", source).strip().casefold(): target
        for source, target in configured_values.items()
    }
    observed = _observed_direction_values(profile, direction_rule)
    domain_complete = bool(observed)
    domain_deterministic = bool(observed)
    valid_targets = frozenset(_SOURCE_DIRECTION_ALIASES.values())
    for source_value in observed or ():
        normalized = source_value.casefold()
        inferred_target = _SOURCE_DIRECTION_ALIASES.get(normalized)
        configured_target = configured_by_source.get(normalized)
        if configured_target is None and inferred_target is not None:
            configured_values[source_value] = inferred_target
            configured_by_source[normalized] = inferred_target
            configured_target = inferred_target
        if configured_target not in valid_targets:
            domain_complete = False
        if inferred_target != configured_target:
            domain_deterministic = False

    if configured_values:
        direction_rule["values"] = configured_values
    if domain_complete and domain_deterministic:
        direction_rule.update({"confidence": 1.0, "deterministic": True})
    elif not domain_deterministic:
        direction_rule.pop("deterministic", None)

    amount_rule = mapping.get("amount")
    if (
        domain_complete
        and isinstance(amount_rule, dict)
        and amount_rule.get("confirmed") is not True
    ):
        amount_rule["mode"] = "absolute_with_direction"


def _mapping_candidate_is_executable(
    profile: CsvProfile,
    field: str,
    column: CsvColumnProfile,
) -> bool:
    """Return whether a candidate can satisfy known field-domain constraints."""

    if field == "direction":
        return (
            _infer_complete_direction_values(profile, {"column": column.header})
            is not None
        )
    return True


def _select_mapping_candidate(
    profile: CsvProfile,
    field: str,
    candidates: Sequence[CsvColumnProfile],
) -> CsvColumnProfile | None:
    """Prefer exact headers among candidates that can execute for this profile."""

    executable = [
        column
        for column in candidates
        if _mapping_candidate_is_executable(profile, field, column)
    ]
    ranked = executable or list(candidates)
    canonical_header = _normalize_header(field)
    return next(
        (
            column
            for column in ranked
            if _normalize_header(column.header) == canonical_header
        ),
        ranked[0] if ranked else None,
    )


def _infer_account_structure(profile: CsvProfile, mapping: dict) -> None:
    rule = mapping.get("account")
    if not isinstance(rule, dict) or not rule.get("column"):
        return
    index = profile.headers.index(str(rule["column"]))
    candidates: list[str] = []
    for delimiter in ("|", "→", "->", "=>"):
        matches = 0
        for row in profile.rows:
            value = row.values[index] if index < len(row.values) else ""
            parts = [part.strip() for part in value.split(delimiter) if part.strip()]
            matches += len(parts) == 2
        if matches:
            candidates.append(delimiter)
    if len(candidates) == 1:
        rule["split_delimiter"] = candidates[0]


def _infer_currency_policy(profile: CsvProfile, mapping: dict) -> None:
    if isinstance(mapping.get("currency"), dict):
        return
    amount_rule = mapping.get("amount")
    if not isinstance(amount_rule, dict) or not amount_rule.get("column"):
        return
    index = profile.headers.index(str(amount_rule["column"]))
    observed: set[str] = set()
    bare_yen = False
    for row in profile.rows:
        value = row.values[index] if index < len(row.values) else ""
        currency = currency_from_amount_text(value)
        if currency is not None:
            observed.add(currency)
        bare_yen = bare_yen or "¥" in value
    if bare_yen and not observed:
        header_text = " ".join(profile.headers)
        has_japanese = bool(re.search(r"[\u3040-\u30ff]", header_text))
        has_simplified_chinese = bool(re.search(r"[交易账单金额时间收支]", header_text))
        if has_japanese != has_simplified_chinese:
            observed.add("JPY" if has_japanese else "CNY")
    if len(observed) == 1:
        mapping["default_currency"] = observed.pop()
        mapping["currency_inference"] = "unambiguous_amount_symbol"
    elif (
        not observed
        and isinstance(mapping.get("account"), dict)
        and mapping["account"].get("split_delimiter")
    ):
        mapping["currency_requires_confirmation"] = True


def infer_column_mapping(profile: CsvProfile) -> dict:
    """Infer safe structural fields; semantic AI may later revise this plan."""

    mapping: dict[str, dict] = {}
    unmatched = list(profile.columns)
    for field, synonyms in _HEADER_SYNONYMS.items():
        candidates = [
            column
            for column in unmatched
            if _normalize_header(column.header) in synonyms
        ]
        match = _select_mapping_candidate(profile, field, candidates)
        if match is None:
            continue
        mapping[field] = {"column": match.header, "confidence": 1.0}
        unmatched.remove(match)

    primary_category, secondary_category = detect_category_hierarchy_pair(
        [column.header for column in profile.columns]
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

    description = mapping.get("description")
    if isinstance(description, dict):
        # Actual Budget's mature importer seeds a description from the most
        # transaction-specific text column and lets the user persist mappings.
        # Vestry applies the same source-independent priority deterministically.
        fallback_columns = [str(description["column"])]
        for role in ("counterparty", "transaction_kind"):
            rule = mapping.get(role)
            if isinstance(rule, dict) and rule.get("column"):
                fallback_columns.append(str(rule["column"]))
        if secondary_category:
            fallback_columns.append(secondary_category)
        if primary_category:
            fallback_columns.append(primary_category)
        mapping["description"] = {
            **description,
            "columns": list(dict.fromkeys(fallback_columns)),
            "source_columns": list(dict.fromkeys(fallback_columns)),
            "strategy": "first_non_placeholder",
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

    _compile_profile_mapping(profile, mapping)
    direction_rule = mapping.get("direction")
    direction_values = (
        direction_rule.get("values") if isinstance(direction_rule, dict) else None
    )

    if "amount" in mapping:
        mapping["amount"]["mode"] = (
            "absolute_with_direction" if direction_values else "signed"
        )
    elif {"debit", "credit"} <= mapping.keys():
        mapping["amount"] = {
            "mode": "debit_credit",
            "debit_column": mapping.pop("debit")["column"],
            "credit_column": mapping.pop("credit")["column"],
            "confidence": 1.0,
        }

    _infer_account_structure(profile, mapping)
    _infer_currency_policy(profile, mapping)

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


def _deterministic_schema_ai_reasons(
    profile: CsvProfile,
    mapping: dict,
) -> tuple[str, ...]:
    """Explain why deterministic profiling cannot safely own the schema alone."""

    reasons: list[str] = []
    required_fields_confirmed = all(
        isinstance(mapping.get(field), dict) and mapping[field].get("confirmed") is True
        for field in ("date", "amount")
    )
    if profile.header_row_index is None and not required_fields_confirmed:
        reasons.append("header_boundary_unresolved")

    for field in ("date", "amount"):
        rule = mapping.get(field)
        if not isinstance(rule, dict):
            reasons.append(f"{field}_mapping_missing")
            continue
        if rule.get("confirmed") is True:
            continue
        if float(rule.get("confidence") or 0.0) < 0.8:
            reasons.append(f"{field}_mapping_low_confidence")

    amount_rule = mapping.get("amount")
    if (
        isinstance(amount_rule, dict)
        and amount_rule.get("mode") == "signed"
        and amount_rule.get("confirmed") is not True
    ):
        header = str(amount_rule.get("column") or "")
        if header in profile.headers:
            column_index = profile.headers.index(header)
            values = (
                row.values[column_index].strip()
                for row in profile.rows
                if column_index < len(row.values)
            )
            if not any(
                value.startswith(("-", "\N{MINUS SIGN}", "(")) for value in values
            ):
                reasons.append("unsigned_amount_direction_unresolved")

    return tuple(dict.fromkeys(reasons))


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
        initialization_extractor: Callable[..., Awaitable[OnboardingEntities]] = (
            extract_onboarding_entities
        ),
        historical_fx_rate_provider: HistoricalFxRateProvider = (
            empty_historical_fx_rates
        ),
    ) -> None:
        self._store = store
        self._context_provider = context_provider
        self._ai_mapping_analyzer = ai_mapping_analyzer
        self._semantic_analyzer = semantic_analyzer
        self._initialization_extractor = initialization_extractor
        self._historical_fx_rate_provider = historical_fx_rate_provider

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
            _compile_profile_mapping(profile, mapping)
            mapping["questions"] = []
            return schema_fingerprint, mapping

        profile = parse_csv(raw_bytes, filename=session.filename)
        if session.mapping.get("initialization_only") is True:
            context = await self._context_provider(owner_user_id, session.ledger_id)
            entities = await self._initialization_extractor(
                raw_bytes=raw_bytes,
                filename=session.filename,
                owner_user_id=owner_user_id,
                session_id=session_id,
                existing_categories=context.categories,
            )
            mapping = {
                "initialization_only": True,
                "ai_enabled": True,
                "questions": [],
                "analysis_strategy": {
                    "schema": "coding_agent",
                    "model": "deepseek-flash",
                    "thinking": False,
                },
            }
            accounts: dict[str, dict] = {}
            identified_accounts = list(context.accounts)
            for candidate in entities.accounts:
                candidate_mapping = {
                    "ai_account_candidates": [
                        {
                            "source_name": candidate.source_name,
                            "suggested_name": candidate.name,
                            "account_type": candidate.account_type,
                            "last4": candidate.last4,
                        }
                    ]
                }
                proposal = _account_proposal(
                    source_value=candidate.source_name,
                    currency=candidate.currency or "",
                    context=context,
                    mapping=candidate_mapping,
                )
                proposal["currency"] = candidate.currency
                resolution = resolve_account(
                    AccountCandidate(
                        name=candidate.name,
                        currency=candidate.currency,
                        account_type=candidate.account_type,
                        card_last4=candidate.last4,
                    ),
                    identified_accounts,
                )
                if resolution.account_id in accounts:
                    continue
                if resolution.account_id is not None:
                    account = next(
                        item
                        for item in context.accounts
                        if item.account_id == resolution.account_id
                    )
                    proposal.update(
                        entity_id=account.account_id,
                        entity_name=account.name,
                        resolution="reuse",
                        currency=account.currency,
                        confidence=resolution.confidence,
                    )
                identity = str(proposal.get("entity_id") or proposal["proposal_key"])
                accounts[identity] = proposal
                if proposal["resolution"] == "create":
                    identified_accounts.append(
                        ExistingAccount(
                            account_id=identity,
                            name=candidate.name,
                            currency=candidate.currency or "",
                            account_type=candidate.account_type,
                            card_last4=candidate.last4,
                        )
                    )
            categories: dict[str, dict] = {}
            for candidate in entities.categories:
                path = tuple(part for part in candidate.path if part)
                if not path:
                    raise ValueError("CSV category path is empty")
                proposal = _category_proposal(
                    source_value=" / ".join(path),
                    source_path=path,
                    category_type=candidate.category_type,
                    mapping={},
                )
                proposal = (
                    _reuse_ai_suggested_category(
                        proposal=proposal,
                        context=context,
                    )
                    or proposal
                )
                categories[
                    str(proposal.get("entity_id") or proposal["proposal_key"])
                ] = proposal
            return await self._store.complete_analysis(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
                profile=profile,
                schema_fingerprint=_schema_fingerprint(profile),
                mapping=mapping,
                status=CsvImportStatus.READY,
                rows=(),
                account_matches=tuple(accounts.values()),
                category_matches=tuple(categories.values()),
            )
        schema_fingerprint, mapping = await initialize_mapping(profile)
        ai_enabled = session.mapping.get("ai_enabled") is True
        mapping["ai_enabled"] = ai_enabled
        deterministic_schema_ai_reasons = list(
            _deterministic_schema_ai_reasons(profile, mapping)
        )
        schema_ai_reasons = list(deterministic_schema_ai_reasons)
        if ai_enabled and session.mapping.get("ai_enrichment_requested") is True:
            schema_ai_reasons.append("explicit_ai_enrichment_requested")
        mapping["analysis_strategy"] = {
            "schema": "ai_fallback" if schema_ai_reasons else "deterministic",
            "ai_enabled": ai_enabled,
            "ai_attempted": False,
            "ai_used": False,
            "reasons": schema_ai_reasons,
        }
        if deterministic_schema_ai_reasons and not ai_enabled:
            _block_schema_execution(
                mapping,
                "AI is disabled for this import; review the unresolved schema mapping.",
            )
        if ai_enabled and self._ai_mapping_analyzer is not None and schema_ai_reasons:
            mapping["analysis_strategy"]["ai_attempted"] = True
            try:
                ai_result = await self._ai_mapping_analyzer(profile, mapping)
            except Exception:
                mapping["ai_warnings"] = ["AI file-schema analysis was unavailable."]
                _block_schema_execution(
                    mapping,
                    "AI file-schema analysis failed; review the mapping before import.",
                )
            else:
                if ai_result is not None:
                    mapping["analysis_strategy"]["ai_used"] = True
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
                        analysis_strategy = mapping["analysis_strategy"]
                        profile = parse_csv(
                            raw_bytes,
                            filename=session.filename,
                            header_row_index=header_selection.header_row_index,
                        )
                        schema_fingerprint, mapping = await initialize_mapping(profile)
                        mapping["ai_enabled"] = ai_enabled
                        mapping["analysis_strategy"] = analysis_strategy
                    _merge_ai_mapping(mapping, ai_result, profile)
                    _validate_schema_plan(
                        mapping=mapping,
                        result=ai_result,
                        profile=profile,
                    )
                elif deterministic_schema_ai_reasons:
                    _block_schema_execution(
                        mapping,
                        (
                            "AI fallback is unavailable; review the unresolved "
                            "schema mapping."
                        ),
                    )
        _compile_profile_mapping(profile, mapping)
        missing = [field for field in ("date", "amount") if field not in mapping]
        mapping["questions"] = [
            {
                "field": field,
                "question": f"Which CSV column contains the transaction {field}?",
            }
            for field in missing
        ] + list(mapping.get("questions", []))
        context = await self._context_provider(owner_user_id, session.ledger_id)
        if not is_supported_currency(str(mapping.get("default_currency") or "")):
            mapping["default_currency"] = context.default_currency.upper()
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
        staged_rows = _apply_deterministic_source_rules(
            staged_rows,
            mapping=mapping,
        )
        staged_rows = _apply_deterministic_metadata_relationships(staged_rows)
        semantic_rows = select_semantic_review_rows(staged_rows, mapping=mapping)
        if ai_enabled and semantic_rows and self._semantic_analyzer is not None:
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
                if row.relationship is not None
                and row.relationship.get("status") == "needs_confirmation"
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
                "ai_used": semantic_result is not None,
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
                    row.relationship is not None
                    and row.relationship.get("status") == "needs_confirmation"
                    for row in staged_rows
                ),
            }
        staged_rows, category_matches = _resolve_final_row_categories(
            staged_rows,
            mapping=mapping,
            context=context,
            category_matches=category_matches,
        )
        staged_rows = _recompute_duplicate_detection(
            staged_rows,
            existing_transactions=context.transactions,
        )
        staged_rows = await apply_historical_fx_preflight(
            staged_rows,
            owner_user_id=owner_user_id,
            ledger_id=session.ledger_id,
            accounts=context.accounts,
            account_matches=account_matches,
            mapping=mapping,
            rate_provider=self._historical_fx_rate_provider,
        )
        precheck_rows, precheck_blocked = apply_ledger_precheck(staged_rows)
        staged_rows = tuple(precheck_rows)
        mapping["ledger_precheck"] = {"blocked_rows": precheck_blocked}
        account_matches = _matches_used_by_included_rows(
            staged_rows,
            matches=account_matches,
            entity_fields=("account", "counter_account"),
        )
        category_matches = _matches_used_by_included_rows(
            staged_rows,
            matches=category_matches,
            entity_fields=("category",),
        )
        staged_rows, commit_readiness = _enforce_commit_readiness(
            staged_rows,
            account_matches=account_matches,
        )
        # Persist derivable issues (e.g. missing_category) so Review text and
        # Status share one issue stream — not a frontend checklist fallback.
        staged_rows = tuple(
            reconcile_rows(
                staged_rows,
                account_matches=account_matches,
                accounts=context.accounts,
            )
        )
        mapping["commit_readiness"] = commit_readiness
        deterministic_subscriptions = detect_deterministic_subscription_candidates(
            staged_rows,
            historical_transactions=context.transactions,
        )
        _merge_deterministic_subscription_candidates(
            mapping,
            deterministic_subscriptions,
        )
        mapping["metadata_completeness"] = _metadata_completeness(
            staged_rows,
            mapping=mapping,
        )
        normalized_dates = [
            str(row.normalized_data["date"])
            for row in staged_rows
            if row.decision != "exclude"
            if row.normalized_data.get("date")
        ]
        if normalized_dates:
            mapping["date_range"] = {
                "start": min(normalized_dates),
                "end": max(normalized_dates),
            }
        mapping["currencies"] = sorted(
            {
                str(currency).upper()
                for row in staged_rows
                if row.decision != "exclude"
                for currency in (
                    row.normalized_data.get("currency"),
                    row.normalized_data.get("settled_currency"),
                )
                if currency
            }
        )
        mapping["cash_flow_summary"] = (
            await summarize_csv_cash_flow(
                staged_rows,
                owner_user_id=owner_user_id,
                ledger_id=session.ledger_id,
                reporting_currency=str(mapping["default_currency"]),
                rate_provider=self._historical_fx_rate_provider,
            )
        ).to_mapping()
        if count_rows_to_review(staged_rows, account_matches=account_matches) > 0:
            mapping["questions"].append(
                {
                    "field": "rows",
                    "question": (
                        "Resolve the issues on rows that need review before import."
                    ),
                }
            )
        status = (
            CsvImportStatus.NEEDS_INPUT
            if mapping["questions"] or pending_recurring_review_count(mapping) > 0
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


def _merge_deterministic_subscription_candidates(
    mapping: dict,
    candidates: tuple[dict, ...],
) -> None:
    current = mapping.get("candidate_proposals")
    proposals = dict(current) if isinstance(current, dict) else {}
    subscriptions = [
        dict(candidate)
        for candidate in proposals.get("subscriptions", [])
        if isinstance(candidate, dict)
    ]

    def identity(candidate: dict) -> tuple[str, str, str]:
        merchant = unicodedata.normalize("NFKC", str(candidate.get("merchant") or ""))
        return (
            " ".join(merchant.casefold().split()),
            str(candidate.get("cadence") or "").strip().casefold(),
            str(candidate.get("currency") or "").strip().upper(),
        )

    by_identity = {identity(candidate): candidate for candidate in subscriptions}
    for candidate in candidates:
        # Deterministic evidence replaces an equivalent model suggestion; the
        # proposal remains reviewable and carries the auditable rule evidence.
        by_identity[identity(candidate)] = dict(candidate)
    proposals["subscriptions"] = list(by_identity.values())
    proposals.setdefault("installments", [])
    mapping["candidate_proposals"] = proposals


def _entity_identity(value: dict) -> tuple[str, str] | None:
    if value.get("id") or value.get("entity_id"):
        return ("id", str(value.get("id") or value.get("entity_id")))
    if value.get("proposal_key"):
        return ("proposal", str(value["proposal_key"]))
    return None


def _matches_used_by_included_rows(
    rows: tuple[CsvImportRow, ...],
    *,
    matches: tuple[dict, ...],
    entity_fields: tuple[str, ...],
) -> tuple[dict, ...]:
    matches_by_identity = {
        identity: dict(match)
        for match in matches
        if (identity := _entity_identity(match)) is not None
    }
    used: dict[tuple[str, str], dict] = {}
    usage_counts: dict[tuple[str, str], int] = {}
    for row in rows:
        if row.decision == "exclude":
            continue
        for field in entity_fields:
            shape = row.normalized_data.get(field)
            if not isinstance(shape, dict):
                continue
            identity = _entity_identity(shape)
            if identity is None:
                continue
            match = matches_by_identity.get(identity)
            if match is None:
                if shape.get("proposal_key"):
                    continue
                name = str(shape.get("name") or identity[1])
                match = {
                    "source_value": str(shape.get("source_value") or name),
                    "entity_id": shape.get("id"),
                    "entity_name": name,
                    "path": list(shape.get("path") or []),
                    "resolution": "create" if shape.get("proposal_key") else "reuse",
                    "confidence": row.confidence,
                }
                if shape.get("currency"):
                    match["currency"] = str(shape["currency"]).upper()
                if shape.get("proposal_key"):
                    match["proposal_key"] = shape["proposal_key"]
            used[identity] = match
            usage_counts[identity] = usage_counts.get(identity, 0) + 1
    return tuple(
        {
            **used[identity],
            "transaction_count": usage_counts.get(identity, 0),
        }
        for identity in sorted(
            used,
            key=lambda value: (
                str(used[value].get("entity_name") or "").casefold(),
                value,
            ),
        )
    )


def _enforce_commit_readiness(
    rows: tuple[CsvImportRow, ...],
    *,
    account_matches: tuple[dict, ...],
) -> tuple[tuple[CsvImportRow, ...], dict[str, int]]:
    """Account-gate issues are owned by ``reconcile_row_issues``.

    This stage only strips the legacy overlapping codes so the following
    reconcile pass can emit exactly one account issue per field.
    """

    from vestry.imports.reconcile import reconcile_row_issues

    legacy_account_gate_codes = {
        "unapproved_account",
        "unapproved_counter_account",
        "same_transfer_account",
        "unresolved_account",
    }
    output: list[CsvImportRow] = []
    blocked_rows = 0
    for row in rows:
        if row.decision != "include":
            output.append(row)
            continue
        # Drop prior account-gate noise; reconcile rebuilds the ladder.
        stripped = replace(
            row,
            issues=tuple(
                issue
                for issue in row.issues
                if not isinstance(issue, dict)
                or issue.get("code") not in legacy_account_gate_codes
            ),
        )
        reconciled = reconcile_row_issues(stripped, account_matches=account_matches)
        if reconciled.issues:
            blocked_rows += 1
        output.append(reconciled)
    return tuple(output), {
        "blocked_rows": blocked_rows,
        "ready_rows": sum(
            row.decision == "include" and not row.issues for row in output
        ),
    }


def _metadata_completeness(rows: tuple[CsvImportRow, ...], *, mapping: dict) -> dict:
    active = [row for row in rows if row.decision != "exclude"]
    total = len(active)

    def coverage(predicate) -> dict:
        count = sum(bool(predicate(row)) for row in active)
        return {
            "count": count,
            "total": total,
            "ratio": round(count / total, 4) if total else 1.0,
        }

    directional = [
        row
        for row in active
        if row.normalized_data.get("transaction_type") in {"expense", "income"}
    ]
    transfers = [
        row
        for row in active
        if row.normalized_data.get("transaction_type") == "transfer"
    ]
    category_source_present = isinstance(mapping.get("category"), dict)
    return {
        "active_rows": total,
        "date": coverage(lambda row: row.normalized_data.get("date")),
        "amount": coverage(lambda row: row.normalized_data.get("amount") is not None),
        "currency": coverage(lambda row: row.normalized_data.get("currency")),
        "currency_confirmed": coverage(
            lambda row: not any(
                isinstance(issue, dict)
                and issue.get("code") == "currency_confirmation_required"
                for issue in row.issues
            )
        ),
        "account": coverage(
            lambda row: _account_shape_key(row.normalized_data.get("account"))
        ),
        "description": coverage(lambda row: row.normalized_data.get("description")),
        "source_external_id": coverage(
            lambda row: row.normalized_data.get("external_id")
        ),
        "category": {
            "applicable_rows": len(directional),
            "source_column_present": category_source_present,
            "resolved_or_proposed": sum(
                isinstance(row.normalized_data.get("category"), dict)
                and bool(
                    row.normalized_data["category"].get("id")
                    or row.normalized_data["category"].get("proposal_key")
                )
                for row in directional
            ),
        },
        "transfer_counter_account": {
            "applicable_rows": len(transfers),
            "resolved_or_proposed": sum(
                _account_shape_key(row.normalized_data.get("counter_account"))
                is not None
                for row in transfers
            ),
        },
    }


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

        transfer_is_complete = not is_transfer or (
            source_account is not None
            and destination_account is not None
            and (source_account.get("id") or source_account.get("proposal_key"))
            != (
                destination_account.get("id") or destination_account.get("proposal_key")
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
            next_decision = "include"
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


def _mapped_raw_value(row: CsvImportRow, mapping: dict, field: str) -> str:
    """Return the mapped source text for a field.

    Multi-column ``combine`` mappings (parent/child category columns) must join
    both columns here; reading only ``column`` would drop the child level and
    later filter those matches out of the category-confirm tree.
    """

    rule = mapping.get(field)
    if not isinstance(rule, dict):
        return ""
    strategy = str(rule.get("strategy") or "")
    if strategy == "combine":
        columns = [
            str(value)
            for value in (rule.get("columns") or rule.get("source_columns") or ())
            if str(value).strip()
        ]
        placeholders = {
            unicodedata.normalize("NFKC", str(value)).strip().casefold()
            for value in rule.get("placeholders") or ()
        }
        if field in {
            "account",
            "category",
            "counterparty",
            "external_id",
            "description",
        }:
            placeholders.update({"/", "-", "--", "n/a", "null", ""})
        parts: list[str] = []
        for column in columns:
            raw = row.raw_data.get(column)
            if raw is None:
                continue
            normalized = unicodedata.normalize("NFKC", str(raw)).strip()
            if normalized and normalized.casefold() not in placeholders:
                parts.append(normalized)
        return " / ".join(parts)
    if not rule.get("column"):
        return ""
    return str(row.raw_data.get(str(rule["column"])) or "").strip()


def _without_issue_codes(issues: tuple[dict, ...], codes: set[str]) -> tuple[dict, ...]:
    return tuple(
        issue
        for issue in issues
        if not isinstance(issue, dict) or issue.get("code") not in codes
    )


def _apply_deterministic_source_rules(
    rows: tuple[CsvImportRow, ...],
    *,
    mapping: dict,
) -> tuple[CsvImportRow, ...]:
    """Apply field-role rules without recognizing any provider or file brand."""

    account_shapes: dict[str, dict] = {}
    for row in rows:
        shape = row.normalized_data.get("account")
        if not isinstance(shape, dict):
            continue
        for label in (shape.get("source_value"), shape.get("name")):
            normalized = (
                unicodedata.normalize("NFKC", str(label or "")).strip().casefold()
            )
            if normalized:
                account_shapes.setdefault(normalized, dict(shape))

    invalid_status_tokens = (
        "交易关闭",
        "支付失败",
        "已取消",
        "已撤销",
        "closed",
        "failed",
        "cancelled",
        "canceled",
        "revoked",
        "voided",
    )
    refund_tokens = ("退款", "退还", "返金", "refund", "reversal")
    withdrawal_tokens = ("提现", "withdrawal", "withdraw", "cash out", "cashout")
    peer_payment_tokens = ("转账", "轉賬", "收款", "transfer", "collection")
    account_rule = mapping.get("account")
    split_delimiter = (
        str(account_rule.get("split_delimiter"))
        if isinstance(account_rule, dict) and account_rule.get("split_delimiter")
        else None
    )

    output: list[CsvImportRow] = []
    for original_row in rows:
        row = original_row
        kind = _mapped_raw_value(row, mapping, "transaction_kind")
        status = _mapped_raw_value(row, mapping, "transaction_status")
        signal = unicodedata.normalize(
            "NFKC",
            " ".join(
                (
                    kind,
                    status,
                    _mapped_raw_value(row, mapping, "category"),
                    _mapped_raw_value(row, mapping, "description"),
                    _mapped_raw_value(row, mapping, "counterparty"),
                )
            ),
        ).casefold()
        normalized_data = dict(row.normalized_data)
        normalized_status = unicodedata.normalize("NFKC", status).casefold()
        if any(token in normalized_status for token in invalid_status_tokens):
            output.append(
                replace(
                    row,
                    decision="exclude",
                    issues=(),
                    relationship={
                        "layer": 1,
                        "status": "source_status_excluded",
                        "classification": "exclude",
                        "confidence": 1.0,
                        "reason": f"The source status is not effective: {status}.",
                        "related_row_numbers": [],
                        "source_account": None,
                        "destination_account": None,
                    },
                )
            )
            continue

        raw_account = _mapped_raw_value(row, mapping, "account")
        if split_delimiter and split_delimiter in raw_account:
            parts = [
                part.strip()
                for part in raw_account.split(split_delimiter)
                if part.strip()
            ]
            if len(parts) == 2:
                left = account_shapes.get(parts[0].casefold())
                right = account_shapes.get(parts[1].casefold())
                if left is not None:
                    normalized_data["account"] = dict(left)
                if (
                    left is not None
                    and right is not None
                    and _account_shape_key(left) != _account_shape_key(right)
                    and normalized_data.get("transaction_type")
                    not in {"expense", "income"}
                ):
                    normalized_data.update(
                        {
                            "transaction_type": "transfer",
                            "account": dict(left),
                            "counter_account": dict(right),
                        }
                    )
                    normalized_data.pop("category", None)
                    issues = _without_issue_codes(row.issues, _DIRECTION_ISSUE_CODES)
                    output.append(
                        replace(
                            row,
                            normalized_data=normalized_data,
                            decision="include",
                            issues=issues,
                            relationship={
                                "layer": 1,
                                "status": "auto_resolved",
                                "classification": "transfer",
                                "confidence": 1.0,
                                "reason": (
                                    "The account field explicitly names two "
                                    "distinct ledger accounts."
                                ),
                                "related_row_numbers": [],
                                "source_account": left.get("name"),
                                "destination_account": right.get("name"),
                            },
                        )
                    )
                    continue

        current_account = normalized_data.get("account")
        current_key = _account_shape_key(current_account)
        signal_shapes = {
            str(_account_shape_key(shape)): shape
            for label, shape in account_shapes.items()
            if len(label) >= 2
            and label in signal
            and _account_shape_key(shape) != current_key
            and _account_shape_key(shape)
        }
        if not isinstance(current_account, dict) and len(signal_shapes) == 1:
            resolved_account = dict(next(iter(signal_shapes.values())))
            normalized_data["account"] = resolved_account
            remaining_issues = _without_issue_codes(row.issues, {"unresolved_account"})
            row = replace(
                row,
                normalized_data=normalized_data,
                issues=remaining_issues,
                decision="include",
            )
            current_account = resolved_account
            current_key = _account_shape_key(current_account)

        if any(token in signal for token in withdrawal_tokens):
            transfer_sources = {
                key: shape for key, shape in signal_shapes.items() if key != current_key
            }
            if len(transfer_sources) != 1 or not isinstance(current_account, dict):
                output.append(
                    _append_relationship_issue(
                        row,
                        code="withdrawal_account_unresolved",
                        message=(
                            "Withdrawal needs distinct source and destination accounts."
                        ),
                        related_row_number=row.row_number,
                    )
                )
                continue
            source_account = dict(next(iter(transfer_sources.values())))
            normalized_data.update(
                {
                    "transaction_type": "transfer",
                    "account": source_account,
                    "counter_account": dict(current_account),
                }
            )
            normalized_data.pop("category", None)
            issues = _without_issue_codes(
                row.issues, {*_DIRECTION_ISSUE_CODES, "unresolved_account"}
            )
            output.append(
                replace(
                    row,
                    normalized_data=normalized_data,
                    decision="include",
                    issues=issues,
                    relationship={
                        "layer": 1,
                        "status": "auto_resolved",
                        "classification": "transfer",
                        "confidence": 1.0,
                        "reason": (
                            "The withdrawal metadata names the other ledger account."
                        ),
                        "related_row_numbers": [],
                        "source_account": source_account.get("name"),
                        "destination_account": current_account.get("name"),
                    },
                )
            )
            continue

        transaction_type = normalized_data.get("transaction_type")
        if any(token in signal for token in refund_tokens):
            normalized_data["transaction_type"] = "income"
            issues = _without_issue_codes(row.issues, _DIRECTION_ISSUE_CODES)
            output.append(
                replace(
                    row,
                    normalized_data=normalized_data,
                    decision="include",
                    issues=issues,
                    relationship={
                        "layer": 1,
                        "status": "auto_resolved",
                        "classification": "refund",
                        "confidence": 1.0,
                        "reason": (
                            "The source metadata classifies this transaction as "
                            "a refund or reversal."
                        ),
                        "related_row_numbers": [],
                        "source_account": None,
                        "destination_account": None,
                    },
                )
            )
            continue

        normalized_kind = unicodedata.normalize("NFKC", kind).casefold()
        if transaction_type in {"expense", "income"} and any(
            token in normalized_kind for token in peer_payment_tokens
        ):
            output.append(
                replace(
                    row,
                    relationship={
                        "layer": 1,
                        "status": "auto_resolved",
                        "classification": transaction_type,
                        "confidence": 1.0,
                        "reason": (
                            "The explicit source direction classifies this peer "
                            f"payment as {transaction_type}."
                        ),
                        "related_row_numbers": [],
                        "source_account": None,
                        "destination_account": None,
                    },
                )
            )
            continue
        output.append(row)
    return tuple(output)


def _account_shape_key(shape: object) -> str | None:
    if not isinstance(shape, dict):
        return None
    value = shape.get("id") or shape.get("proposal_key") or shape.get("name")
    normalized = str(value or "").strip().casefold()
    return normalized or None


def _resolve_final_row_categories(
    rows: tuple[CsvImportRow, ...],
    *,
    mapping: dict,
    context: CsvImportAnalysisContext,
    category_matches: tuple[dict, ...],
) -> tuple[tuple[CsvImportRow, ...], tuple[dict, ...]]:
    """Resolve categories after relationship rules have finalized row types."""

    matches: dict[tuple[str, str], dict] = {}
    for raw_match in category_matches:
        match = dict(raw_match)
        source_value = str(match.get("source_value") or "")
        if not source_value:
            continue
        category_type = str(match.get("category_type") or "")
        if not category_type and match.get("entity_id"):
            category = next(
                (
                    item
                    for item in context.categories
                    if item.category_id == str(match["entity_id"])
                ),
                None,
            )
            category_type = category.category_type if category else ""
        matches[(source_value, category_type)] = match
    output: list[CsvImportRow] = []
    for row in rows:
        normalized_data = dict(row.normalized_data)
        transaction_type = normalized_data.get("transaction_type")
        if transaction_type == "transfer":
            normalized_data.pop("category", None)
            output.append(replace(row, normalized_data=normalized_data))
            continue
        source_value = _mapped_raw_value(row, mapping, "category")
        if (
            transaction_type not in {"expense", "income"}
            or not source_value
            or isinstance(normalized_data.get("category"), dict)
        ):
            output.append(row)
            continue
        source_path = tuple(
            part.strip()
            for part in re.split(r"\s*(?:/|>)\s*", source_value)
            if part.strip()
        )
        resolution = resolve_category(
            SourceCategoryPath(path=source_path, category_type=transaction_type),
            context.categories,
        )
        if resolution.category_id:
            category = next(
                item
                for item in context.categories
                if item.category_id == resolution.category_id
            )
            match = {
                "source_value": source_value,
                "entity_id": resolution.category_id,
                "entity_name": category.name,
                "path": list(source_path),
                "resolution": "reuse",
                "confidence": resolution.confidence,
                "category_type": transaction_type,
            }
            normalized_data["category"] = {
                "id": resolution.category_id,
                "name": category.name,
                "path": list(source_path),
                "type": category.category_type,
            }
        else:
            match = _category_proposal(
                source_value=source_value,
                source_path=source_path,
                category_type=transaction_type,
                mapping=mapping,
            )
            reuse = _reuse_ai_suggested_category(proposal=match, context=context)
            if reuse is not None:
                match = reuse
                normalized_data["category"] = {
                    "id": reuse["entity_id"],
                    "name": reuse["entity_name"],
                    "path": list(reuse.get("path") or []),
                    "type": reuse["category_type"],
                }
            else:
                normalized_data["category"] = {
                    "id": None,
                    "name": match["entity_name"],
                    "path": list(match["path"]),
                    "source_value": source_value,
                    "proposal_key": match["proposal_key"],
                    "type": match["category_type"],
                }
        matches[(source_value, str(transaction_type))] = match
        output.append(replace(row, normalized_data=normalized_data))
    used_source_values = {
        (
            _mapped_raw_value(row, mapping, "category"),
            str(row.normalized_data.get("transaction_type") or ""),
        )
        for row in output
        if row.decision != "exclude"
        and row.normalized_data.get("transaction_type") in {"expense", "income"}
    }
    return tuple(output), tuple(
        matches[key] for key in sorted(matches) if key in used_source_values
    )


def _category_path_key(
    path: Sequence[object],
    category_type: object,
) -> tuple[str, tuple[str, ...]] | None:
    normalized_path = tuple(
        unicodedata.normalize("NFKC", str(part)).strip().casefold()
        for part in path
        if str(part).strip()
    )
    normalized_type = str(category_type or "").strip().casefold()
    if not normalized_path or normalized_type not in {"expense", "income"}:
        return None
    return normalized_type, normalized_path


def _duplicate_match_payloads(
    matches: Sequence[DuplicateMatch],
    scope: Sequence[ExistingTransaction],
) -> list[dict]:
    """Build persisted duplicate-match entries enriched with match identity.

    The review UI needs to show *which* transaction matched, so each entry
    carries the matched transaction's description, date, amount, and currency
    when the transaction is still in scope.
    """

    by_id = {transaction.transaction_id: transaction for transaction in scope}
    payloads: list[dict] = []
    for match in matches:
        payload: dict = {
            "transaction_id": match.transaction_id,
            "kind": match.match_kind,
            "confidence": match.confidence,
        }
        existing = by_id.get(match.transaction_id)
        if existing is not None:
            payload["description"] = existing.description
            payload["date"] = existing.booked_on.isoformat()
            payload["amount"] = float(existing.amount)
            payload["currency"] = existing.currency
        payloads.append(payload)
    return payloads


def _recompute_duplicate_detection(
    rows: tuple[CsvImportRow, ...],
    *,
    existing_transactions: tuple[ExistingTransaction, ...],
) -> tuple[CsvImportRow, ...]:
    """Run duplicate detection only after account and relationship resolution.

    Like Beangulp and Actual, fingerprint similarity is reviewable. Only an
    explicit source transaction ID match is safe enough for auto-exclusion.
    """

    candidates = list(existing_transactions)
    output: list[CsvImportRow] = []
    for row in rows:
        issues = list(_without_issue_codes(row.issues, {"possible_duplicate"}))
        relationship = row.relationship if isinstance(row.relationship, dict) else {}
        excluded_for_source_reason = row.decision == "exclude" and (
            row.duplicate is None or relationship.get("classification") == "exclude"
        )
        if excluded_for_source_reason:
            output.append(
                replace(
                    row,
                    issues=tuple(issues),
                    duplicate=None,
                )
            )
            continue
        data = row.normalized_data
        account = data.get("account")
        account_id = _account_shape_key(account)
        try:
            booked_on = date.fromisoformat(str(data.get("date") or ""))
            amount = Decimal(str(data.get("amount") or ""))
        except (ValueError, InvalidOperation):
            output.append(replace(row, duplicate=None, fingerprint=None))
            continue
        if not account_id or not data.get("currency"):
            output.append(replace(row, duplicate=None, fingerprint=None))
            continue
        candidate = TransactionCandidate(
            account_id=account_id,
            booked_on=booked_on,
            amount=amount,
            currency=str(data["currency"]),
            description=str(data.get("description") or ""),
            external_id=str(data.get("external_id") or "").strip() or None,
        )
        fingerprint = transaction_fingerprint(candidate)
        candidate = replace(candidate, fingerprint=fingerprint)
        scope = [
            transaction
            for transaction in candidates
            if not (
                transaction.transaction_id.startswith("csv-row:")
                and candidate.external_id
                and transaction.external_id
                and candidate.external_id != transaction.external_id
            )
        ]
        detection = detect_transaction_duplicates(candidate, scope)
        matches = (*detection.exact_matches, *detection.fuzzy_matches)
        external_matches = tuple(
            match for match in matches if match.match_kind == "exact_external_id"
        )
        duplicate: dict | None = None
        # Preserve non-duplicate review/exclusion decisions made by earlier
        # relationship and validation stages.  Initial duplicate detection
        # already keeps fingerprint similarity reviewable; only a stable
        # external transaction id reaches this branch as an auto-exclusion.
        decision = row.decision
        if external_matches:
            duplicate = {
                "status": "exact",
                "matches": _duplicate_match_payloads(external_matches, scope),
            }
            decision = "exclude"
        elif matches:
            duplicate = {
                "status": "possible",
                "matches": _duplicate_match_payloads(matches, scope),
            }
            issues.append(
                {
                    "code": "possible_duplicate",
                    "message": "A similar transaction already exists.",
                    "field": "duplicate",
                }
            )
        elif row.duplicate is not None and row.decision == "exclude":
            decision = "include"
        candidates.append(
            ExistingTransaction(
                transaction_id=f"csv-row:{row.row_number}",
                account_id=candidate.account_id,
                booked_on=candidate.booked_on,
                amount=candidate.amount,
                currency=candidate.currency,
                description=candidate.description,
                external_id=candidate.external_id,
                fingerprint=fingerprint,
            )
        )
        output.append(
            replace(
                row,
                issues=tuple(issues),
                decision=decision,
                duplicate=duplicate,
                fingerprint=fingerprint,
            )
        )
    return tuple(output)


def _append_relationship_issue(
    row: CsvImportRow,
    *,
    code: str,
    message: str,
    related_row_number: int,
) -> CsvImportRow:
    issues = (
        *(
            issue
            for issue in row.issues
            if not isinstance(issue, dict) or issue.get("code") != code
        ),
        {"code": code, "message": message, "field": "relationship"},
    )
    return replace(
        row,
        issues=issues,
        relationship={
            "layer": 1,
            "status": "needs_confirmation",
            "classification": "transfer",
            "confidence": 1.0,
            "reason": message,
            "related_row_numbers": [related_row_number],
            "source_account": None,
            "destination_account": None,
        },
    )


def _apply_deterministic_metadata_relationships(
    rows: tuple[CsvImportRow, ...],
) -> tuple[CsvImportRow, ...]:
    """Resolve mutually linked transfer rows without semantic AI."""

    output = {row.row_number: row for row in rows}
    by_external_id = {
        str(row.normalized_data.get("external_id")): row
        for row in rows
        if row.normalized_data.get("external_id")
    }
    handled: set[int] = set()
    for row in rows:
        if row.row_number in handled:
            continue
        for linked_id in _source_transfer_ids(row):
            related = by_external_id.get(linked_id)
            if related is None or related.row_number == row.row_number:
                continue
            row_external_id = str(row.normalized_data.get("external_id") or "")
            if row_external_id not in _source_transfer_ids(related):
                continue
            directions = {
                str(row.normalized_data.get("transaction_type") or ""),
                str(related.normalized_data.get("transaction_type") or ""),
            }
            row_account = row.normalized_data.get("account")
            related_account = related.normalized_data.get("account")
            if (
                directions != {"expense", "income"}
                or _account_shape_key(row_account) is None
                or _account_shape_key(related_account) is None
                or _account_shape_key(row_account)
                == _account_shape_key(related_account)
            ):
                continue
            source, destination = (
                (row, related)
                if row.normalized_data.get("transaction_type") == "expense"
                else (related, row)
            )
            same_currency = source.normalized_data.get(
                "currency"
            ) == destination.normalized_data.get("currency")
            same_amount = source.normalized_data.get(
                "amount"
            ) == destination.normalized_data.get("amount")
            if same_currency and not same_amount:
                message = (
                    "Linked transfer rows use different amounts in the same "
                    "currency; confirm whether a fee was recorded separately."
                )
                output[source.row_number] = _append_relationship_issue(
                    source,
                    code="same_currency_transfer_amount_mismatch",
                    message=message,
                    related_row_number=destination.row_number,
                )
                output[destination.row_number] = _append_relationship_issue(
                    destination,
                    code="same_currency_transfer_amount_mismatch",
                    message=message,
                    related_row_number=source.row_number,
                )
                handled.update({source.row_number, destination.row_number})
                break

            source_data = dict(source.normalized_data)
            source_data["transaction_type"] = "transfer"
            source_data["counter_account"] = dict(
                destination.normalized_data["account"]
            )
            if not same_currency:
                source_data.update(
                    {
                        "original_amount": source.normalized_data.get("amount"),
                        "original_currency": source.normalized_data.get("currency"),
                        "settled_amount": destination.normalized_data.get("amount"),
                        "settled_currency": destination.normalized_data.get("currency"),
                        "settlement_confirmed": False,
                        "_settlement_source": "source_suggestion",
                    }
                )
            source_data.pop("category", None)
            source_issues = tuple(
                issue
                for issue in source.issues
                if not isinstance(issue, dict)
                or issue.get("code") != "semantic_confirmation_required"
            )
            relationship_reason = (
                "Mutual source metadata supplies both sides and both amounts "
                "of one cross-currency transfer."
                if not same_currency
                else "Mutual source metadata links both sides of one transfer."
            )
            relationship = {
                "layer": 1,
                "status": "auto_resolved",
                "classification": "transfer",
                "confidence": 1.0,
                "reason": relationship_reason,
                "related_row_numbers": [destination.row_number],
                "source_account": source_data["account"].get("name"),
                "destination_account": source_data["counter_account"].get("name"),
            }
            output[source.row_number] = replace(
                source,
                normalized_data=source_data,
                decision="include",
                issues=source_issues,
                relationship=relationship,
            )
            output[destination.row_number] = replace(
                destination,
                decision="exclude",
                issues=tuple(
                    issue
                    for issue in destination.issues
                    if not isinstance(issue, dict)
                    or issue.get("code") != "semantic_confirmation_required"
                ),
                relationship={
                    **relationship,
                    "status": "mirrored_row_excluded",
                    "classification": "exclude",
                    "related_row_numbers": [source.row_number],
                },
            )
            handled.update({source.row_number, destination.row_number})
            break
    return tuple(output[row.row_number] for row in rows)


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
            if source.normalized_data.get("amount") != destination.normalized_data.get(
                "amount"
            ) or source.normalized_data.get(
                "currency"
            ) != destination.normalized_data.get("currency"):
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
                decision="include",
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
        return {
            "id": account.account_id,
            "name": account.name,
            "currency": account.currency.upper(),
        }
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
        target["clarification_answers"] = dict(session_mapping["clarification_answers"])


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
    has_amount = (
        "amount" in target_fields
        or {
            "debit_amount",
            "credit_amount",
        }
        <= target_fields
    )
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


def _currency_question_options(
    *,
    observed: dict[str, int] | None = None,
    default_currency: str,
) -> list[dict[str, str]]:
    """Return the full ledger currency catalog with likely choices first."""

    observed = observed or {}
    prioritized = [
        currency
        for currency, _count in sorted(
            observed.items(),
            key=lambda item: (-item[1], item[0]),
        )
        if is_supported_currency(currency)
    ]
    if is_supported_currency(default_currency):
        prioritized.append(default_currency.upper())
    ordered = list(dict.fromkeys([*prioritized, *sorted(supported_currency_codes())]))
    return [{"value": currency, "label": currency} for currency in ordered]


def _account_question_option(account: ExistingAccount) -> dict[str, str]:
    currency = account.currency.upper()
    suffix = f" · •••• {account.card_last4}" if account.card_last4 else ""
    return {
        "value": account.account_id,
        "label": f"{account.name}{suffix} · {currency}",
        "account_id": account.account_id,
        "name": account.name,
        "currency": currency,
    }


def _account_metadata(source_name: str, currency: str) -> dict:
    normalized = source_name.casefold()
    is_credit_card = any(
        token in normalized
        for token in ("credit card", "visa", "mastercard", "amex", "信用卡")
    )
    digits = "".join(character for character in source_name if character.isdigit())
    return {
        "currency": currency,
        "account_type": "credit_card" if is_credit_card else "asset",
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
    answers = dict(mapping.get("clarification_answers") or {})
    metadata = _account_metadata(source_name, context.default_currency)
    resolution = resolve_account(
        AccountCandidate(
            name=source_name,
            currency=None,
            account_type=metadata["account_type"],
            card_last4=metadata["card_last4"],
        ),
        context.accounts,
    )
    if resolution.account_id and resolution.match_kind in {"exact", "strong"}:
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
            "currency": account.currency.upper(),
            "account_type": account.account_type,
        }
        return

    ambiguous = any(item.code == "ambiguous_match" for item in resolution.evidence)
    if ambiguous:
        eligible_accounts = sorted(
            context.accounts,
            key=lambda account: (
                account.name.casefold(),
                account.currency.upper(),
                account.account_id,
            ),
        )
        selected_account_id = str(answers.get("default_account") or "").strip()
        selected_account = next(
            (
                account
                for account in eligible_accounts
                if account.account_id == selected_account_id
            ),
            None,
        )
        if selected_account is not None:
            mapping["default_account_id"] = selected_account.account_id
            mapping["default_account_match"] = {
                "source_value": source_name,
                "entity_id": selected_account.account_id,
                "entity_name": selected_account.name,
                "resolution": "reuse",
                "confidence": 1.0,
                "currency": selected_account.currency.upper(),
                "account_type": selected_account.account_type,
                "matched_via": "file_setup",
            }
            return
        mapping["default_account_match"] = {
            "source_value": source_name,
            "entity_id": None,
            "entity_name": None,
            "resolution": "unresolved",
            "confidence": 0.0,
        }
        mapping["questions"].append(
            {
                "id": "default_account",
                "field": "default_account",
                "question": "Which existing account should receive these transactions?",
                "options": [
                    _account_question_option(account) for account in eligible_accounts
                ],
            }
        )
        return

    answer = str(answers.get("default_account_currency") or "").strip().upper()
    if not is_supported_currency(answer):
        mapping["default_account_match"] = {
            "source_value": source_name,
            "entity_id": None,
            "entity_name": source_name,
            "resolution": "unresolved",
            "confidence": 0.0,
        }
        mapping["questions"].append(
            {
                "id": "default_account_currency",
                "field": "default_account_currency",
                "question": f"What is the native currency of {source_name}?",
                "options": _currency_question_options(
                    default_currency=context.default_currency,
                ),
            }
        )
        return

    proposal = _account_proposal(
        source_value=source_name,
        currency=answer,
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
            metadata["account_type"] = (
                "credit_card" if "credit" in ai_account_type else "liability"
            )
        elif ai_account_type in {"asset", "liability", "credit_card"}:
            metadata["account_type"] = ai_account_type
        # Native currency is a user/ledger fact. AI may refine presentation
        # metadata, but it must not override the confirmed currency.
        if ai_candidate.get("last4"):
            metadata["card_last4"] = str(ai_candidate["last4"])
    identity = ":".join(
        (
            source_value.strip().casefold(),
            str(metadata.get("currency") or currency).strip().upper(),
            str(metadata.get("account_type") or "").strip().casefold(),
        )
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return {
        "source_value": source_value,
        "entity_id": None,
        "entity_name": entity_name,
        "resolution": "create",
        "confidence": confidence,
        **metadata,
        "proposal_key": f"account-{digest}",
    }


def category_proposal_key(
    transaction_type: str,
    path: Sequence[str],
) -> str:
    identity = json.dumps(
        [transaction_type, *path],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(identity.casefold().encode("utf-8")).hexdigest()[:16]
    return f"category-{digest}"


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
        # The parsed row direction is authoritative. AI may improve the path,
        # but allowing it to flip this value creates an expense category for
        # an income row (or vice versa) that only fails at ledger commit.
        confidence = float(ai_candidate.get("confidence") or 1.0)
    else:
        confidence = 1.0
    return {
        "source_value": source_value,
        "entity_id": None,
        "entity_name": source_path[-1] if source_path else source_value,
        "path": list(source_path),
        "resolution": "create",
        "confidence": confidence,
        "category_type": category_type,
        "proposal_key": category_proposal_key(category_type, source_path),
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
        "currency": account.currency.upper(),
        "account_type": account.account_type,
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
        "category_type": category.category_type,
        "matched_via": "ai_suggestion",
    }


def _normalized_account_label(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).strip().casefold().split())


def _uniquely_named_account(
    source_value: str,
    accounts: tuple[ExistingAccount, ...],
) -> ExistingAccount | None:
    normalized = _normalized_account_label(source_value)
    matches = [
        account
        for account in accounts
        if _normalized_account_label(account.name) == normalized
    ]
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True, slots=True)
class _SourceAccountSetup:
    native_currency_by_label: dict[str, str]
    ledger_account_id_by_label: dict[str, str]
    unresolved_by_label: dict[str, tuple[str, str]]


def _source_account_setup(
    *,
    profile: CsvProfile,
    mapping: dict,
    context: CsvImportAnalysisContext,
) -> _SourceAccountSetup:
    currencies_by_source: dict[str, dict[str, int]] = {}
    display_value_by_source: dict[str, str] = {}
    for parsed in profile.rows:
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
        if normalized.draft is None or not normalized.draft.account_source_value:
            continue
        display_value = normalized.draft.account_source_value
        source_value = _normalized_account_label(display_value)
        display_value_by_source.setdefault(source_value, display_value)
        currency = normalized.draft.currency.upper()
        counts = currencies_by_source.setdefault(source_value, {})
        counts[currency] = counts.get(currency, 0) + 1

    native_currency_by_label: dict[str, str] = {}
    ledger_account_id_by_label: dict[str, str] = {}
    unresolved_by_label: dict[str, tuple[str, str]] = {}
    answers = dict(mapping.get("clarification_answers") or {})
    existing_question_ids = {
        str(question.get("id") or "")
        for question in mapping.get("questions", [])
        if isinstance(question, dict)
    }
    for source_label, counts in currencies_by_source.items():
        source_value = display_value_by_source[source_label]
        named_account = _uniquely_named_account(source_value, context.accounts)
        if named_account is not None:
            native_currency_by_label[source_label] = named_account.currency.upper()
            ledger_account_id_by_label[source_label] = named_account.account_id
            continue
        highest_count = max(counts.values())
        dominant_currencies = sorted(
            currency for currency, count in counts.items() if count == highest_count
        )
        dominant_currency = (
            dominant_currencies[0] if len(dominant_currencies) == 1 else None
        )
        fuzzy_resolution = (
            resolve_account(
                AccountCandidate(name=source_value, currency=dominant_currency),
                context.accounts,
            )
            if dominant_currency is not None
            else None
        )
        if fuzzy_resolution is not None and fuzzy_resolution.account_id is not None:
            account_id = fuzzy_resolution.account_id
            fuzzy_account = next(
                account
                for account in context.accounts
                if account.account_id == account_id
            )
            native_currency_by_label[source_label] = fuzzy_account.currency.upper()
            ledger_account_id_by_label[source_label] = fuzzy_account.account_id
            continue
        same_name_accounts = sorted(
            (
                account
                for account in context.accounts
                if _normalized_account_label(account.name) == source_label
            ),
            key=lambda account: (
                account.name.casefold(),
                account.currency.upper(),
                account.account_id,
            ),
        )
        if same_name_accounts:
            question_digest = hashlib.sha256(source_label.encode("utf-8")).hexdigest()[
                :12
            ]
            question_id = f"account_match:{question_digest}"
            answer = str(answers.get(question_id) or "").strip()
            selected_account = next(
                (
                    account
                    for account in same_name_accounts
                    if account.account_id == answer
                ),
                None,
            )
            if selected_account is not None:
                native_currency_by_label[source_label] = (
                    selected_account.currency.upper()
                )
                ledger_account_id_by_label[source_label] = selected_account.account_id
                continue
            unresolved_by_label[source_label] = (
                "unresolved_account",
                "Choose the matching ledger account in File setup.",
            )
            if question_id not in existing_question_ids:
                mapping["questions"].append(
                    {
                        "id": question_id,
                        "field": question_id,
                        "question": f"Which existing account is {source_value}?",
                        "options": [
                            _account_question_option(account)
                            for account in same_name_accounts
                        ],
                    }
                )
                existing_question_ids.add(question_id)
            continue

        question_digest = hashlib.sha256(source_label.encode("utf-8")).hexdigest()[:12]
        question_id = f"account_currency:{question_digest}"
        answer = str(answers.get(question_id) or "").strip().upper()
        if is_supported_currency(answer):
            native_currency_by_label[source_label] = answer
            continue
        if dominant_currency is not None:
            native_currency_by_label[source_label] = dominant_currency
            continue

        unresolved_by_label[source_label] = (
            "unresolved_account_currency",
            "Choose this account's native currency in File setup.",
        )
        if question_id not in existing_question_ids:
            mapping["questions"].append(
                {
                    "id": question_id,
                    "field": question_id,
                    "question": (f"What is the native currency of {source_value}?"),
                    "options": _currency_question_options(
                        observed=counts,
                        default_currency=context.default_currency,
                    ),
                }
            )
            existing_question_ids.add(question_id)
    return _SourceAccountSetup(
        native_currency_by_label=native_currency_by_label,
        ledger_account_id_by_label=ledger_account_id_by_label,
        unresolved_by_label=unresolved_by_label,
    )


def _analyze_rows(
    *,
    profile: CsvProfile,
    mapping: dict,
    context: CsvImportAnalysisContext,
) -> tuple[tuple[CsvImportRow, ...], tuple[dict, ...], tuple[dict, ...]]:
    rows: list[CsvImportRow] = []
    account_match_by_source: dict[tuple[str, str], dict] = {}
    category_match_by_source: dict[tuple[str, str], dict] = {}
    source_account_setup = _source_account_setup(
        profile=profile,
        mapping=mapping,
        context=context,
    )
    default_account_match = mapping.get("default_account_match")
    if isinstance(default_account_match, dict):
        account_match_by_source[
            (
                str(default_account_match["source_value"]),
                str(
                    default_account_match.get("currency") or context.default_currency
                ).upper(),
            )
        ] = dict(default_account_match)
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
                    raw_data=dict(zip(profile.headers, parsed.values, strict=False)),
                    normalized_data={},
                    confidence=0.0,
                    decision="include",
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
                "_currency_provenance": draft.currency_provenance,
                "transaction_type": direction_value,
                "external_id": draft.external_id,
            }
            if draft.budget_tag in CANONICAL_LEDGER_TAGS:
                normalized_data["tags"] = [draft.budget_tag]
            if draft.counterparty:
                normalized_data["counterparty"] = draft.counterparty
            if draft.settled_amount is not None:
                normalized_data["settled_amount"] = float(draft.settled_amount)
                # File-mapped settlement is authoritative — no confirm pill.
                normalized_data["settlement_confirmed"] = True
            if draft.settled_currency is not None:
                normalized_data["settled_currency"] = draft.settled_currency
            if draft.executed_fx_rate is not None:
                normalized_data["executed_fx_rate"] = float(draft.executed_fx_rate)
            account_id = draft.account_id
            account_scope_id = account_id
            account_shape: dict | None = None
            if draft.account_source_value:
                source_label = _normalized_account_label(draft.account_source_value)
                selected_account_id = (
                    source_account_setup.ledger_account_id_by_label.get(source_label)
                )
                selected_account = next(
                    (
                        item
                        for item in context.accounts
                        if item.account_id == selected_account_id
                    ),
                    None,
                )
                account_id = selected_account.account_id if selected_account else None
                account_scope_id = account_id
                if selected_account is not None:
                    match = {
                        "source_value": draft.account_source_value,
                        "entity_id": account_id,
                        "entity_name": selected_account.name,
                        "resolution": "reuse",
                        "confidence": 1.0,
                        "currency": selected_account.currency.upper(),
                        "account_type": selected_account.account_type,
                        "matched_via": "file_setup"
                        if len(
                            [
                                item
                                for item in context.accounts
                                if _normalized_account_label(item.name) == source_label
                            ]
                        )
                        > 1
                        else "ledger_name",
                    }
                    account_shape = {
                        "id": account_id,
                        "name": selected_account.name,
                        "currency": selected_account.currency.upper(),
                    }
                elif source_label in source_account_setup.unresolved_by_label:
                    issue_code, issue_message = (
                        source_account_setup.unresolved_by_label[source_label]
                    )
                    match = {
                        "source_value": draft.account_source_value,
                        "entity_id": None,
                        "entity_name": draft.account_source_value,
                        "resolution": "unresolved",
                        "confidence": 0.0,
                    }
                    issues.append(
                        {
                            "code": issue_code,
                            "message": issue_message,
                            "field": "account",
                        }
                    )
                else:
                    proposal_currency = (
                        source_account_setup.native_currency_by_label.get(source_label)
                    )
                    if proposal_currency is None:
                        match = {
                            "source_value": draft.account_source_value,
                            "entity_id": None,
                            "entity_name": draft.account_source_value,
                            "resolution": "unresolved",
                            "confidence": 0.0,
                        }
                        issues.append(
                            {
                                "code": "unresolved_account_currency",
                                "message": (
                                    "Choose this account's native currency "
                                    "in File setup."
                                ),
                                "field": "account",
                            }
                        )
                    else:
                        proposal = _account_proposal(
                            source_value=draft.account_source_value,
                            currency=proposal_currency,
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
                                "currency": str(reuse.get("currency") or "").upper(),
                            }
                        else:
                            match = proposal
                            account_scope_id = str(match["proposal_key"])
                            account_shape = {
                                "id": None,
                                "name": match["entity_name"],
                                "source_value": draft.account_source_value,
                                "proposal_key": match["proposal_key"],
                                "currency": str(match.get("currency") or "").upper(),
                            }
                account_match_by_source[
                    (
                        draft.account_source_value,
                        str(
                            match.get("currency")
                            or source_account_setup.native_currency_by_label.get(
                                source_label,
                                "",
                            )
                        ).upper(),
                    )
                ] = match
                confidence = min(confidence, float(match["confidence"]))
            elif isinstance(default_account_match, dict):
                if default_account_match.get("resolution") == "reuse":
                    account_scope_id = str(default_account_match["entity_id"])
                    account_shape = {
                        "id": default_account_match["entity_id"],
                        "name": default_account_match["entity_name"],
                        "currency": str(
                            default_account_match.get("currency")
                            or context.default_currency
                        ).upper(),
                    }
                elif default_account_match.get("resolution") == "create":
                    account_scope_id = str(default_account_match["proposal_key"])
                    account_shape = {
                        "id": None,
                        "name": default_account_match["entity_name"],
                        "source_value": default_account_match["source_value"],
                        "proposal_key": default_account_match["proposal_key"],
                        "currency": str(
                            default_account_match.get("currency")
                            or context.default_currency
                        ).upper(),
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
                    "currency": (
                        account.currency.upper()
                        if account is not None
                        else draft.currency.upper()
                    ),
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
                        "category_type": direction_value,
                    }
                    normalized_data["category"] = {
                        "id": category_id,
                        "name": category.name,
                        "path": list(source_path),
                        "type": category.category_type,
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
                            "type": reuse["category_type"],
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
                            "type": match["category_type"],
                        }
                category_match_by_source[
                    (draft.category_source_value, direction_value)
                ] = match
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
                    "type": category.category_type if category else direction_value,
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
                duplicate_scope = [
                    transaction
                    for transaction in duplicate_candidates
                    if not (
                        transaction.transaction_id.startswith("csv-row:")
                        and candidate.external_id
                        and transaction.external_id
                        and candidate.external_id != transaction.external_id
                    )
                ]
                detection = detect_transaction_duplicates(
                    candidate,
                    duplicate_scope,
                )
                exact_external_matches = tuple(
                    match
                    for match in detection.exact_matches
                    if match.match_kind == "exact_external_id"
                )
                fingerprint_matches = tuple(
                    match
                    for match in detection.exact_matches
                    if match.match_kind != "exact_external_id"
                )
                if exact_external_matches:
                    duplicate = {
                        "status": "exact",
                        "matches": _duplicate_match_payloads(
                            exact_external_matches,
                            duplicate_scope,
                        ),
                    }
                elif fingerprint_matches or detection.fuzzy_matches:
                    review_matches = (*fingerprint_matches, *detection.fuzzy_matches)
                    duplicate = {
                        "status": "possible",
                        "matches": _duplicate_match_payloads(
                            review_matches,
                            duplicate_scope,
                        ),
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
            "exclude" if duplicate and duplicate["status"] == "exact" else "include"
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
