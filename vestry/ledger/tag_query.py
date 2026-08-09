"""Canonical transaction-tag contract shared by writes, reads, and filters."""

from __future__ import annotations

from collections.abc import Sequence

TAG_QUERY_UNTAGGED = "__untagged__"

CANONICAL_LEDGER_TAGS: tuple[str, ...] = (
    "Fixed Expenses",
    "Daily Expenses",
    "Unexpected Expenses",
)

# These values may only appear at the one-time migration boundary. Runtime
# rejects them so old spellings cannot silently recreate a compatibility layer.
RETIRED_TRANSACTION_TAGS: frozenset[str] = frozenset(
    {
        "fixed",
        "Fixed",
        "fixed expenses",
        "daily",
        "Daily",
        "daily expenses",
        "exceptional",
        "Exceptional",
        "unexpected",
        "Unexpected",
        "unexpected expenses",
        "固定",
        "日常",
        "意外",
        "固定支出",
        "日常开支",
        "意外支出",
        "subscription",
        "auto_post",
        "installment",
        "settle",
        "credit-card-payment",
        "默认",
        "cookie_balance_update",
    }
)

_COOKIE_REFUND_PREFIX = "cookie_refund_of:"


def bookkeeping_tag_schema_lines() -> list[str]:
    """Bookkeeping-context lines for canonical transaction proposal tags."""
    return [
        (
            "Budget tags (optional `tags` on transaction proposals): "
            f"at most one of [{', '.join(CANONICAL_LEDGER_TAGS)}]."
        ),
        "Use the exact canonical label; aliases and localized legacy labels are invalid.",
        "Extra strings in `tags` are allowed as free-form user labels.",
    ]


def _is_retired_tag(tag: str) -> bool:
    return tag in RETIRED_TRANSACTION_TAGS or tag.startswith(_COOKIE_REFUND_PREFIX)


def _validate_runtime_tag(tag: object) -> str:
    if not isinstance(tag, str):
        raise ValueError("Transaction tags must be strings")
    value = tag.strip()
    if not value:
        raise ValueError("Transaction tags cannot be blank")
    if _is_retired_tag(value):
        raise ValueError(
            f"Retired transaction tag {value!r}; use a canonical business tag or "
            "a free-form user label"
        )
    return value


def normalize_transaction_tags_for_write(raw: Sequence[str]) -> list[str]:
    """Validate the canonical storage contract without alias normalization."""
    normalized: list[str] = []
    seen: set[str] = set()
    business_tag: str | None = None
    for item in raw:
        tag = _validate_runtime_tag(item)
        if tag in seen:
            continue
        if tag in CANONICAL_LEDGER_TAGS:
            if business_tag is not None and business_tag != tag:
                raise ValueError(
                    "A transaction may carry at most one canonical business tag"
                )
            business_tag = tag
        seen.add(tag)
        normalized.append(tag)
    return normalized


def extract_business_tag_from_stored(tags: Sequence[str] | None) -> str | None:
    """Read the exact canonical business tag from migration-clean storage."""
    if not tags:
        return None
    normalized = normalize_tags_for_api(tags)
    return next((tag for tag in normalized if tag in CANONICAL_LEDGER_TAGS), None)


def normalize_tags_for_api(tags: Sequence[str] | None) -> list[str]:
    """Validate and deduplicate the canonical stored representation."""
    return normalize_transaction_tags_for_write(tags or [])


def business_tag_literals_for_filter(filter_tag: str) -> frozenset[str]:
    """Return the one exact canonical JSON literal accepted by a tag filter."""
    tag = _validate_runtime_tag(filter_tag)
    if tag not in CANONICAL_LEDGER_TAGS:
        return frozenset()
    return frozenset({tag})


def row_matches_business_tag_filter(
    tags: Sequence[str] | None, filter_tag: str
) -> bool:
    """Match one exact canonical business tag."""
    requested = _validate_runtime_tag(filter_tag)
    return requested in CANONICAL_LEDGER_TAGS and requested in normalize_tags_for_api(
        tags
    )
