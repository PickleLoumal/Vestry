"""Classification rules for authored economic movements."""

from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    extract_business_tag_from_stored,
)


def requires_category(kind: str | None, record_kind: str | None = None) -> bool:
    return kind in {"expense", "income"} and record_kind != "balance_adjustment"


def requires_budget_tag(kind: str | None, record_kind: str | None = None) -> bool:
    return kind == "expense" and record_kind != "balance_adjustment"


def require_bookkeeping_classification(row: dict) -> None:
    kind = row.get("transaction_type") or row.get("type")
    source = next(iter(row.get("sources") or ()), {})
    record_kind = source.get("record_kind")
    if (
        requires_category(kind, record_kind)
        and not str(row.get("category_id") or "").strip()
    ):
        raise ValueError(f"{kind} requires a category_id")
    if requires_budget_tag(kind, record_kind) and not extract_business_tag_from_stored(
        row.get("tags")
    ):
        raise ValueError(
            "expense requires one budget tag: " + ", ".join(CANONICAL_LEDGER_TAGS)
        )
