"""Literals shared between API and ledger queries for transaction tag filters."""

# Sentinel for list/summary `tag` query: rows that carry none of `CANONICAL_LEDGER_TAGS`.
TAG_QUERY_UNTAGGED = "__untagged__"

# Ledger tag labels used in the booking UI; keep in sync with frontend TAG_OPTIONS.
CANONICAL_LEDGER_TAGS: tuple[str, ...] = ("日常开支", "固定支出", "意外支出")
