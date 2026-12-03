"""Closed, cross-layer identifiers for CSV Review state.

Review producers, capability routing, API schemas, generated clients, and the
Meta renderer all consume these identifiers.  Unknown producer output is not
silently widened into ``str``; the resolver projects it to the explicit
``unsupported_review_capability`` outcome instead.
"""

from __future__ import annotations

from typing import Final, Literal, get_args

type CsvReviewIssueCode = Literal[
    "incomplete_schema_plan",
    "invalid_date",
    "invalid_amount",
    "invalid_currency",
    "unresolved_account",
    "unresolved_account_currency",
    "unapproved_account",
    "currency_confirmation_required",
    "unsupported_currency",
    "neutral_transaction",
    "unknown_transaction_direction",
    "excluded_source_direction",
    "semantic_analysis_unresolved",
    "semantic_confirmation_required",
    "missing_category",
    "category_type_mismatch",
    "unapproved_counter_account",
    "same_transfer_account",
    "withdrawal_account_unresolved",
    "same_currency_transfer_amount_mismatch",
    "cross_currency_transfer_missing_settlement",
    "missing_historical_fx_rate",
    "settled_currency_mismatch",
    "invalid_settled_amount",
    "invalid_settled_currency",
    "invalid_executed_fx_rate",
    "settlement_confirmation_required",
    "possible_duplicate",
    "amount_precision",
    "ledger_rejected",
]

type CsvReadinessBlockerCode = Literal[
    "missing_date",
    "missing_amount",
    "missing_currency",
    "unresolved_account",
    "invalid_transaction_type",
    "unresolved_destination_account",
    "same_transfer_account",
    "missing_category",
    "missing_budget_tag",
    "category_type_mismatch",
    "fx_settlement",
    "ledger_rejected",
]

type CsvRecurringReviewSignalCode = Literal[
    "recurring_type",
    "recurring_schedule",
    "recurring_frequency",
    "recurring_amount_basis",
    "recurring_amount",
    "recurring_fee_basis",
    "recurring_fee_amount",
    "recurring_installments_total",
    "recurring_installments_paid",
]

type CsvReviewCapabilityValue = Literal[
    "mapping_parser",
    "source_account_currency",
    "type_semantic",
    "category",
    "transfer_relationship",
    "fx_settlement",
    "duplicate",
    "recurring",
    "ledger_precision",
    "unsupported_review_capability",
]

CSV_REVIEW_ISSUE_CODES: Final[frozenset[str]] = frozenset(
    get_args(CsvReviewIssueCode.__value__)
)
CSV_READINESS_BLOCKER_CODES: Final[frozenset[str]] = frozenset(
    get_args(CsvReadinessBlockerCode.__value__)
)
CSV_RECURRING_REVIEW_SIGNAL_CODES: Final[frozenset[str]] = frozenset(
    get_args(CsvRecurringReviewSignalCode.__value__)
)
CSV_REVIEW_CAPABILITY_VALUES: Final[frozenset[str]] = frozenset(
    get_args(CsvReviewCapabilityValue.__value__)
)


__all__ = [
    "CSV_READINESS_BLOCKER_CODES",
    "CSV_RECURRING_REVIEW_SIGNAL_CODES",
    "CSV_REVIEW_CAPABILITY_VALUES",
    "CSV_REVIEW_ISSUE_CODES",
    "CsvReadinessBlockerCode",
    "CsvRecurringReviewSignalCode",
    "CsvReviewCapabilityValue",
    "CsvReviewIssueCode",
]
