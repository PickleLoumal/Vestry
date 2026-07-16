"""Literals and helpers shared between API, ledger queries, and write services for transaction tags.

Tag taxonomy
------------
CANONICAL_BUSINESS_TAGS   — short synonyms (writes normalize to user-facing labels).
CANONICAL_LEDGER_TAGS     — user-facing labels; API / frontend options and writes use these.
SYSTEM_AND_IMPORT_TAGS    — legacy operational literals that may remain in historical ``tags``
                            arrays. New backend rules use ``entry_kind`` and
                            ``source_type/source_id`` instead; these literals are scrubbed from
                            every user-facing read, suggestion, and write path.
"""

from __future__ import annotations

from collections.abc import Sequence

# ---------------------------------------------------------------------------
# Sentinel for list/summary `tag` query: rows that carry none of CANONICAL_LEDGER_TAGS.
# ---------------------------------------------------------------------------
TAG_QUERY_UNTAGGED = "__untagged__"

# ---------------------------------------------------------------------------
# Business tags — user-visible budget labels.
# Keep in sync with frontend TAG_OPTIONS and the budgeting spec.
# ---------------------------------------------------------------------------
CANONICAL_BUSINESS_TAGS: tuple[str, ...] = (
    "daily",
    "exceptional",
    "fixed",
    "日常",
    "意外",
    "固定",
)

# ---------------------------------------------------------------------------
# Legacy full-form aliases used in older data and backward-compat read queries.
# Keep in sync with frontend TAG_OPTIONS.
# ---------------------------------------------------------------------------
CANONICAL_LEDGER_TAGS: tuple[str, ...] = (
    "Fixed Expenses",
    "Daily Expenses",
    "Unexpected Expenses",
)

# ---------------------------------------------------------------------------
# Legacy Chinese labels used in existing data and older prompts.
# ---------------------------------------------------------------------------
LEGACY_LEDGER_TAGS: tuple[str, ...] = ("固定支出", "日常开支", "意外支出")

# ---------------------------------------------------------------------------
# All recognised business/ledger tags (union for validation).
# ---------------------------------------------------------------------------
_ALL_BUSINESS_TAGS: frozenset[str] = (
    frozenset(CANONICAL_BUSINESS_TAGS)
    | frozenset(CANONICAL_LEDGER_TAGS)
    | frozenset(LEGACY_LEDGER_TAGS)
)

# Aliases → user-facing label.
_BUSINESS_TAG_LONG_KEY: dict[str, str] = {
    "fixed": "Fixed Expenses",
    "Fixed": "Fixed Expenses",
    "fixed expenses": "Fixed Expenses",
    "Fixed Expenses": "Fixed Expenses",
    "固定": "Fixed Expenses",
    "固定支出": "Fixed Expenses",
    "daily": "Daily Expenses",
    "Daily": "Daily Expenses",
    "daily expenses": "Daily Expenses",
    "Daily Expenses": "Daily Expenses",
    "日常": "Daily Expenses",
    "日常开支": "Daily Expenses",
    "exceptional": "Unexpected Expenses",
    "Exceptional": "Unexpected Expenses",
    "unexpected": "Unexpected Expenses",
    "Unexpected": "Unexpected Expenses",
    "unexpected expenses": "Unexpected Expenses",
    "Unexpected Expenses": "Unexpected Expenses",
    "意外": "Unexpected Expenses",
    "意外支出": "Unexpected Expenses",
}


def bookkeeping_tag_schema_lines() -> list[str]:
    """Bookkeeping-context lines for Strategist (tags for propose_* tools)."""
    long_joined = ", ".join(CANONICAL_LEDGER_TAGS)
    synonyms = ", ".join(
        f"{short}→{long_business_tag_label(short)}" for short in CANONICAL_BUSINESS_TAGS
    )
    return [
        (
            "Budget tags (optional `tags` on transaction proposals): "
            f"at most one of [{long_joined}]."
        ),
        f"Accepted synonyms: {synonyms}.",
        (
            "Extra strings in `tags` are allowed as free-form user labels "
            "(see tool schema)."
        ),
    ]


def long_business_tag_label(tag: str) -> str:
    """Normalize a business tag to the user-facing ledger label."""
    return _BUSINESS_TAG_LONG_KEY.get(tag, tag)


# Deprecated name: maps to long label (kept for call sites that meant “canonical bucket”).
def short_business_tag_label(tag: str) -> str:
    """Backward-compat alias; returns :func:`long_business_tag_label`."""
    return long_business_tag_label(tag)


# ---------------------------------------------------------------------------
# System and import tags — written by recurring/import services, never by
# user-facing API paths.  Prefix rule: any tag starting with "cookie_refund_of:"
# is also treated as a system/import tag.
# ---------------------------------------------------------------------------
SYSTEM_AND_IMPORT_TAGS: frozenset[str] = frozenset(
    {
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


def is_system_or_import_tag(tag: str) -> bool:
    """Return True if *tag* is a system/import marker that should not appear in user writes."""
    return tag in SYSTEM_AND_IMPORT_TAGS or tag.startswith(_COOKIE_REFUND_PREFIX)


def _strip_system_tags(tags: Sequence[str]) -> list[str]:
    """Return *tags* with all system/import tags removed."""
    return [t for t in tags if not is_system_or_import_tag(t)]


def normalize_transaction_tags_for_write(raw: Sequence[str]) -> list[str]:
    """Validate and normalise tags for a transaction write.

    Rules
    -----
    - System/import tags are stripped silently (they must not be written via the user API).
    - At most **one** business tag (member of CANONICAL_BUSINESS_TAGS or CANONICAL_LEDGER_TAGS)
      is allowed after stripping.  Multiple distinct business tags raise ``ValueError``.
    - Non-business, non-system tags (free-form labels) are preserved as-is.
    - Duplicate tags are deduplicated while preserving order.
    - Returns a new list; does not mutate *raw*.

    Raises
    ------
    ValueError
        If more than one distinct business tag is present after stripping system tags.
    """
    cleaned = _strip_system_tags(raw)

    # Deduplicate while preserving order.
    seen: set[str] = set()
    deduped: list[str] = []
    for tag in cleaned:
        if tag not in seen:
            seen.add(tag)
            deduped.append(tag)

    business_tags = [
        long_business_tag_label(t) for t in deduped if t in _ALL_BUSINESS_TAGS
    ]
    if len(set(business_tags)) > 1:
        raise ValueError(
            f"A transaction may carry at most one business tag; "
            f"got {business_tags!r}. Remove all but one before saving."
        )

    # Unify business literals to user-facing labels for storage and API consistency.
    normalized: list[str] = []
    normalized_seen: set[str] = set()
    for tag in deduped:
        if tag in _ALL_BUSINESS_TAGS:
            n = long_business_tag_label(tag)
        else:
            n = tag
        if n in normalized_seen:
            continue
        normalized_seen.add(n)
        normalized.append(n)
    return normalized


def extract_business_tag_from_stored(tags: Sequence[str] | None) -> str | None:
    """Return the first business tag found in *tags* after stripping system/import tags.

    Returns ``None`` if no business tag is present.
    Used on the read path to surface the user-visible budget label.
    """
    if not tags:
        return None
    for tag in _strip_system_tags(tags):
        if tag in _ALL_BUSINESS_TAGS:
            return tag
    return None


def normalize_tags_for_api(tags: Sequence[str] | None) -> list[str]:
    """Return user-visible tags only, normalizing business synonyms to long labels."""
    if not tags:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for tag in _strip_system_tags(tags):
        if tag in _ALL_BUSINESS_TAGS:
            n = long_business_tag_label(tag)
        else:
            n = tag
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def business_tag_literals_for_filter(filter_tag: str) -> frozenset[str]:
    """All JSON literals that belong to the same business bucket as *filter_tag* (短/长均可)."""
    raw = (filter_tag or "").strip()
    if not raw:
        return frozenset()
    long_key = long_business_tag_label(raw)
    literals: set[str] = {raw}
    for label in (
        *CANONICAL_BUSINESS_TAGS,
        *CANONICAL_LEDGER_TAGS,
        *LEGACY_LEDGER_TAGS,
    ):
        if long_business_tag_label(label) == long_key:
            literals.add(label)
    return frozenset(literals)


def row_matches_business_tag_filter(
    tags: Sequence[str] | None, filter_tag: str
) -> bool:
    """Whether stored tags match a tag query (equivalence via :func:`long_business_tag_label`)."""
    raw = extract_business_tag_from_stored(tags)
    if raw is None:
        return False
    return long_business_tag_label(raw) == long_business_tag_label(
        (filter_tag or "").strip()
    )
