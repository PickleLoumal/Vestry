"""Reconcile normalized artifact rows with ledger-owned source and payment evidence."""

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field


class ImportMatch(BaseModel):
    row: int
    kind: Literal[
        "imported",
        "repeated_source",
        "possible_duplicate",
        "source_conflict",
        "unmatched",
        "insufficient_fields",
    ]
    transaction_ids: list[str] = Field(default_factory=list)
    duplicate_of_row: int | None = None


async def match_import_items(items, repository) -> list[ImportMatch]:
    probes = []
    repeated = {}
    overlapping = set()
    first_row = {}
    for row, item in enumerate(items, 1):
        account = item.get("source_account_id")
        sources = [
            {
                "provider": source["provider"],
                "account_id": source.get("account_id") or account,
                "external_id": source["external_id"],
            }
            for source in item.get("sources", ())
        ]
        # An occurrence without its account namespace cannot prove duplication.
        owners = set()
        for source in sources:
            if source["account_id"]:
                key = (source["provider"], source["account_id"], source["external_id"])
                owners.add(first_row.setdefault(key, row))
        prior = owners - {row}
        if len(owners) > 1:
            overlapping.add(row)
        elif prior:
            repeated[row] = next(iter(prior))
        probes.append(
            {
                "ordinal": row,
                "account_id": account,
                "destination": item.get("destination_account_id")
                if item["type"] == "transfer"
                else None,
                "day": item.get("date"),
                "direction": item["type"],
                "currency": item.get("original_currency") or item.get("currency"),
                "amount": item.get("original_amount")
                if item.get("original_amount") is not None
                else item.get("amount"),
                "sources": sources,
            }
        )
    hits = defaultdict(lambda: defaultdict(list))
    for row, exact, transaction_id in await repository.import_match_evidence(probes):
        hits[row][exact].append(str(transaction_id))
    result = []
    for probe in probes:
        row = probe["ordinal"]
        exact = hits[row][True]
        candidates = hits[row][False]
        if len(exact) > 1 or row in overlapping:
            kind = "source_conflict"
        elif row in repeated:
            kind = "repeated_source"
        elif exact:
            kind = "imported"
        elif candidates:
            kind = "possible_duplicate"
        elif any(
            probe[f] is None for f in ("account_id", "day", "currency", "amount")
        ) or (probe["direction"] == "transfer" and not probe["destination"]):
            kind = "insufficient_fields"
        else:
            kind = "unmatched"
        result.append(
            ImportMatch(
                row=row,
                kind=kind,
                transaction_ids=exact or candidates,
                duplicate_of_row=repeated.get(row),
            )
        )
    return result
