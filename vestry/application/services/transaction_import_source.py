"""Public import provenance mapped to the existing ledger source identity."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TransactionImportSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9_-]+$")
    external_id: str = Field(min_length=1, max_length=255)
    destination_external_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="The destination-side source occurrence of a merged transfer",
    )
    record_kind: Literal["transaction", "balance_adjustment"] = "transaction"

    balance_effect: Literal["movement", "backfill"] = Field(
        default="movement",
        description=(
            "Backfill requires approved preservation of dated balances; "
            "ordinary movement changes balances."
        ),
    )

    @field_validator("external_id", "destination_external_id")
    @classmethod
    def canonical_external_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("external_id must not be blank")
        return value

    @property
    def storage_provider(self) -> str:
        return "csv:" + self.provider

    def idempotency_key(self, account_id: str) -> str:
        identity = json.dumps(
            [self.provider, account_id, self.external_id], separators=(",", ":")
        ).encode()
        return "import:" + hashlib.sha256(identity).hexdigest()


def normalize_import_item(payload: dict) -> dict:
    """Preserve typed source semantics throughout review, classification and writes."""
    source = TransactionImportSource.model_validate(payload.get("import_source"))
    if source.destination_external_id is not None and (
        payload.get("type", payload.get("transaction_type")) != "transfer"
        or not payload.get("destination_account_id")
    ):
        raise ValueError("destination_external_id requires a transfer destination")
    result = dict(payload)
    result["import_source"] = source.model_dump(exclude_defaults=True)
    if source.record_kind == "balance_adjustment":
        result.update(exclude_from_budget=True, exclude_from_ei=True, category_id=None)
    return result


def import_write_payload(payload: dict) -> dict:
    """Keep source namespaces host-owned; never accept a Goal/subscription identity."""
    if not payload.get("import_source"):
        return payload
    source = TransactionImportSource.model_validate(payload["import_source"])
    result = normalize_import_item(payload)
    result.pop("import_source")
    if result.get("source_type") or result.get("source_id"):
        raise ValueError("import_source cannot override a domain-managed source")
    result["source_type"] = source.storage_provider
    result["source_occurrence_id"] = source.external_id
    if source.destination_external_id is not None:
        result["destination_source_occurrence_id"] = source.destination_external_id
    result["source_record_kind"] = source.record_kind
    result["import_balance_effect"] = source.balance_effect
    if source.record_kind == "balance_adjustment":
        result["entry_kind"] = {
            "expense": "adjustment",
            "income": "income",
            "transfer": "reconciliation",
        }[result.get("type", result.get("transaction_type"))]
    result.setdefault(
        "idempotency_key", source.idempotency_key(str(result["source_account_id"]))
    )
    return result
