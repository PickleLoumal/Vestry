"""Public import provenance mapped to the existing ledger source identity."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TransactionImportSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9_-]+$")
    external_id: str = Field(min_length=1, max_length=255)
    record_kind: Literal["transaction", "balance_adjustment"] = "transaction"

    @field_validator("external_id")
    @classmethod
    def canonical_external_id(cls, value: str) -> str:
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
    if source.record_kind == "balance_adjustment":
        result["entry_kind"] = "adjustment" if result["type"] == "expense" else "income"
    result.setdefault(
        "idempotency_key", source.idempotency_key(str(result["source_account_id"]))
    )
    return result
