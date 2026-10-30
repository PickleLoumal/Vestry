"""Read projection for immutable transaction source records."""

from pydantic import BaseModel

INTERNAL_SOURCE_PROVIDERS = frozenset(
    {
        "transaction",
        "goal",
        "subscription",
        "installment",
        "installment_fee",
        "credit_card_payment",
    }
)


def is_external_source(provider):
    return bool(provider) and provider not in INTERNAL_SOURCE_PROVIDERS


class TransactionSourceRecord(BaseModel):
    transaction_id: str
    provider: str
    external_id: str
    account_id: str | None
    record_kind: str
    is_primary: bool
    data_json: str


def source_record(source):
    return {
        "transaction_id": str(source.transaction_id),
        "provider": source.provider,
        "external_id": source.external_id,
        "account_id": str(source.source_account_id)
        if source.source_account_id
        else None,
        "record_kind": source.record_kind,
        "is_primary": source.is_primary,
        "data_json": source.source_data_json,
    }
