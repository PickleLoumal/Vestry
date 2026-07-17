"""Deterministic ledger-history and description-based CSV entity inference.

The importer uses this layer only after transaction direction and explicit source
categories are resolved.  It is deliberately provider-free: existing ledger habits
win, a small multilingual vocabulary handles unambiguous descriptions, and only a
repeated unknown merchant may produce a reviewable new-category proposal.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

from rapidfuzz import fuzz

from vestry.imports.contracts import CsvImportRow
from vestry.imports.matching import (
    ExistingCategory,
    ExistingTransaction,
    SourceCategoryPath,
    resolve_category,
)

_HISTORY_SIMILARITY_THRESHOLD = 0.82
_HISTORY_TOP_SHARE = 0.72
_HISTORY_MARGIN = 0.20
_REPEATED_DESCRIPTION_MINIMUM = 3

_NOISE_WORDS = frozenset(
    {
        "card",
        "charge",
        "debit",
        "monthly",
        "month",
        "online",
        "payment",
        "pos",
        "purchase",
        "recurring",
        "transaction",
        "visa",
        "付款",
        "交易",
        "支付",
        "消费",
        "消費",
        "月费",
        "月費",
    }
)


@dataclass(frozen=True, slots=True)
class _SemanticCategoryRule:
    transaction_type: str
    keywords: tuple[str, ...]
    paths: tuple[tuple[str, ...], ...]


_SEMANTIC_RULES = (
    _SemanticCategoryRule(
        "expense",
        (
            "mcdonald",
            "starbucks",
            "restaurant",
            "coffee",
            "cafe",
            "deliveroo",
            "foodpanda",
            "itamama",
            "餐厅",
            "餐廳",
            "咖啡",
            "外卖",
            "外賣",
            "大众点评",
            "大眾點評",
            "美团",
            "美團",
        ),
        (("Food", "Dining out"), ("餐饮", "外出就餐"), ("餐飲", "外出用餐")),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "supermarket",
            "grocery",
            "groceries",
            "wellcome",
            "citysuper",
            "超市",
            "百佳",
            "惠康",
            "食品杂货",
            "食品雜貨",
        ),
        (("Food", "Groceries"), ("餐饮", "食品杂货"), ("餐飲", "食品雜貨")),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "uber",
            "taxi",
            "metro",
            "railway",
            "mtr",
            "didi",
            "滴滴",
            "地铁",
            "地鐵",
            "港铁",
            "港鐵",
            "出租车",
            "出租車",
            "巴士",
        ),
        (("Transport",), ("交通",)),
    ),
    _SemanticCategoryRule(
        "expense",
        ("rent", "landlord", "房租", "租金"),
        (
            ("Housing & utilities", "Rent"),
            ("住房与公用事业", "房租"),
            ("住房與公用事業", "租金"),
        ),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "electricity",
            "water bill",
            "gas bill",
            "utility",
            "utilities",
            "电费",
            "電費",
            "水费",
            "水費",
            "煤气",
            "煤氣",
            "公用事业",
            "公用事業",
        ),
        (
            ("Housing & utilities", "Utilities"),
            ("住房与公用事业", "水电与公用事业"),
            ("住房與公用事業", "水電與公用事業"),
        ),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "hospital",
            "clinic",
            "doctor",
            "dental",
            "pharmacy",
            "医院",
            "醫院",
            "诊所",
            "診所",
            "药房",
            "藥房",
            "医疗",
            "醫療",
        ),
        (
            ("Health & protection", "Medical & care"),
            ("健康与保障", "医疗与照护"),
            ("健康與保障", "醫療與照護"),
        ),
    ),
    _SemanticCategoryRule(
        "expense",
        ("insurance", "insurance premium", "保费", "保費", "保险", "保險"),
        (
            ("Health & protection", "Insurance"),
            ("健康与保障", "保险"),
            ("健康與保障", "保險"),
        ),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "tuition",
            "course",
            "school fee",
            "education",
            "学费",
            "學費",
            "课程",
            "課程",
            "教育",
        ),
        (("Education & development",), ("教育与发展",), ("教育與發展",)),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "netflix",
            "spotify",
            "disney plus",
            "youtube premium",
            "subscription",
            "会员",
            "會員",
            "订阅",
            "訂閱",
        ),
        (("Lifestyle", "Subscriptions"), ("生活方式", "订阅"), ("生活方式", "訂閱")),
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "bank fee",
            "service fee",
            "finance charge",
            "手续费",
            "手續費",
            "银行费用",
            "銀行費用",
        ),
        (("Bank & financial fees",), ("银行与金融费用",), ("銀行與金融費用",)),
    ),
    _SemanticCategoryRule(
        "income",
        ("salary", "payroll", "wages", "工资", "工資", "薪金", "薪水"),
        (
            ("Income sources", "Salary & wages"),
            ("收入来源", "工资与薪金"),
            ("收入來源", "工資與薪金"),
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class DeterministicEntityInferenceResult:
    rows: tuple[CsvImportRow, ...]
    category_matches: tuple[dict, ...]
    summary: dict[str, object]


@dataclass(frozen=True, slots=True)
class _CategoryChoice:
    category_id: str
    confidence: float
    history_matches: int


def normalize_description_signature(value: object) -> str:
    """Return a stable merchant-like signature without IDs or payment boilerplate."""

    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)
    text = re.sub(r"\b[a-z]*\d[a-z\d-]{5,}\b", " ", text)
    text = re.sub(r"\b\d+(?:[./:-]\d+)+\b", " ", text)
    text = re.sub(r"\b\d+\b", " ", text)
    text = re.sub(r"[^\w\u3400-\u9fff]+", " ", text, flags=re.UNICODE)
    tokens = [token for token in text.split() if token not in _NOISE_WORDS]
    return " ".join(tokens)


def _category_path(
    category: ExistingCategory,
    categories_by_id: dict[str, ExistingCategory],
) -> tuple[str, ...]:
    names = [category.name]
    visited = {category.category_id}
    parent_id = category.parent_id
    while parent_id and parent_id not in visited:
        parent = categories_by_id.get(parent_id)
        if parent is None:
            break
        names.append(parent.name)
        visited.add(parent.category_id)
        parent_id = parent.parent_id
    return tuple(reversed(names))


def _description_similarity(candidate: str, historical: str) -> float:
    if not candidate or not historical:
        return 0.0
    if candidate == historical:
        return 1.0
    return max(
        fuzz.WRatio(candidate, historical),
        fuzz.token_set_ratio(candidate, historical),
        fuzz.partial_ratio(candidate, historical) * 0.95,
    ) / 100


def _amount_score(candidate: object, historical: Decimal) -> float:
    try:
        amount = abs(Decimal(str(candidate)))
        prior = abs(historical)
    except (InvalidOperation, TypeError, ValueError):
        return 0.0
    if amount == prior:
        return 0.03
    if amount and abs(amount - prior) / amount <= Decimal("0.15"):
        return 0.015
    return 0.0


def _row_account_id(row: CsvImportRow) -> str | None:
    account = row.normalized_data.get("account")
    if not isinstance(account, dict) or not account.get("id"):
        return None
    return str(account["id"])


def _history_category_choice(
    row: CsvImportRow,
    *,
    signature: str,
    transactions: Sequence[ExistingTransaction],
    categories_by_id: dict[str, ExistingCategory],
    leaf_ids: set[str],
) -> _CategoryChoice | None:
    transaction_type = str(row.normalized_data.get("transaction_type") or "")
    account_id = _row_account_id(row)
    votes: dict[str, float] = defaultdict(float)
    counts: Counter[str] = Counter()
    exact_counts: Counter[str] = Counter()
    top_scores: dict[str, float] = defaultdict(float)
    for transaction in transactions:
        category_id = str(transaction.category_id or "")
        category = categories_by_id.get(category_id)
        if (
            not category
            or category_id not in leaf_ids
            or category.category_type.casefold() != transaction_type.casefold()
            or (
                transaction.transaction_type
                and transaction.transaction_type.casefold()
                != transaction_type.casefold()
            )
        ):
            continue
        historical_signature = normalize_description_signature(transaction.description)
        similarity = _description_similarity(signature, historical_signature)
        if similarity < _HISTORY_SIMILARITY_THRESHOLD:
            continue
        score = min(
            1.0,
            similarity
            + _amount_score(row.normalized_data.get("amount"), transaction.amount)
            + (0.02 if account_id and account_id == transaction.account_id else 0.0),
        )
        votes[category_id] += score
        counts[category_id] += 1
        top_scores[category_id] = max(top_scores[category_id], score)
        if signature == historical_signature:
            exact_counts[category_id] += 1

    if not votes:
        return None
    ranked = sorted(votes.items(), key=lambda item: (-item[1], item[0]))
    top_id, top_weight = ranked[0]
    second_weight = ranked[1][1] if len(ranked) > 1 else 0.0
    total_weight = sum(votes.values())
    share = top_weight / total_weight
    margin = (top_weight - second_weight) / total_weight
    competing_exact = sum(exact_counts.values()) - exact_counts[top_id]
    exact_match = (
        exact_counts[top_id] >= 1
        and competing_exact == 0
        and share >= 0.75
        and top_scores[top_id] >= 0.95
    )
    repeated_fuzzy = (
        counts[top_id] >= 2
        and share >= _HISTORY_TOP_SHARE
        and margin >= _HISTORY_MARGIN
        and top_scores[top_id] >= 0.84
    )
    if not exact_match and not repeated_fuzzy:
        return None
    confidence = (
        0.97
        if exact_match
        else round(min(0.94, top_weight / counts[top_id]), 4)
    )
    return _CategoryChoice(
        category_id=top_id,
        confidence=confidence,
        history_matches=counts[top_id],
    )


def _contains_keyword(signature: str, keyword: str) -> bool:
    normalized = normalize_description_signature(keyword)
    if not normalized:
        return False
    if re.search(r"[\u3400-\u9fff]", normalized):
        return normalized.replace(" ", "") in signature.replace(" ", "")
    return bool(re.search(rf"(?<!\w){re.escape(normalized)}(?!\w)", signature))


def _semantic_rule(
    signature: str,
    transaction_type: str,
) -> _SemanticCategoryRule | None:
    return next(
        (
            rule
            for rule in _SEMANTIC_RULES
            if rule.transaction_type == transaction_type
            and any(_contains_keyword(signature, keyword) for keyword in rule.keywords)
        ),
        None,
    )


def _resolve_rule_category(
    rule: _SemanticCategoryRule,
    categories: Sequence[ExistingCategory],
) -> str | None:
    for path in rule.paths:
        resolution = resolve_category(
            SourceCategoryPath(path=path, category_type=rule.transaction_type),
            categories,
        )
        if resolution.category_id:
            return resolution.category_id
    return None


def _preferred_path(
    paths: Sequence[tuple[str, ...]],
    *,
    signature: str,
    transaction_type: str,
    categories: Sequence[ExistingCategory],
) -> tuple[str, ...]:
    roots = {
        unicodedata.normalize("NFKC", category.name).strip().casefold()
        for category in categories
        if category.parent_id is None
        and category.category_type.casefold() == transaction_type.casefold()
    }
    matching_root = next(
        (
            path
            for path in paths
            if path
            and unicodedata.normalize("NFKC", path[0]).strip().casefold() in roots
        ),
        None,
    )
    if matching_root is not None:
        return matching_root
    wants_chinese = bool(re.search(r"[\u3400-\u9fff]", signature))
    localized = next(
        (
            path
            for path in paths
            if bool(re.search(r"[\u3400-\u9fff]", " ".join(path)))
            == wants_chinese
        ),
        None,
    )
    return localized or paths[0]


def _display_merchant(description: object) -> str:
    value = unicodedata.normalize("NFKC", str(description or "")).strip()
    value = re.sub(r"\b[a-z]*\d[a-z\d-]{5,}\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d+\b", " ", value)
    value = " ".join(value.split()).strip(" -_/.,")
    return value[:60]


def _other_path(
    merchant: str,
    *,
    signature: str,
    transaction_type: str,
    categories: Sequence[ExistingCategory],
) -> tuple[str, ...]:
    roots = (
        ("Other", "其他", "其他支出")
        if transaction_type == "expense"
        else ("Other income", "其他收入")
    )
    existing_root = next(
        (
            category.name
            for category in categories
            if category.parent_id is None
            and category.category_type.casefold() == transaction_type.casefold()
            and category.name.casefold() in {root.casefold() for root in roots}
        ),
        None,
    )
    if existing_root:
        return (existing_root, merchant)
    chinese = bool(re.search(r"[\u3400-\u9fff]", signature))
    if chinese:
        return (
            "其他收入" if transaction_type == "income" else "其他",
            merchant,
        )
    return (
        "Other income" if transaction_type == "income" else "Other",
        merchant,
    )


def _reuse_match(
    *,
    description: str,
    signature: str,
    category: ExistingCategory,
    path: tuple[str, ...],
    confidence: float,
    matched_via: str,
    history_matches: int = 0,
) -> dict:
    evidence = {"description_signature": signature}
    if history_matches:
        evidence["history_matches"] = history_matches
    return {
        "source_value": description,
        "entity_id": category.category_id,
        "entity_name": category.name,
        "path": list(path),
        "resolution": "reuse",
        "confidence": confidence,
        "category_type": category.category_type,
        "matched_via": matched_via,
        "evidence": evidence,
    }


def _proposal_match(
    *,
    description: str,
    signature: str,
    path: tuple[str, ...],
    transaction_type: str,
    confidence: float,
    matched_via: str,
    repeat_count: int,
) -> dict:
    identity = f"{transaction_type}:{'/'.join(path)}"
    digest = hashlib.sha256(identity.casefold().encode("utf-8")).hexdigest()[:16]
    return {
        "source_value": description,
        "entity_id": None,
        "entity_name": path[-1],
        "path": list(path),
        "resolution": "create",
        "confidence": confidence,
        "category_type": transaction_type,
        "proposal_key": f"category-{digest}",
        "matched_via": matched_via,
        "evidence": {
            "description_signature": signature,
            "repeat_count": repeat_count,
        },
    }


def _category_shape(match: dict) -> dict:
    return {
        "id": match.get("entity_id"),
        "name": match["entity_name"],
        "path": list(match["path"]),
        **(
            {
                "source_value": match["source_value"],
                "proposal_key": match["proposal_key"],
            }
            if match.get("proposal_key")
            else {}
        ),
        "matched_via": match["matched_via"],
        "confidence": match["confidence"],
    }


def infer_deterministic_ledger_entities(
    rows: Sequence[CsvImportRow],
    *,
    categories: Sequence[ExistingCategory],
    transactions: Sequence[ExistingTransaction],
) -> DeterministicEntityInferenceResult:
    """Fill missing leaf categories from ledger habits and explainable rules."""

    categories_by_id = {category.category_id: category for category in categories}
    parent_ids = {
        category.parent_id for category in categories if category.parent_id is not None
    }
    leaf_ids = set(categories_by_id) - parent_ids
    candidates = [
        row
        for row in rows
        if row.decision != "exclude"
        and row.normalized_data.get("transaction_type") in {"expense", "income"}
        and not isinstance(row.normalized_data.get("category"), dict)
        and normalize_description_signature(row.normalized_data.get("description"))
    ]
    signature_counts = Counter(
        normalize_description_signature(row.normalized_data.get("description"))
        for row in candidates
    )
    output_by_id = {row.id: row for row in rows}
    matches_by_target: dict[str, dict] = {}
    history_rows = 0
    semantic_rows = 0
    repeated_proposals: set[str] = set()

    for row in candidates:
        data = dict(row.normalized_data)
        description = str(data.get("description") or "").strip()
        signature = normalize_description_signature(description)
        transaction_type = str(data.get("transaction_type") or "")
        match: dict | None = None

        history_choice = _history_category_choice(
            row,
            signature=signature,
            transactions=transactions,
            categories_by_id=categories_by_id,
            leaf_ids=leaf_ids,
        )
        if history_choice is not None:
            category = categories_by_id[history_choice.category_id]
            match = _reuse_match(
                description=description,
                signature=signature,
                category=category,
                path=_category_path(category, categories_by_id),
                confidence=history_choice.confidence,
                matched_via="ledger_history",
                history_matches=history_choice.history_matches,
            )
            history_rows += 1
        else:
            rule = _semantic_rule(signature, transaction_type)
            if rule is not None:
                category_id = _resolve_rule_category(rule, categories)
                if category_id:
                    category = categories_by_id[category_id]
                    match = _reuse_match(
                        description=description,
                        signature=signature,
                        category=category,
                        path=_category_path(category, categories_by_id),
                        confidence=0.92,
                        matched_via="description_semantics",
                    )
                else:
                    path = _preferred_path(
                        rule.paths,
                        signature=signature,
                        transaction_type=transaction_type,
                        categories=categories,
                    )
                    match = _proposal_match(
                        description=description,
                        signature=signature,
                        path=path,
                        transaction_type=transaction_type,
                        confidence=0.88,
                        matched_via="description_semantics",
                        repeat_count=signature_counts[signature],
                    )
                semantic_rows += 1
            elif signature_counts[signature] >= _REPEATED_DESCRIPTION_MINIMUM:
                merchant = _display_merchant(description)
                if merchant:
                    path = _other_path(
                        merchant,
                        signature=signature,
                        transaction_type=transaction_type,
                        categories=categories,
                    )
                    match = _proposal_match(
                        description=description,
                        signature=signature,
                        path=path,
                        transaction_type=transaction_type,
                        confidence=0.78,
                        matched_via="repeated_description",
                        repeat_count=signature_counts[signature],
                    )
                    repeated_proposals.add(str(match["proposal_key"]))

        if match is None:
            continue
        data["category"] = _category_shape(match)
        output_by_id[row.id] = replace(row, normalized_data=data)
        target_key = str(match.get("entity_id") or match.get("proposal_key"))
        matches_by_target.setdefault(target_key, match)

    return DeterministicEntityInferenceResult(
        rows=tuple(output_by_id[row.id] for row in rows),
        category_matches=tuple(
            matches_by_target[key] for key in sorted(matches_by_target)
        ),
        summary={
            "ai_used": False,
            "history_matches": history_rows,
            "semantic_matches": semantic_rows,
            "repeated_description_proposals": len(repeated_proposals),
            "thresholds": {
                "history_similarity": _HISTORY_SIMILARITY_THRESHOLD,
                "history_top_share": _HISTORY_TOP_SHARE,
                "history_margin": _HISTORY_MARGIN,
                "repeated_description_minimum": _REPEATED_DESCRIPTION_MINIMUM,
            },
        },
    )


__all__ = [
    "DeterministicEntityInferenceResult",
    "infer_deterministic_ledger_entities",
    "normalize_description_signature",
]
