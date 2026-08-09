"""Closed, cross-layer identifiers for CSV Review state.

Review producers, capability routing, API schemas, generated clients, and the
Meta renderer all consume these identifiers.  Unknown producer output is not
silently widened into ``str``; the resolver projects it to the explicit
``unsupported_review_capability`` outcome instead.
"""

from __future__ import annotations

from typing import Final, Literal, TypeAlias, get_args

CsvReviewIssueCode: TypeAlias = Literal[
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
    "source_parent_category_requires_leaf",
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

CsvReadinessBlockerCode: TypeAlias = Literal[
    "missing_date",
    "missing_amount",
    "missing_currency",
    "unresolved_account",
    "invalid_transaction_type",
    "unresolved_destination_account",
    "same_transfer_account",
    "missing_category",
    "category_type_mismatch",
    "source_parent_category_requires_leaf",
    "fx_settlement",
    "ledger_rejected",
]

CsvRecurringReviewSignalCode: TypeAlias = Literal[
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

CsvReviewCapabilityValue: TypeAlias = Literal[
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
    get_args(CsvReviewIssueCode)
)
CSV_READINESS_BLOCKER_CODES: Final[frozenset[str]] = frozenset(
    get_args(CsvReadinessBlockerCode)
)
CSV_RECURRING_REVIEW_SIGNAL_CODES: Final[frozenset[str]] = frozenset(
    get_args(CsvRecurringReviewSignalCode)
)
CSV_REVIEW_CAPABILITY_VALUES: Final[frozenset[str]] = frozenset(
    get_args(CsvReviewCapabilityValue)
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
