"""Exact visible-quantity parsing for attribution leak detection."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from vestry.ledger.currencies import supported_currency_codes

if TYPE_CHECKING:
    from vestry.attribution.contracts import EvidenceItem

_CURRENCY = (
    r"HKD|USD|CNY|RMB|EUR|GBP|JPY|INR|SGD|TWD|AUD|CAD|HK\$|US\$|"
    rf"(?-i:{'|'.join(sorted(supported_currency_codes()))})(?![A-Za-z])|"
    r"[$¥€£₹]|港元|港幣|港币|人民币|人民幣|"
    r"美元|美金|日元|日圓"
)
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MAGNITUDE = r"(?:[kKmM](?![A-Za-z])|万|萬)"
_SUFFIX = (
    r"percentage points?(?![A-Za-z])|pp(?![A-Za-z])|"
    r"个百分点|個百分點|百分点|百分點|%|(?:months?|years?|days?|weeks?|"
    r"transactions?|records?|items?|entry|entries|"
    r"payments?|invoices?|charges?|orders?|accounts?)(?![A-Za-z])|"
    r"个月|個月|年|天|周|週|笔|筆|项|項|个|個|次|条|條|户|戶|张|張|期"
)
_VISIBLE_QUANTITY_RE = re.compile(
    # Chinese financial prose commonly joins the label and number without a
    # space (for example, ``预算16000``). Block ASCII identifier fragments,
    # while allowing an adjacent CJK label.
    rf"(?<![A-Za-z0-9_.])(?P<currency>(?:{_CURRENCY}))?\s*"
    rf"(?P<sign>[+−-])?(?P<number>{_NUMBER})\s*"  # noqa: RUF001
    rf"(?P<magnitude>(?:{_MAGNITUDE}))?\s*"
    rf"(?:(?P<suffix>(?:{_SUFFIX}))"
    rf"|(?P<currency_after>(?:{_CURRENCY})(?![A-Za-z])))?",
    re.IGNORECASE,
)
_MONTH_NAME = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_MONTH_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_CALENDAR_TOKEN_RE = re.compile(
    rf"(?<!\d)(?:"
    rf"{_MONTH_NAME}\s+{_MONTH_DAY}\s*"
    rf"(?:to|through|until|[-\u2013\u2014])\s*"
    rf"(?:{_MONTH_NAME}\s+)?{_MONTH_DAY},?\s+(?:19|20)\d{{2}}"
    rf"|\d{{4}}[/\u2010\u2011-](?:0?[1-9]|1[0-2])"
    rf"(?:[/\u2010\u2011-](?:0?[1-9]|[12]\d|3[01]))?"
    rf"|(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?:/\d{{2,4}})?"
    rf"|(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12]\d|3[01])"
    rf"(?!\s*(?:{_CURRENCY}|{_SUFFIX}|元|圓))"
    rf"|{_MONTH_NAME}\s+(?:{_MONTH_DAY}"
    rf",?\s+)?(?:19|20)\d{{2}}"
    rf"|(?:19|20)\d{{2}}\s+{_MONTH_NAME}"
    rf"|(?:19|20)\d{{2}}\s*[- ]?\s*Q[1-4]"
    rf"|Q[1-4]\s+(?:19|20)\d{{2}}"
    rf"|(?:first|second|third|fourth|1st|2nd|3rd|4th)"
    rf"\s+quarter(?:\s+of)?\s+(?:19|20)\d{{2}}"
    rf"|FY\s*(?:19|20)\d{{2}}"
    rf"|fiscal\s+year\s+(?:19|20)\d{{2}}"
    rf"|{_MONTH_DAY}\s+of\s+(?:each|every|the)\s+month"
    rf"|(?:19|20)\d{{2}}\s*年"
    rf"(?:\s*(?:1[0-2]|0?[1-9])\s*月"
    rf"(?:\s*(?:0?[1-9]|[12]\d|3[01])\s*[日号號])?)?"
    rf")(?!\d)",
    re.IGNORECASE,
)
_CJK_CALENDAR_TOKEN_RE = re.compile(
    r"(?<!\d)(?:"
    r"(?:19|20)\d{2}\s*年\s*(?:第?\s*[一二三四1-4]\s*季度)?"
    r"|(?:19|20)\d{2}\s*年?\s*Q[1-4]"
    r"|Q[1-4]\s*(?:季度)?"
    r"|第?\s*[一二三四1-4]\s*季度"
    r"|(?:1[0-2]|0?[1-9])-(?:0?[1-9]|[12]\d|3[01])\s*(?:至|到|→)\s*"
    r"(?:1[0-2]|0?[1-9])-(?:0?[1-9]|[12]\d|3[01])(?=\s*(?:期间|期間|账期|賬期))"
    r"|每月\s*(?:0?[1-9]|[12]\d|3[01])"
    r"(?:\s*(?:至|到|、|和|及|[-\u2013\u2014])\s*"
    r"(?:0?[1-9]|[12]\d|3[01]))*\s*[日号號](?!元|圓)"
    r"|(?:1[0-2]|0?[1-9])\s*月\s*(?:0?[1-9]|[12]\d|3[01])"
    r"(?:\s*/\s*(?:0?[1-9]|[12]\d|3[01]))+\s*[日号號](?!元|圓)"
    r"|(?:(?:19|20)\d{2}\s*年\s*)?(?:1[0-2]|0?[1-9])\s*"
    r"(?:月?\s*(?:至|到|、|和|及|[-\u2013\u2014])\s*(?:1[0-2]|0?[1-9])\s*)*月(?!个|個)"
    r"(?:\s*(?:0?[1-9]|[12]\d|3[01])\s*"
    r"(?:[日号號])?"
    r"(?:\s*(?:至|到|[-\u2013\u2014])\s*"
    r"(?:(?:1[0-2]|0?[1-9])\s*月\s*)?"
    r"(?:0?[1-9]|[12]\d|3[01])\s*[日号號]?)?"
    r")?"
    r")(?!\d)",
    re.IGNORECASE,
)
_CLOCK = r"(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?"
_COMPACT_DATE = r"(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
# Export titles use parenthesized compact calendar ranges. A lone eight-digit
# number remains a quantity; don't exempt arbitrary quoted text or amounts.
_EXPORT_DATE_RANGE_RE = re.compile(
    rf"[\uFF08(]{_COMPACT_DATE}[-_]{_COMPACT_DATE}[\uFF09)]"
)
_UUID_TOKEN_RE = re.compile(
    r"(?<![\w-])[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?![\w-])"
)
_ORDINAL_TOKEN_RE = re.compile(
    r"第\s*\d+(?:\s*(?:至|到|、|和|及|[-\u2013\u2014])\s*\d+)*"
    r"|(?:方案|组合|步驟|步骤|档位?|檔位?|(?:option|scenario|step|tier)\s+)\s*\d+(?![\d.])"
    rf"(?!\s*(?:{_CURRENCY}|{_SUFFIX}))",
    re.IGNORECASE,
)
_LINE_ORDINAL_TOKEN_RE = re.compile(
    r"^[ \t]*\d+\s*[·:\uFF1A](?=\s*[^\d\s])"
    rf"|^[ \t]*[\uFF08(]\d+[\uFF09)](?=\s*\S)"
    rf"(?!\s*(?:{_CURRENCY}|{_SUFFIX}))",
    re.MULTILINE | re.IGNORECASE,
)
_CLOCK_TOKEN_RE = re.compile(
    rf"(?<![\d:])(?:\d{{4}}-\d{{2}}-\d{{2}}[ T]{_CLOCK}"
    rf"|{_CLOCK}\s*(?:至|到|[-\u2013\u2014])\s*{_CLOCK})(?![\d:])"
)
_CARD_LAST4_TOKEN_RE = re.compile(
    r"(?:尾号|末四位|last\s*4|ending(?:\s+in)?|[•·*]{2,})"
    r"\s*[:\uFF1A#-]?\s*\d{4}(?!\d)"
    r"|(?:银行卡|储蓄卡|信用卡|(?:debit|credit)\s+card)"
    r"\s*[\uFF08(]\s*\d{4}\s*[\uFF09)]",
    re.IGNORECASE,
)
_UNIT_ALIASES = {
    "scalar": "1",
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


@dataclass(frozen=True, slots=True)
class ParsedVisibleQuantity:
    surface: str
    decimal_value: Decimal
    unit: str | None
    start: int
    end: int
    scale: Decimal = Decimal("1")
    granularity: Decimal = Decimal("1")


_ADJACENT_UNIT_RE = re.compile(
    rf"^[ \t]*(?P<unit>(?:(?:{_CURRENCY})(?![A-Za-z])"
    rf"|(?:{_SUFFIX}|月)(?![A-Za-z\u3400-\u9fff])))?"
    rf"(?:[ \t]*/[ \t]*(?P<per_unit>(?:{_CURRENCY}|{_SUFFIX}|月)(?![A-Za-z])))?",
    re.IGNORECASE,
)
_PREFIX_CURRENCY_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?P<currency>{_CURRENCY})[ \t]*$", re.IGNORECASE
)
_MASKED_ENTITY_NAME_RE = re.compile(
    r"(?P<name>.+) \((?:(?P<network>[a-z]+) )?…(?P<last4>[0-9]{4})\)"
)
_IDENTIFIER_MASK = r"(?:…|\.{3}|[•·]|[•·*]{2,})"


def parse_currency_prefix(text: str) -> tuple[str | None, int]:
    """Read an explicit currency immediately before an attributed value."""
    match = _PREFIX_CURRENCY_RE.search(text)
    if match is None:
        return None, len(text)
    return normalize_visible_unit(match["currency"]), match.start()


def parse_adjacent_quantity_unit(text: str) -> tuple[str | None, str | None, int]:
    """Read only an explicit unit immediately following a value annotation."""

    match = _ADJACENT_UNIT_RE.match(text)
    if match is None or not (match["unit"] or match["per_unit"]):
        return None, None, 0
    return (
        normalize_visible_unit(match["unit"]),
        normalize_visible_unit(match["per_unit"]),
        match.end(),
    )


def source_entity_names(items: Iterable[EvidenceItem]) -> tuple[str, ...]:
    """Use source identities, not brand patterns, to recognize digits in names."""
    names: set[str] = set()
    for item in items:
        literal = item.literal
        if (
            literal is not None
            and literal.datatype == "string"
            and (
                literal.semantic_key.field_id == "name"
                or literal.semantic_key.field_id.endswith("_name")
            )
        ):
            name = literal.lexical_value
            if any(char.isdigit() for char in name) and any(
                char.isalpha() for char in name
            ):
                names.add(name)
                # A Latin product label can precede a CJK record descriptor.
                # Recognize that source-owned token sequence, not a brand list.
                prefix = re.match(
                    r"[A-Za-z][A-Za-z0-9 ._-]*[0-9](?=\s*[^\x00-\x7f])", name
                )
                if prefix:
                    names.add(prefix[0].rstrip())
        for key in ("name", "account_name", "merchant_name", "category_name"):
            value = item.metadata.get(key)
            if (
                isinstance(value, str)
                and any(char.isdigit() for char in value)
                and any(char.isalpha() for char in value)
            ):
                names.add(value)
        account_name = item.metadata.get("account_name")
        last4 = item.metadata.get("card_last4")
        if (
            isinstance(account_name, str)
            and account_name.strip()
            and isinstance(last4, str)
            and re.fullmatch(r"[0-9]{4}", last4)
        ):
            names.add(f"{account_name.strip()} (…{last4})")
            network = item.metadata.get("card_network")
            if isinstance(network, str):
                network = network.strip().lower()
                if network != "generic" and re.fullmatch(r"[a-z]+", network):
                    names.add(f"{account_name.strip()} ({network} …{last4})")
    return tuple(sorted(names))


def source_entity_spans(
    text: str, entity_names: tuple[str, ...]
) -> tuple[tuple[int, int], ...]:
    """Locate known names, including source-backed account identifiers."""
    spans: list[tuple[int, int]] = []
    for name in entity_names:
        masked = _MASKED_ENTITY_NAME_RE.fullmatch(name)
        if masked is None:
            pattern = re.escape(name)
        else:
            prefix = re.escape(masked["name"])
            suffix = masked["last4"]
            identifier = rf"(?:{_IDENTIFIER_MASK}[ \t]*)?{suffix}"
            if network := masked["network"]:
                identifier = (
                    rf"(?i:{re.escape(network)})[ \t]+"
                    rf"(?:{_IDENTIFIER_MASK}[ \t]*)?{suffix}"
                )
            pattern = (
                rf"(?<![A-Za-z0-9_]){prefix}[ \t]*"
                rf"(?:\({identifier}\)|\uFF08{identifier}\uFF09)"
            )
        spans.extend(
            (match.start(), match.end()) for match in re.finditer(pattern, text)
        )
    return tuple(spans)


def cited_literal_integer_spans(
    text: str, literal_texts: Iterable[str]
) -> tuple[tuple[int, int], ...]:
    """Locate integer characters in an explicitly cited exact source field.

    This is lexical coverage, not quantity evidence. Units, signs, decimals,
    scales and arithmetic stay under the normal financial quantity rules.
    Callers supply only literals bound to this same claim.
    """
    literal_spans = tuple(
        (match.start(), match.end())
        for literal in set(literal_texts)
        if literal
        for match in re.finditer(re.escape(literal), text)
    )
    if not literal_spans:
        return ()
    return tuple(
        (quantity.start, quantity.end)
        for quantity in parse_visible_quantities(text)
        if quantity.unit is None
        and re.fullmatch(r"[0-9]+", quantity.surface)
        and not text[: quantity.start]
        .rstrip()
        .endswith(("+", "-", "*", "/", "=", "\u00d7", "\u00f7", "^", "\u2212"))
        and not text[quantity.end :]
        .lstrip()
        .startswith(("+", "-", "*", "/", "=", "\u00d7", "\u00f7", "^", "\u2212"))
        and any(
            left <= quantity.start and quantity.end <= right
            for left, right in literal_spans
        )
    )


def parse_visible_quantities(
    text: str,
    *,
    entity_names: tuple[str, ...] = (),
    in_code: bool = False,
    at_line_start: bool = True,
) -> tuple[ParsedVisibleQuantity, ...]:
    quantities: list[ParsedVisibleQuantity] = []
    non_quantity_spans = tuple(
        (match.start(), match.end())
        for pattern in (
            _CALENDAR_TOKEN_RE,
            _CJK_CALENDAR_TOKEN_RE,
            _CLOCK_TOKEN_RE,
            _CARD_LAST4_TOKEN_RE,
            _ORDINAL_TOKEN_RE,
            _LINE_ORDINAL_TOKEN_RE,
            _UUID_TOKEN_RE,
            _EXPORT_DATE_RANGE_RE,
        )
        for match in pattern.finditer(text)
        if pattern is not _LINE_ORDINAL_TOKEN_RE or at_line_start or match.start() > 0
    )
    entity_spans = source_entity_spans(text, entity_names)
    for match in _VISIBLE_QUANTITY_RE.finditer(text):
        if any(
            match.start() < protected_end and match.end() > protected_start
            for protected_start, protected_end in non_quantity_spans
        ):
            continue
        surface = match.group(0).strip()
        if not surface:
            continue
        start = match.start() + len(match.group(0)) - len(match.group(0).lstrip())
        end = match.end() - len(match.group(0)) + len(match.group(0).rstrip())
        if any(left <= start and end <= right for left, right in entity_spans):
            continue
        # The left boundary already excludes ASCII identifier fragments. Apply
        # the same rule at the numeric core's right boundary, while retaining
        # recognized units/magnitudes such as 7USD, 7months and 7k.
        if not any(
            match.group(key)
            for key in ("currency", "currency_after", "suffix", "magnitude")
        ) and re.match(r"[A-Za-z0-9_]", text[match.end("number") :]):
            continue
        number_text = match.group("number").replace(",", "")
        try:
            value = Decimal(number_text)
        except InvalidOperation:
            continue
        if match.group("sign") in {"-", "−"}:  # noqa: RUF001
            value = -value
        magnitude = match.group("magnitude")
        scale = {
            "k": Decimal("1000"),
            "m": Decimal("1000000"),
            "万": Decimal("10000"),
            "萬": Decimal("10000"),
        }.get(magnitude.lower() if magnitude else "", Decimal("1"))
        value *= scale
        decimal_places = len(number_text.partition(".")[2])
        granularity = scale / (Decimal("10") ** decimal_places)
        # Financial prose writes the currency on either side of the amount
        # ("HKD 100.00" and "100.00 HKD" are both canonical notation).
        currency = match.group("currency") or match.group("currency_after")
        suffix = match.group("suffix")
        unit = currency.upper() if currency else suffix.lower() if suffix else None
        if in_code and unit is None:
            continue
        quantities.append(
            ParsedVisibleQuantity(
                surface=surface,
                decimal_value=value,
                unit=unit,
                start=start,
                end=end,
                scale=scale,
                granularity=granularity,
            )
        )
    return tuple(quantities)


def parse_count_value_label(
    text: str,
) -> tuple[ParsedVisibleQuantity, str, str] | None:
    """Parse one explicit count label, retaining its ordinal/classifier text.

    Bare-prose scanning intentionally excludes structural ordinals. A selected
    count identity may use that syntax, but never arbitrary surrounding prose.
    """
    ordinal = re.match(r"^[ \t]*第[ \t]*", text)
    offset = ordinal.end() if ordinal is not None else 0
    value_text = text[offset:]
    match = _VISIBLE_QUANTITY_RE.fullmatch(value_text)
    parsed = parse_visible_quantities(value_text)
    if match is None or len(parsed) != 1:
        return None
    quantity = parsed[0]
    if (
        normalize_visible_unit(quantity.unit) not in {None, "count"}
        or quantity.scale != 1
        or re.fullmatch(r"[0-9]+", match.group("number")) is None
        or quantity.decimal_value != quantity.decimal_value.to_integral_value()
    ):
        return None
    return (
        quantity,
        text[: offset + match.start("number")],
        text[offset + match.end("number") :],
    )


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


__all__ = [
    "ParsedVisibleQuantity",
    "cited_literal_integer_spans",
    "normalize_visible_unit",
    "parse_adjacent_quantity_unit",
    "parse_count_value_label",
    "parse_visible_quantities",
    "source_entity_names",
    "source_entity_spans",
]
