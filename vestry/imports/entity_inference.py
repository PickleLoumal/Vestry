"""Deterministic ledger-history and description-based CSV entity inference.

The importer uses this layer only after transaction direction and explicit source
categories are resolved.  It follows the approach shared by mature importers
(GnuCash Bayes matching, deb-sig/double-entry-generator rules): counterparty and
description signals map onto ledger habits or the built-in canonical taxonomy,
and anything unmatched stays uncategorized for manual review.  New categories are
only ever proposed from the canonical taxonomy - never from merchant strings.
"""

from __future__ import annotations

import hashlib
import json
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
from vestry.onboarding.category_recommendations import canonical_category_paths

_HISTORY_SIMILARITY_THRESHOLD = 0.82
_HISTORY_TOP_SHARE = 0.72
_HISTORY_MARGIN = 0.20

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
    """Maps multilingual keywords onto one canonical taxonomy node."""

    transaction_type: str
    keywords: tuple[str, ...]
    semantic_id: str

    @property
    def paths(self) -> tuple[tuple[str, ...], ...]:
        return canonical_category_paths(self.semantic_id)


# Ordered specific-to-general: the first matching rule wins, mirroring the
# rule-priority convention of deb-sig/double-entry-generator configs.
_SEMANTIC_RULES = (
    _SemanticCategoryRule(
        "expense",
        (
            "uber",
            "lyft",
            "grab",
            "taxi",
            "metro",
            "railway",
            "train ticket",
            "flight",
            "airline",
            "airways",
            "mtr",
            "didi",
            "滴滴",
            "高德打车",
            "花小猪",
            "曹操出行",
            "如祺出行",
            "t3出行",
            "嘀嗒出行",
            "打车",
            "打車",
            "网约车",
            "出租车",
            "出租車",
            "租车",
            "租車",
            "神州租车",
            "一嗨租车",
            "地铁",
            "地鐵",
            "港铁",
            "港鐵",
            "轨道交通",
            "高铁",
            "火车票",
            "铁路",
            "鐵路",
            "12306",
            "机票",
            "航空",
            "航班",
            "巴士",
            "公交",
            "客运",
            "轮渡",
            "渡轮",
            "共享单车",
            "单车",
            "哈啰",
            "青桔",
            "骑行",
            "先乘车后付款",
            "乘车",
            "乘車",
            "车票",
            "車票",
            "加油",
            "中石化",
            "中石油",
            "petrol",
            "gas station",
            "停车",
            "停車",
            "parking",
            "高速收费",
            "过路费",
            "过桥费",
            "etc通行",
            "充电桩",
        ),
        "expense.transport",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "mcdonald",
            "kfc",
            "burger king",
            "pizza hut",
            "starbucks",
            "星巴克",
            "luckin",
            "restaurant",
            "coffee",
            "cafe",
            "bakery",
            "deliveroo",
            "foodpanda",
            "itamama",
            "maxim",
            "sukiya",
            "yoshinoya",
            "麦当劳",
            "金拱门",
            "肯德基",
            "必胜客",
            "汉堡",
            "瑞幸",
            "库迪",
            "喜茶",
            "奈雪",
            "蜜雪冰城",
            "霸王茶姬",
            "奶茶",
            "茶饮",
            "咖啡",
            "餐厅",
            "餐廳",
            "餐饮",
            "餐飲",
            "饭店",
            "饭馆",
            "酒楼",
            "食堂",
            "小吃",
            "快餐",
            "面馆",
            "米线",
            "米粉",
            "麻辣烫",
            "火锅",
            "烧烤",
            "烤肉",
            "炸鸡",
            "烘焙",
            "蛋糕",
            "甜品",
            "点餐",
            "外卖",
            "外賣",
            "大众点评",
            "大眾點評",
            "美团",
            "美團",
            "饿了么",
            "餓了麼",
        ),
        "expense.food.dining_out",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "supermarket",
            "grocery",
            "groceries",
            "wellcome",
            "citysuper",
            "walmart",
            "carrefour",
            "aeon",
            "costco",
            "7-eleven",
            "seven eleven",
            "family mart",
            "lawson",
            "超市",
            "超級市場",
            "百佳",
            "惠康",
            "永辉",
            "物美",
            "华润万家",
            "大润发",
            "盒马",
            "山姆",
            "沃尔玛",
            "家乐福",
            "便利店",
            "便利",
            "全家",
            "罗森",
            "美宜佳",
            "菜市场",
            "生鲜",
            "水果店",
            "食品杂货",
            "食品雜貨",
            "粮油",
        ),
        "expense.food.groceries",
    ),
    _SemanticCategoryRule(
        "expense",
        ("rent", "landlord", "房租", "房东", "房東"),
        "expense.housing.rent",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "electricity",
            "water bill",
            "gas bill",
            "utility",
            "utilities",
            "broadband",
            "mobile plan",
            "电费",
            "電費",
            "水费",
            "水費",
            "煤气",
            "煤氣",
            "燃气",
            "燃氣",
            "水电",
            "水電",
            "公用事业",
            "公用事業",
            "生活缴费",
            "生活缴纳",
            "话费",
            "話費",
            "手机充值",
            "宽带",
            "寬帶",
            "中国移动",
            "中國移動",
            "中国联通",
            "中国电信",
            "china mobile",
            "china unicom",
        ),
        "expense.housing.utilities",
    ),
    _SemanticCategoryRule(
        "expense",
        ("物业费", "物业管理", "物業費", "物業管理", "property management"),
        "expense.housing.property_charges",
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
            "药店",
            "大药房",
            "医疗",
            "醫療",
            "口腔",
            "牙科",
            "体检",
            "體檢",
            "挂号",
            "掛號",
        ),
        "expense.health_protection.medical_care",
    ),
    _SemanticCategoryRule(
        "expense",
        ("insurance", "insurance premium", "保费", "保費", "保险", "保險"),
        "expense.health_protection.insurance",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "tuition",
            "course",
            "school fee",
            "education",
            "udemy",
            "coursera",
            "学费",
            "學費",
            "课程",
            "課程",
            "培训",
            "培訓",
            "教育",
            "书店",
            "書店",
            "驾校",
            "駕校",
        ),
        "expense.education_development",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "幼儿园",
            "幼兒園",
            "托儿所",
            "托育",
            "childcare",
            "kindergarten",
            "nursery",
        ),
        "expense.household_care.childcare",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "宠物",
            "寵物",
            "兽医",
            "獸醫",
            "pet shop",
            "petco",
            "vet clinic",
        ),
        "expense.household_care.pet_care",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "个人所得税",
            "个税",
            "税务局",
            "社保",
            "公积金",
            "tax bureau",
            "income tax",
            "social security",
        ),
        "expense.work_taxes.taxes_professional_fees",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "netflix",
            "spotify",
            "disney plus",
            "youtube premium",
            "apple.com/bill",
            "app store",
            "icloud",
            "steam",
            "playstation",
            "nintendo",
            "subscription",
            "会员",
            "會員",
            "订阅",
            "訂閱",
            "电影",
            "電影",
            "影院",
            "cinema",
            "剧本杀",
            "网咖",
            "网吧",
            "網咖",
            "ktv",
            "游戏",
            "遊戲",
            "bilibili",
            "爱奇艺",
            "腾讯视频",
            "优酷",
            "淘宝",
            "天猫",
            "京东",
            "拼多多",
            "唯品会",
            "得物",
            "闲鱼",
            "amazon",
            "taobao",
            "苏宁",
            "宜家",
            "ikea",
            "优衣库",
            "uniqlo",
            "无印良品",
            "泡泡玛特",
            "酒店",
            "hotel",
            "airbnb",
            "booking.com",
            "民宿",
            "理发",
            "理發",
            "美发",
            "美容",
            "健身",
            "gym",
        ),
        "expense.lifestyle",
    ),
    _SemanticCategoryRule(
        "expense",
        (
            "bank fee",
            "service fee",
            "annual fee",
            "finance charge",
            "手续费",
            "手續費",
            "年费",
            "年費",
            "银行费用",
            "銀行費用",
            "利息支出",
        ),
        "expense.bank_financial_fees",
    ),
    _SemanticCategoryRule(
        "income",
        (
            "salary",
            "payroll",
            "wages",
            "工资",
            "工資",
            "薪金",
            "薪水",
            "薪资",
            "薪資",
            "代发",
            "代發",
            "发薪",
            "發薪",
        ),
        "income.salary_wages",
    ),
    _SemanticCategoryRule(
        "income",
        (
            "dividend",
            "interest income",
            "股息",
            "分红",
            "分紅",
            "利息",
            "理财收益",
            "基金收益",
            "收益发放",
            "收益發放",
        ),
        "income.investment",
    ),
    _SemanticCategoryRule(
        "income",
        ("rental income", "租金收入", "房租收入"),
        "income.rental",
    ),
    _SemanticCategoryRule(
        "income",
        ("货款", "貨款", "营业收入", "營業收入", "sales revenue"),
        "income.business_revenue",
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


def _row_signals(row: CsvImportRow) -> tuple[str, ...]:
    """Counterparty-first matching signals, mirroring peer/item rule matching."""

    data = row.normalized_data
    return tuple(
        dict.fromkeys(
            signal
            for signal in (
                normalize_description_signature(data.get("counterparty")),
                normalize_description_signature(data.get("description")),
            )
            if signal
        )
    )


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
    signals: tuple[str, ...],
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
        similarity = max(
            (
                _description_similarity(signal, historical_signature)
                for signal in signals
            ),
            default=0.0,
        )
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
        if historical_signature in signals:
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
    signals: tuple[str, ...],
    transaction_type: str,
) -> _SemanticCategoryRule | None:
    return next(
        (
            rule
            for rule in _SEMANTIC_RULES
            if rule.transaction_type == transaction_type
            and any(
                _contains_keyword(signal, keyword)
                for signal in signals
                for keyword in rule.keywords
            )
        ),
        None,
    )


def _resolve_rule_category(
    paths: Sequence[tuple[str, ...]],
    *,
    transaction_type: str,
    categories: Sequence[ExistingCategory],
) -> str | None:
    for path in paths:
        resolution = resolve_category(
            SourceCategoryPath(path=path, category_type=transaction_type),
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
) -> dict:
    proposal_key = category_proposal_key(transaction_type, path)
    return {
        "source_value": description,
        "entity_id": None,
        "entity_name": path[-1],
        "path": list(path),
        "resolution": "create",
        "confidence": confidence,
        "category_type": transaction_type,
        "proposal_key": proposal_key,
        "matched_via": matched_via,
        "evidence": {"description_signature": signature},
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


def _normalized_category_path(value: object) -> tuple[str, ...]:
    if not isinstance(value, dict) or not isinstance(value.get("path"), list):
        return ()
    return tuple(
        normalized
        for item in value["path"]
        if (normalized := unicodedata.normalize("NFKC", str(item)).strip())
    )


def _canonical_category_path(path: Sequence[str]) -> tuple[str, ...]:
    return tuple(" ".join(item.casefold().split()) for item in path)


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
    known_parent_paths = {
        (
            category.category_type.casefold(),
            _canonical_category_path(_category_path(category, categories_by_id)),
        )
        for category in categories
        if category.category_id in parent_ids
    }
    source_paths = {
        (
            str(row.normalized_data.get("transaction_type") or "").casefold(),
            _canonical_category_path(
                _normalized_category_path(row.normalized_data.get("category"))
            ),
        )
        for row in rows
    }
    source_parent_paths = {
        (transaction_type, path[:depth])
        for transaction_type, path in source_paths
        for depth in range(1, len(path))
    }

    def incomplete_source_parent(row: CsvImportRow) -> tuple[str, ...]:
        category = row.normalized_data.get("category")
        path = _normalized_category_path(category)
        if not path or not isinstance(category, dict):
            return ()
        transaction_type = str(row.normalized_data.get("transaction_type") or "")
        canonical_path = _canonical_category_path(path)
        category_id = str(category.get("id") or "")
        if (
            (transaction_type.casefold(), canonical_path) in source_parent_paths
            or (transaction_type.casefold(), canonical_path) in known_parent_paths
            or category_id in parent_ids
        ):
            return path
        return ()

    candidates = [
        row
        for row in rows
        if row.decision != "exclude"
        and row.normalized_data.get("transaction_type") in {"expense", "income"}
        and (
            not isinstance(row.normalized_data.get("category"), dict)
            or incomplete_source_parent(row)
        )
        and _row_signals(row)
    ]
    output_by_id = {row.id: row for row in rows}
    matches_by_target: dict[str, dict] = {}
    complete_source_categories: dict[
        tuple[str, str],
        dict[tuple[str, ...], dict[str, dict]],
    ] = defaultdict(lambda: defaultdict(dict))
    for row in rows:
        if row.decision == "exclude" or incomplete_source_parent(row):
            continue
        category = row.normalized_data.get("category")
        path = _normalized_category_path(category)
        signature = " ".join(_row_signals(row))
        transaction_type = str(row.normalized_data.get("transaction_type") or "")
        if not path or not signature or not isinstance(category, dict):
            continue
        target_key = str(
            category.get("id") or category.get("proposal_key") or "/".join(path)
        )
        canonical_path = _canonical_category_path(path)
        complete_source_categories[(signature, transaction_type)][canonical_path][
            target_key
        ] = dict(category)
    history_rows = 0
    semantic_rows = 0
    source_consensus_rows = 0

    for row in candidates:
        data = dict(row.normalized_data)
        description = str(data.get("description") or "").strip()
        signals = _row_signals(row)
        signature = " ".join(signals)
        transaction_type = str(data.get("transaction_type") or "")
        source_parent = incomplete_source_parent(row)
        match: dict | None = None

        canonical_source_parent = _canonical_category_path(source_parent)
        consensus_paths = {
            path: targets
            for path, targets in complete_source_categories.get(
                (signature, transaction_type), {}
            ).items()
            if not source_parent
            or path[: len(canonical_source_parent)] == canonical_source_parent
        }
        if len(consensus_paths) == 1 and all(
            len(targets) == 1 for targets in consensus_paths.values()
        ):
            consensus_targets = next(iter(consensus_paths.values()))
            data["category"] = dict(next(iter(consensus_targets.values())))
            output_by_id[row.id] = replace(row, normalized_data=data)
            source_consensus_rows += 1
            continue

        history_choice = _history_category_choice(
            row,
            signals=signals,
            transactions=transactions,
            categories_by_id=categories_by_id,
            leaf_ids=leaf_ids,
        )
        if history_choice is not None and source_parent:
            history_path = _category_path(
                categories_by_id[history_choice.category_id],
                categories_by_id,
            )
            if _canonical_category_path(history_path)[: len(source_parent)] != (
                canonical_source_parent
            ):
                history_choice = None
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
            rule = _semantic_rule(signals, transaction_type)
            rule_paths = rule.paths if rule is not None else ()
            if rule is not None and source_parent:
                # A source parent constrains matches to canonical nodes that
                # extend it; otherwise the row keeps its source category.
                rule_paths = tuple(
                    path
                    for path in rule_paths
                    if _canonical_category_path(path)[
                        : len(canonical_source_parent)
                    ]
                    == canonical_source_parent
                )
            if rule is not None and rule_paths:
                category_id = _resolve_rule_category(
                    rule_paths,
                    transaction_type=rule.transaction_type,
                    categories=categories,
                )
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
                        rule_paths,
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
                    )
                semantic_rows += 1

        if match is None:
            if source_parent:
                issue_code = "source_parent_category_requires_leaf"
                category = data.get("category")
                if isinstance(category, dict):
                    unresolved_category = dict(category)
                    unresolved_category.pop("id", None)
                    unresolved_category.pop("proposal_key", None)
                    data["category"] = unresolved_category
                issues = (
                    *(
                        issue
                        for issue in row.issues
                        if not isinstance(issue, dict)
                        or issue.get("code") != issue_code
                    ),
                    {
                        "code": issue_code,
                        "message": (
                            f"Choose a leaf category under "
                            f"{' / '.join(source_parent)} before importing this row."
                        ),
                        "field": "category",
                    },
                )
                output_by_id[row.id] = replace(
                    row,
                    decision="pending",
                    normalized_data=data,
                    issues=issues,
                )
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
            "source_consensus_matches": source_consensus_rows,
            "thresholds": {
                "history_similarity": _HISTORY_SIMILARITY_THRESHOLD,
                "history_top_share": _HISTORY_TOP_SHARE,
                "history_margin": _HISTORY_MARGIN,
            },
        },
    )


__all__ = [
    "DeterministicEntityInferenceResult",
    "infer_deterministic_ledger_entities",
    "normalize_description_signature",
]
