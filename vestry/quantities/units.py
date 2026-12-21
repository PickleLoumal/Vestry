"""Shared unit normalization and exact rounding for display."""

from decimal import Decimal, localcontext

_UNIT_ALIASES = {
    "scalar": "1",
    "倍": "ratio",
    "times": "ratio",
    "quarter": "quarter",
    "quarters": "quarter",
    "季": "quarter",
    "季度": "quarter",
    "%": "percent",
    "percent": "percent",
    "pct": "percent",
    "percentage": "percent",
    "pp": "percentage_point",
    "percentage_point": "percentage_point",
    "percentage_points": "percentage_point",
    "percentage point": "percentage_point",
    "percentage points": "percentage_point",
    "个百分点": "percentage_point",
    "個百分點": "percentage_point",
    "百分点": "percentage_point",
    "百分點": "percentage_point",
    "month": "month",
    "months": "month",
    "月": "month",
    "个月": "month",
    "個月": "month",
    "year": "year",
    "years": "year",
    "年": "year",
    "day": "day",
    "days": "day",
    "天": "day",
    "night": "night",
    "nights": "night",
    "晚": "night",
    "夜": "night",
    "week": "week",
    "weeks": "week",
    "周": "week",
    "週": "week",
    "hk$": "HKD",
    "港元": "HKD",
    "港幣": "HKD",
    "港币": "HKD",
    "us$": "USD",
    "美元": "USD",
    "美金": "USD",
    "rmb": "CNY",
    "人民币": "CNY",
    "人民幣": "CNY",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "日元": "JPY",
    "日圓": "JPY",
}
_ISO_CURRENCIES = frozenset(
    {"HKD", "USD", "CNY", "EUR", "GBP", "JPY", "INR", "SGD", "TWD", "AUD", "CAD"}
)
_COUNT_UNITS = frozenset(
    {
        "transaction",
        "transactions",
        "record",
        "records",
        "item",
        "items",
        "entry",
        "entries",
        "payment",
        "payments",
        "invoice",
        "invoices",
        "charge",
        "charges",
        "order",
        "orders",
        "account",
        "accounts",
        "笔",
        "筆",
        "项",
        "項",
        "个",
        "個",
        "次",
        "条",
        "條",
        "户",
        "戶",
        "张",
        "張",
        "期",
    }
)


def quantize_visible(value: Decimal, quantum: Decimal, *, rounding: str) -> Decimal:
    """Round for display without imposing ambient arithmetic precision on SQL values."""
    with localcontext() as context:
        # Include a possible carry digit; the source coefficient is unchanged.
        context.prec = max(1, value.adjusted() - quantum.as_tuple().exponent + 2)
        return value.quantize(quantum, rounding=rounding)


def normalize_visible_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    stripped = unit.strip()
    upper = stripped.upper()
    if upper in _ISO_CURRENCIES:
        return upper
    if stripped.lower() in _COUNT_UNITS:
        return "count"
    return _UNIT_ALIASES.get(stripped.lower(), stripped)
