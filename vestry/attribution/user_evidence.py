"""Canonical evidence extraction for quantities supplied in the user query."""

from __future__ import annotations

import hashlib
import re

from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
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
    r"budget|spend(?:ing)?|expense|cost|price|income|salary|"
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
        start_byte = len(text[: quantity.start].encode("utf-8"))
        end_byte = len(text[: quantity.end].encode("utf-8"))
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
                ),
                source_revision=revision,
                locator=f"{locator_prefix}/{start_byte}:{end_byte}",
                confidence=1.0,
                metadata={
                    "input_kind": input_kind,
                    "source_title": source_title,
                    "source_content_hash": content_hash,
                    "source_quote": quantity.surface,
                    "source_start_byte": start_byte,
                    "source_end_byte": end_byte,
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


def _format_currency(value, currency: str) -> str:
    return f"{currency} {value:,.2f}"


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


def _canonical_user_quantity(*, value, unit: str | None) -> CanonicalQuantity:
    if _is_currency_unit(unit):
        assert unit is not None
        return CanonicalQuantity(
            decimal_value=value,
            dimension="currency",
            canonical_unit=unit,
            currency=unit,
        )
    if unit == "percent":
        return CanonicalQuantity(
            decimal_value=value,
            dimension="percentage",
            canonical_unit="percent",
        )
    if unit in _DURATION_UNITS:
        return CanonicalQuantity(
            decimal_value=value,
            dimension="duration",
            canonical_unit=unit,
        )
    return CanonicalQuantity(
        decimal_value=value,
        dimension="scalar",
        canonical_unit=unit or "scalar",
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
    "user_quantity_evidence",
]
