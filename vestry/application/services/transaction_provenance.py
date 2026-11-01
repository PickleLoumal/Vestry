"""External source records carried by the ordinary transaction write contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from vestry.ledger.transaction_sources import INTERNAL_SOURCE_PROVIDERS


class TransactionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9:_-]+$")
    external_id: str = Field(min_length=1, max_length=255)
    account_id: str | None = Field(
        default=None,
        description=(
            "Ledger account for this source record; "
            "defaults to the transaction source account."
        ),
    )
    record_kind: Literal["transaction", "balance_adjustment"] = Field(
        default="transaction",
        description=(
            "transaction is an economic movement. balance_adjustment changes "
            "the account balance without expense/income or budget activity; "
            "the writer applies those exclusions and clears its category."
        ),
    )
    data: dict[str, JsonValue] = Field(
        default_factory=dict,
        description="Original source fields retained without interpretation.",
    )

    @field_validator("external_id")
    @classmethod
    def canonical_external_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("external_id must not be blank")
        return value

    @field_validator("provider")
    @classmethod
    def external_provider(cls, value: str) -> str:
        if value in INTERNAL_SOURCE_PROVIDERS:
            raise ValueError(
                "External records cannot impersonate a domain-managed source"
            )
        return value


def normalize_transaction_provenance(payload: dict) -> dict:
    """Normalize all source records once at the canonical writer boundary."""
    if not payload.get("sources"):
        return payload
    result = dict(payload)
    records = [
        TransactionSource.model_validate(record) for record in payload["sources"]
    ]
    result["sources"] = [
        record.model_dump(mode="json", exclude_defaults=True) for record in records
    ]
    if result.get("source_type") or result.get("source_id"):
        raise ValueError("External records cannot override a domain-managed source")
    if records[0].record_kind == "balance_adjustment":
        result.update(
            exclude_from_budget=True,
            exclude_from_ei=True,
            category_id=None,
            entry_kind="adjustment" if result["type"] == "expense" else "income",
        )
    return result
