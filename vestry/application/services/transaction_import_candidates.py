"""Source-agnostic matching of normalized import rows against posted transactions."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from vestry.application.services.transaction_provenance import TransactionSource


class ImportMatch(BaseModel):
    row: int
    kind: Literal["imported", "repeated_source", "possible_duplicate"]
    transaction_ids: list[str] = Field(default_factory=list)
    duplicate_of_row: int | None = None


def _amount(value):
    return Decimal(str(value))


def match_import_items(items: list[dict], records: list[dict]) -> list[ImportMatch]:
    """Only occurrence identity proves duplication. Financial matches need review."""
    identities = defaultdict(list)
    financial = defaultdict(list)
    for record in records:
        for source in record["source_identities"]:
            identities[
                (
                    source["provider"],
                    source.get("account_id") or record["account_id"],
                    source["external_id"],
                )
            ].append(record["id"])
        key = (
            record["account_id"],
            record.get("counter_account_id"),
            record["date"],
            record["type"],
            record.get("original_currency") or record["currency"],
            _amount(record.get("original_amount") or record["amount"]),
        )
        financial[key].append(record)

    matches, seen = [], {}
    for index, item in enumerate(items, 1):
        sources = [
            TransactionSource.model_validate(source)
            for source in item.get("sources", [])
        ]
        source_keys = [
            (
                source.provider,
                source.account_id or item["source_account_id"],
                source.external_id,
            )
            for source in sources
        ]
        repeated = [seen[key] for key in source_keys if key in seen]
        if repeated:
            matches.append(
                ImportMatch(
                    row=index, kind="repeated_source", duplicate_of_row=min(repeated)
                )
            )
            continue
        for key in source_keys:
            seen[key] = index
        existing = sorted({tid for key in source_keys for tid in identities[key]})
        if existing:
            matches.append(
                ImportMatch(row=index, kind="imported", transaction_ids=existing)
            )
            continue
        key = (
            item["source_account_id"],
            item.get("destination_account_id") if item["type"] == "transfer" else None,
            str(item["date"]),
            item["type"],
            item.get("original_currency") or item["currency"],
            _amount(item.get("original_amount") or item["amount"]),
        )
        possible = []
        source_accounts = {(provider, account) for provider, account, _ in source_keys}
        for record in financial[key]:
            # Known distinct occurrences from the same source remain distinct.
            if any(
                (s["provider"], s.get("account_id") or record["account_id"])
                in source_accounts
                for s in record["source_identities"]
            ):
                continue
            possible.append(record["id"])
        if possible:
            matches.append(
                ImportMatch(
                    row=index, kind="possible_duplicate", transaction_ids=possible
                )
            )
    return matches
