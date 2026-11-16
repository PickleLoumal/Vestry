"""Owned installment occurrences projected from the current journal."""

from sqlalchemy import func, select

from vestry.ledger.models import (
    CurrentTransactionModel,
    TransactionSourceIdentityModel,
)


def installment_postings(ledger_id):
    return (
        select(
            TransactionSourceIdentityModel.entity_id.label("installment_id"),
            TransactionSourceIdentityModel.external_id.label("occurrence"),
            CurrentTransactionModel.id.label("transaction_id"),
            CurrentTransactionModel.date.label("posted_on"),
        )
        .join(
            CurrentTransactionModel,
            CurrentTransactionModel.id == TransactionSourceIdentityModel.transaction_id,
        )
        .where(
            TransactionSourceIdentityModel.ledger_id == ledger_id,
            CurrentTransactionModel.ledger_id == ledger_id,
            TransactionSourceIdentityModel.provider == "installment",
        )
    )


def conversion_occurrence(installment_id, occurrence):
    return occurrence.startswith(
        func.concat("installment_adjustment:", installment_id, ":")
    )
