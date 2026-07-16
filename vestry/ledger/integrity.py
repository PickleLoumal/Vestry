"""Read-only, tenant-scoped accounting integrity checks.

The checks deliberately report ambiguous legacy data instead of guessing a
category, exchange rate, statement schedule, or installment contract value.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import text

from vestry.ledger.db import session_scope

IntegritySeverity = Literal["critical", "warning"]


@dataclass(frozen=True, slots=True)
class LedgerIntegrityCheck:
    code: str
    severity: IntegritySeverity
    description: str
    query: str


@dataclass(frozen=True, slots=True)
class LedgerIntegrityFinding:
    code: str
    severity: IntegritySeverity
    description: str
    count: int
    samples: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class LedgerIntegrityReport:
    ledger_id: str
    findings: tuple[LedgerIntegrityFinding, ...]

    @property
    def issue_count(self) -> int:
        return sum(finding.count for finding in self.findings)

    @property
    def has_critical(self) -> bool:
        return any(
            finding.severity == "critical" and finding.count > 0
            for finding in self.findings
        )


LEDGER_INTEGRITY_CHECKS: tuple[LedgerIntegrityCheck, ...] = (
    LedgerIntegrityCheck(
        code="transaction_without_journal",
        severity="critical",
        description="Transaction projection has no immutable journal entry.",
        query="""
            SELECT
                transaction.id::text AS entity_id,
                jsonb_build_object(
                    'date', transaction.date,
                    'type', transaction.type,
                    'amount', transaction.amount,
                    'currency', transaction.currency
                ) AS details
            FROM transactions AS transaction
            WHERE transaction.ledger_id = :ledger_id
              AND transaction.journal_entry_id IS NULL
        """,
    ),
    LedgerIntegrityCheck(
        code="linked_journal_not_posted",
        severity="critical",
        description=(
            "Active transaction projection points at a non-posted journal entry."
        ),
        query="""
            SELECT
                transaction.id::text AS entity_id,
                jsonb_build_object(
                    'journal_entry_id', journal.id,
                    'journal_status', journal.status
                ) AS details
            FROM transactions AS transaction
            JOIN journal_entries AS journal
              ON journal.id = transaction.journal_entry_id
            WHERE transaction.ledger_id = :ledger_id
              AND journal.status <> 'posted'
        """,
    ),
    LedgerIntegrityCheck(
        code="transaction_account_currency_mismatch",
        severity="critical",
        description="Transaction currency differs from its source account currency.",
        query="""
            SELECT
                transaction.id::text AS entity_id,
                jsonb_build_object(
                    'transaction_currency', transaction.currency,
                    'account_id', account.id,
                    'account_currency', account.currency
                ) AS details
            FROM transactions AS transaction
            JOIN accounts AS account ON account.id = transaction.account_id
            WHERE transaction.ledger_id = :ledger_id
              AND transaction.currency <> account.currency
        """,
    ),
    LedgerIntegrityCheck(
        code="transaction_uses_parent_category",
        severity="warning",
        description="Transaction is assigned to a parent instead of a posting leaf.",
        query="""
            SELECT
                transaction.id::text AS entity_id,
                jsonb_build_object(
                    'category_id', category.id,
                    'category_name', category.name
                ) AS details
            FROM transactions AS transaction
            JOIN categories AS category ON category.id = transaction.category_id
            WHERE transaction.ledger_id = :ledger_id
              AND EXISTS (
                  SELECT 1
                  FROM categories AS child
                  WHERE child.parent_id = category.id
              )
        """,
    ),
    LedgerIntegrityCheck(
        code="posting_account_currency_mismatch",
        severity="critical",
        description="Journal posting currency differs from the referenced account.",
        query="""
            SELECT
                posting.id::text AS entity_id,
                jsonb_build_object(
                    'journal_entry_id', journal.id,
                    'posting_currency', posting.currency,
                    'account_id', account.id,
                    'account_currency', account.currency
                ) AS details
            FROM postings AS posting
            JOIN journal_entries AS journal ON journal.id = posting.journal_entry_id
            JOIN accounts AS account ON account.id = posting.account_id
            WHERE journal.ledger_id = :ledger_id
              AND posting.currency <> account.currency
        """,
    ),
    LedgerIntegrityCheck(
        code="transfer_posting_shape_invalid",
        severity="critical",
        description="Posted transfer lacks postings across two distinct accounts.",
        query="""
            SELECT
                journal.id::text AS entity_id,
                jsonb_build_object(
                    'posting_count', count(posting.id),
                    'distinct_account_count', count(DISTINCT posting.account_id)
                ) AS details
            FROM journal_entries AS journal
            LEFT JOIN postings AS posting
              ON posting.journal_entry_id = journal.id
            WHERE journal.ledger_id = :ledger_id
              AND journal.entry_kind = 'transfer'
              AND journal.status = 'posted'
            GROUP BY journal.id
            HAVING count(posting.id) < 2
                OR count(DISTINCT posting.account_id) < 2
        """,
    ),
    LedgerIntegrityCheck(
        code="credit_card_due_date_not_after_closing",
        severity="critical",
        description="Card statement due date does not follow its closing date.",
        query="""
            SELECT
                statement.id::text AS entity_id,
                jsonb_build_object(
                    'account_id', statement.account_id,
                    'closing_date', statement.closing_date,
                    'due_date', statement.due_date,
                    'days_after_close', statement.due_date - statement.closing_date
                ) AS details
            FROM credit_card_statements AS statement
            WHERE statement.ledger_id = :ledger_id
              AND statement.due_date <= statement.closing_date
        """,
    ),
    LedgerIntegrityCheck(
        code="installment_contract_total_mismatch",
        severity="warning",
        description="Installment repayment total differs from principal plus fees.",
        query="""
            SELECT
                installment.id::text AS entity_id,
                jsonb_build_object(
                    'total_amount', installment.total_amount,
                    'original_amount', installment.original_amount,
                    'fee_total', COALESCE(installment.fee_total, 0)
                ) AS details
            FROM installments AS installment
            WHERE installment.ledger_id = :ledger_id
              AND installment.total_amount <>
                  installment.original_amount + COALESCE(installment.fee_total, 0)
        """,
    ),
    LedgerIntegrityCheck(
        code="duplicate_transaction_external_ref",
        severity="critical",
        description=(
            "External transaction identity is used by more than one projection."
        ),
        query="""
            SELECT
                duplicate.external_ref AS entity_id,
                jsonb_build_object('transaction_count', duplicate.row_count) AS details
            FROM (
                SELECT external_ref, count(*) AS row_count
                FROM transactions
                WHERE ledger_id = :ledger_id
                  AND external_ref IS NOT NULL
                  AND btrim(external_ref) <> ''
                GROUP BY external_ref
                HAVING count(*) > 1
            ) AS duplicate
        """,
    ),
)


async def audit_ledger_integrity(
    ledger_id: str | uuid.UUID,
    *,
    sample_limit: int = 20,
    session=None,
) -> LedgerIntegrityReport:
    """Run all read-only checks for exactly one ledger."""

    ledger_uuid = uuid.UUID(str(ledger_id))
    if not 1 <= sample_limit <= 100:
        raise ValueError("sample_limit must be between 1 and 100")

    if session is not None:
        return await _audit_in_session(
            session,
            ledger_uuid=ledger_uuid,
            sample_limit=sample_limit,
        )

    async with session_scope() as owned_session:
        return await _audit_in_session(
            owned_session,
            ledger_uuid=ledger_uuid,
            sample_limit=sample_limit,
        )


async def _audit_in_session(
    session,
    *,
    ledger_uuid: uuid.UUID,
    sample_limit: int,
) -> LedgerIntegrityReport:
    findings: list[LedgerIntegrityFinding] = []
    parameters = {"ledger_id": ledger_uuid, "sample_limit": sample_limit}

    for check in LEDGER_INTEGRITY_CHECKS:
        count = int(
            await session.scalar(
                text(f"SELECT count(*) FROM ({check.query}) AS issue_rows"),
                parameters,
            )
            or 0
        )
        samples: tuple[dict[str, Any], ...] = ()
        if count:
            rows = (
                await session.execute(
                    text(
                        f"SELECT entity_id, details FROM ({check.query}) AS issue_rows "
                        "ORDER BY entity_id LIMIT :sample_limit"
                    ),
                    parameters,
                )
            ).mappings()
            samples = tuple(
                {
                    "entity_id": str(row["entity_id"]),
                    "details": row["details"],
                }
                for row in rows
            )
        findings.append(
            LedgerIntegrityFinding(
                code=check.code,
                severity=check.severity,
                description=check.description,
                count=count,
                samples=samples,
            )
        )

    return LedgerIntegrityReport(
        ledger_id=str(ledger_uuid),
        findings=tuple(findings),
    )
