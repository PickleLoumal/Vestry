"""Canonical evidence extraction for quantities supplied in the user query."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping

from vestry.attribution.contracts import (
    CanonicalQuantity,
    EvidenceDraft,
    QuantitySemanticRole,
)
from vestry.attribution.financial_evidence import format_currency as _format_currency
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)

_CURRENCY_UNITS = frozenset(
    {"HKD", "USD", "CNY", "EUR", "GBP", "JPY", "INR", "SGD", "TWD", "AUD", "CAD"}
)
_DURATION_UNITS = frozenset({"day", "week", "month", "year"})
_MONEY_CONTEXT_RE = re.compile(
    r"(?:预算|支出|花费|消费|开销|费用|金额|价格|收入|工资|成本|超支|结余|"
    r"房租|租金|租赁|实付|应付|付款|支付|缴费|酒店|住宿|房东|"
    r"budget|spend(?:ing)?|expense|cost|price|income|salary|"
    r"rent|payment|pay(?:ment|able|ing)?|hotel|lodging|accommodation|"
    r"over[\s-]?budget|remaining)",
    re.IGNORECASE,
)
_CLAUSE_BOUNDARY_RE = re.compile(r"[,，。;；!?！？\n]")  # noqa: RUF001
_COUNT_OR_ORDINAL_PREFIX_RE = re.compile(r"(?:第|排名第)\s*$")
_COUNT_CLASSIFIER_SUFFIX_RE = re.compile(
    r"^\s*(?:笔|类|项|个|次|种|名|位|条|家|张|份|期|单|人|账户|分类)"
)
_RATE_OR_RANK_CONTEXT_RE = re.compile(
    r"(?:增长|下降|增加|减少|提升|降低|增幅|降幅|同比|环比|排名)\s*$"
)
_POLICY_THRESHOLD_TOKEN = (
    r"(?:目标|红线|阈值|至少|至多|最低|最高|不低于|不超过|上限|下限|"
    r"\btarget\b|\bgoal\b|\bthreshold\b|\bred[\s-]?line\b|"
    r"\bat\s+least\b|\bat\s+most\b|\bminimum\b|\bmaximum\b|"
    r"\bno\s+(?:less|more)\s+than\b|\bnot\s+(?:less|more)\s+than\b|"
    r"\bfloor\b|\bceiling\b|\bcap\b)"
)
_POLICY_THRESHOLD_RE = re.compile(_POLICY_THRESHOLD_TOKEN, re.IGNORECASE)
_POLICY_INTENT_RE = re.compile(
    rf"(?:{_POLICY_THRESHOLD_TOKEN}|请|需要|希望|计划|打算|应当|应该|务必|"
    r"\bmust\b|\bshould\b|\bneed(?:s)?\b|\bwant(?:s)?\b|"
    r"\bplan(?:s)?\b|\baim(?:s)?\b)",
    re.IGNORECASE,
)
_OBSERVATION_BINDING_RE = re.compile(
    r"(?:当前|目前|现在|现有|实际|原来|原本|基准|基线|起点|从|"
    r"\bcurrent\b|\bactual\b|\bexisting\b|\bpresent\b|"
    r"\bbaseline\b|\bfrom\b)",
    re.IGNORECASE,
)
_DIRECTIONAL_TARGET_PREFIX_RE = re.compile(
    r"(?:"
    r"(?:降(?:低)?|减(?:少)?|压(?:低)?|削减|提高|提升|增加|控制|"
    r"调整|设定?|改|变)\s*(?:到|至|为|在)"
    r"|\b(?:reduce|lower|cut|decrease|raise|increase|lift|bring|set|limit)\b"
    r"[^,\uFF0C\u3002;\uFF1B!?\uFF01\uFF1F\n]{0,96}\b(?:to|at)\b"
    r")\s*$",
    re.IGNORECASE,
)
_POSTFIX_THRESHOLD_RE = re.compile(
    rf"^\s*(?P<binding>[^,，。;；!?！？\n\d]{{0,48}}?){_POLICY_THRESHOLD_TOKEN}",  # noqa: RUF001
    re.IGNORECASE,
)
_POSTFIX_OBSERVATION_RELATION_RE = re.compile(
    r"(?:低于|高于|少于|多于|相比|距离|尚未|未达|达到|超过|"
    r"\bbelow\b|\babove\b|\bunder\b|\bover\b|\bversus\b|\bvs\.?\b|"
    r"\bcompared\b|\bshort\s+of\b|\breach(?:ed|es|ing)?\b)",
    re.IGNORECASE,
)


def text_quantity_evidence(
    text: str,
    *,
    input_kind: str,
    source_title: str,
    locator_prefix: str,
    reporting_currency: str | None = None,
    reporting_ledger_id: str | None = None,
    infer_untyped_money: bool = False,
) -> tuple[EvidenceDraft, ...]:
    """Extract immutable user-owned quantities from one authoritative text source."""

    normalized_reporting_currency = _normalize_reporting_currency(reporting_currency)
    normalized_reporting_ledger_id = _normalize_reporting_ledger_id(reporting_ledger_id)
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    revision = f"sha256:{content_hash}"
    drafts: list[EvidenceDraft] = []
    for quantity in parse_visible_quantities(text):
        unit = normalize_visible_unit(quantity.unit)
        inferred_currency = (
            unit is None
            and infer_untyped_money
            and normalized_reporting_currency is not None
            and normalized_reporting_ledger_id is not None
            and _quantity_has_money_context(
                text,
                start=quantity.start,
                end=quantity.end,
            )
        )
        if inferred_currency:
            unit = normalized_reporting_currency
        quantity_start_byte = len(text[: quantity.start].encode("utf-8"))
        quantity_end_byte = len(text[: quantity.end].encode("utf-8"))
        threshold_source = _policy_threshold_source(
            text,
            start=quantity.start,
            end=quantity.end,
        )
        semantic_role: QuantitySemanticRole = (
            "policy_threshold" if threshold_source is not None else "observation"
        )
        if threshold_source is None:
            source_quote = quantity.surface
            source_start_byte = quantity_start_byte
            source_end_byte = quantity_end_byte
        else:
            source_start, source_end, source_quote = threshold_source
            source_start_byte = len(text[:source_start].encode("utf-8"))
            source_end_byte = len(text[:source_end].encode("utf-8"))
        scope_metadata = _user_financial_scope_metadata(
            input_kind=input_kind,
            unit=unit,
            reporting_currency=normalized_reporting_currency,
            reporting_ledger_id=normalized_reporting_ledger_id,
        )
        drafts.append(
            EvidenceDraft(
                source="user",
                kind="fact",
                label=(
                    _user_quantity_label(unit)
                    if input_kind == "user_query"
                    else _document_quantity_label(unit, source_title=source_title)
                ),
                display_value=(
                    _format_currency(quantity.decimal_value, unit)
                    if inferred_currency
                    else quantity.surface
                ),
                quantity=_canonical_user_quantity(
                    value=quantity.decimal_value,
                    unit=unit,
                    semantic_role=semantic_role,
                ),
                source_revision=revision,
                locator=(f"{locator_prefix}/{quantity_start_byte}:{quantity_end_byte}"),
                confidence=1.0,
                metadata={
                    "input_kind": input_kind,
                    "source_title": source_title,
                    "source_content_hash": content_hash,
                    "source_text_hash": content_hash,
                    "source_text_locator": (
                        f"{locator_prefix.removesuffix('/bytes')}/text"
                    ),
                    "source_quote": source_quote,
                    "source_start_byte": source_start_byte,
                    "source_end_byte": source_end_byte,
                    **(
                        {"semantic_classifier": "policy-threshold-v2"}
                        if semantic_role == "policy_threshold"
                        else {}
                    ),
                    **scope_metadata,
                    **(
                        {
                            "unit_inference_source": "ledger_reporting_currency",
                            "inferred_currency": unit,
                            "reporting_ledger_id": normalized_reporting_ledger_id,
                        }
                        if inferred_currency
                        else {}
                    ),
                },
            )
        )
    return tuple(drafts)


def user_quantity_evidence(
    query: str,
    *,
    reporting_currency: str | None = None,
    reporting_ledger_id: str | None = None,
) -> tuple[EvidenceDraft, ...]:
    """Extract one immutable evidence item per quantity in the current query."""

    return text_quantity_evidence(
        query,
        input_kind="user_query",
        source_title="User query",
        locator_prefix="/user-query/bytes",
        reporting_currency=reporting_currency,
        reporting_ledger_id=reporting_ledger_id,
        infer_untyped_money=True,
    )


def user_query_source_payload(query: str) -> dict[str, object]:
    """Build the canonical source payload shared by capture and replay.

    Quantity locators address exact UTF-8 byte slices while the complete query
    remains available for validating the wider text span used by thresholds.
    """

    return text_quantity_source_payload(
        query,
        kind="user_query",
        container_path=("user-query",),
    )


def text_quantity_source_payload(
    text: str,
    *,
    kind: str,
    container_path: tuple[str, ...],
    container_metadata: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Build the one canonical payload shape addressed by text quantity locators."""

    if not container_path:
        raise ValueError("text quantity source container_path cannot be empty")
    encoded = text.encode("utf-8")
    byte_slices: dict[str, str] = {}
    for quantity in parse_visible_quantities(text):
        start = len(text[: quantity.start].encode("utf-8"))
        end = len(text[: quantity.end].encode("utf-8"))
        byte_slices[f"{start}:{end}"] = encoded[start:end].decode("utf-8")
    container: dict[str, object] = {
        **dict(container_metadata or {}),
        "text": text,
        "text_sha256": hashlib.sha256(encoded).hexdigest(),
        "bytes": byte_slices,
    }
    nested: dict[str, object] = container
    for segment in reversed(container_path):
        nested = {segment: nested}
    return {"schema_version": 1, "kind": kind, **nested}


def query_requires_reporting_currency(query: str) -> bool:
    """Return whether a user quantity needs the ledger's currency contract."""

    return any(
        quantity.unit is None
        and _quantity_has_money_context(
            query,
            start=quantity.start,
            end=quantity.end,
        )
        for quantity in parse_visible_quantities(query)
    )


def _normalize_reporting_currency(currency: str | None) -> str | None:
    if currency is None:
        return None
    normalized = currency.strip().upper()
    if re.fullmatch(r"[A-Z]{3}", normalized) is None:
        raise ValueError("reporting_currency must be a three-letter ISO code")
    return normalized


def _normalize_reporting_ledger_id(ledger_id: str | None) -> str | None:
    if ledger_id is None:
        return None
    return ledger_id.strip() or None


def _quantity_has_money_context(text: str, *, start: int, end: int) -> bool:
    left = 0
    for boundary in _CLAUSE_BOUNDARY_RE.finditer(text, 0, start):
        left = boundary.end()
    boundary = _CLAUSE_BOUNDARY_RE.search(text, end)
    right = boundary.start() if boundary is not None else len(text)
    left_context = text[left:start]
    right_context = text[end:right]
    if _COUNT_OR_ORDINAL_PREFIX_RE.search(left_context):
        return False
    if _COUNT_CLASSIFIER_SUFFIX_RE.search(right_context):
        return False
    if _RATE_OR_RANK_CONTEXT_RE.search(left_context):
        return False
    return _MONEY_CONTEXT_RE.search(text[left:right]) is not None


def _policy_threshold_source(
    text: str,
    *,
    start: int,
    end: int,
) -> tuple[int, int, str] | None:
    """Return the local source span that normatively binds one quantity."""

    left = 0
    for boundary in _CLAUSE_BOUNDARY_RE.finditer(text, 0, start):
        left = boundary.end()
    boundary = _CLAUSE_BOUNDARY_RE.search(text, end)
    right = boundary.start() if boundary is not None else len(text)
    left_context = text[left:start]
    right_context = text[end:right]

    directional = _DIRECTIONAL_TARGET_PREFIX_RE.search(left_context)
    if directional is not None and _POLICY_INTENT_RE.search(left_context) is not None:
        return _trimmed_source_span(
            text,
            start=left + directional.start(),
            end=end,
        )

    markers = tuple(_POLICY_THRESHOLD_RE.finditer(left_context))
    if markers:
        marker = markers[-1]
        binding_context = left_context[marker.end() :]
        if (
            len(binding_context) <= 96
            and re.search(r"\d", binding_context) is None
            and _OBSERVATION_BINDING_RE.search(binding_context) is None
        ):
            return _trimmed_source_span(
                text,
                start=left + marker.start(),
                end=end,
            )

    observation_markers = tuple(_OBSERVATION_BINDING_RE.finditer(left_context))
    observation_binds_quantity = bool(
        observation_markers
        and re.search(r"\d", left_context[observation_markers[-1].end() :]) is None
    )
    postfix = _POSTFIX_THRESHOLD_RE.search(right_context)
    if (
        postfix is not None
        and not observation_binds_quantity
        and _OBSERVATION_BINDING_RE.search(postfix.group("binding")) is None
        and _POSTFIX_OBSERVATION_RELATION_RE.search(postfix.group("binding")) is None
    ):
        return _trimmed_source_span(
            text,
            start=start,
            end=end + postfix.end(),
        )
    return None


def _trimmed_source_span(
    text: str,
    *,
    start: int,
    end: int,
) -> tuple[int, int, str] | None:
    raw = text[start:end]
    leading = len(raw) - len(raw.lstrip())
    trailing = len(raw) - len(raw.rstrip())
    source_start = start + leading
    source_end = end - trailing
    if source_start >= source_end:
        return None
    return source_start, source_end, text[source_start:source_end]


def _is_currency_unit(unit: str | None) -> bool:
    return unit in _CURRENCY_UNITS or (
        unit is not None and re.fullmatch(r"[A-Z]{3}", unit) is not None
    )


def _user_financial_scope_metadata(
    *,
    input_kind: str,
    unit: str | None,
    reporting_currency: str | None,
    reporting_ledger_id: str | None,
) -> dict[str, object]:
    """Bind current-query money to its selected ledger without inventing a period."""

    if (
        input_kind != "user_query"
        or not _is_currency_unit(unit)
        or reporting_ledger_id is None
    ):
        return {}
    scope_payload: dict[str, object] = {
        "scope_kind": "user_input",
        "ledger_id": reporting_ledger_id,
        "entity_scope": f"ledger:{reporting_ledger_id}",
        "input_currency": unit,
    }
    if reporting_currency is not None:
        scope_payload["reporting_currency"] = reporting_currency
    scope = scope_payload_with_fingerprint(scope_payload)
    return {
        "scope_kind": "user_input",
        "scope_payload": canonical_scope_payload(scope),
        "scope_fingerprint": scope["scope_fingerprint"],
        "ledger_id": reporting_ledger_id,
    }


def _canonical_user_quantity(
    *,
    value,
    unit: str | None,
    semantic_role: QuantitySemanticRole,
) -> CanonicalQuantity:
    if _is_currency_unit(unit):
        assert unit is not None
        return CanonicalQuantity(
            decimal_value=value,
            dimension="currency",
            canonical_unit=unit,
            currency=unit,
            semantic_role=semantic_role,
        )
    if unit == "percent":
        return CanonicalQuantity(
            decimal_value=value,
            dimension="percentage",
            canonical_unit="percent",
            semantic_role=semantic_role,
        )
    if unit in _DURATION_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="duration",
            canonical_unit=unit,
            semantic_role=semantic_role,
        )
    return CanonicalQuantity(
        decimal_value=value,
        dimension="scalar",
        canonical_unit=unit or "scalar",
        semantic_role=semantic_role,
    )


def _user_quantity_label(unit: str | None) -> str:
    if _is_currency_unit(unit):
        return "User-provided amount"
    if unit == "percent":
        return "User-provided percentage"
    if unit in _DURATION_UNITS:
        return "User-provided duration"
    return "User-provided quantity"


def _document_quantity_label(unit: str | None, *, source_title: str) -> str:
    if _is_currency_unit(unit):
        kind = "amount"
    elif unit == "percent":
        kind = "percentage"
    elif unit in _DURATION_UNITS:
        kind = "duration"
    else:
        kind = "quantity"
    return f"{source_title} {kind}"


__all__ = [
    "query_requires_reporting_currency",
    "text_quantity_evidence",
    "text_quantity_source_payload",
    "user_quantity_evidence",
    "user_query_source_payload",
]
