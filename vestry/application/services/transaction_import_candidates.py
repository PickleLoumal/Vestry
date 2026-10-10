"""Source-agnostic matching of normalized import rows against posted transactions."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from vestry.application.services.transaction_import_source import (
    TransactionImportSource,
)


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
                (source["provider"], record["account_id"], source["external_id"])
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
        source = TransactionImportSource.model_validate(item["import_source"])
        identity = (
            source.storage_provider,
            item["source_account_id"],
            source.external_id,
        )
        if identity in seen:
            matches.append(
                ImportMatch(
                    row=index, kind="repeated_source", duplicate_of_row=seen[identity]
                )
            )
            continue
        seen[identity] = index
        if identities[identity]:
            matches.append(
                ImportMatch(
                    row=index, kind="imported", transaction_ids=identities[identity]
                )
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
        for record in financial[key]:
            # Known distinct occurrences from the same source remain distinct.
            same_source = [
                s
                for s in record["source_identities"]
                if s["provider"] == source.storage_provider
            ]
            if same_source and all(
                s["external_id"] != source.external_id for s in same_source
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
