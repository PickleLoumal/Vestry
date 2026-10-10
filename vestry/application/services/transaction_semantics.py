"""Classification requirements of a transaction, shared by import callers."""


def requires_category(item: dict) -> bool:
    return (
        item.get("type") in {"expense", "income"}
        and item.get("record_kind") != "balance_adjustment"
        and item.get("entry_kind") != "adjustment"
    )


def requires_budget_tag(item: dict) -> bool:
    return (
        item.get("type") == "expense"
        and item.get("record_kind") != "balance_adjustment"
        and item.get("entry_kind") != "adjustment"
        and not item.get("exclude_from_budget", False)
    )
