"""Read-only integrity checks for the canonical transaction architecture."""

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
        code="aggregate_without_revision",
        severity="critical",
        description="A logical transaction aggregate owns no immutable revision.",
        query="""
            SELECT aggregate.id::text AS entity_id,
                   jsonb_build_object('ledger_id', aggregate.ledger_id) AS details
            FROM transactions AS aggregate
            WHERE aggregate.ledger_id = :ledger_id
              AND NOT EXISTS (
                  SELECT 1 FROM journal_entries AS revision
                  WHERE revision.ledger_id = aggregate.ledger_id
                    AND revision.transaction_id = aggregate.id
              )
        """,
    ),
    LedgerIntegrityCheck(
        code="journal_without_aggregate",
        severity="critical",
        description="A Journal revision is not owned by a same-ledger aggregate.",
        query="""
            SELECT revision.id::text AS entity_id,
                   jsonb_build_object(
                       'transaction_id', revision.transaction_id,
                       'ledger_id', revision.ledger_id
                   ) AS details
            FROM journal_entries AS revision
            LEFT JOIN transactions AS aggregate
              ON aggregate.ledger_id = revision.ledger_id
             AND aggregate.id = revision.transaction_id
            WHERE revision.ledger_id = :ledger_id
              AND aggregate.id IS NULL
        """,
    ),
    LedgerIntegrityCheck(
        code="multiple_current_revisions",
        severity="critical",
        description="A logical transaction has more than one posted revision.",
        query="""
            SELECT revision.transaction_id::text AS entity_id,
                   jsonb_build_object('posted_revision_count', count(*)) AS details
            FROM journal_entries AS revision
            WHERE revision.ledger_id = :ledger_id
              AND revision.status = 'posted'
            GROUP BY revision.transaction_id
            HAVING count(*) > 1
        """,
    ),
    LedgerIntegrityCheck(
        code="current_view_missing_posted_revision",
        severity="critical",
        description="A posted revision is not represented by the canonical current view.",
        query="""
            SELECT revision.id::text AS entity_id,
                   jsonb_build_object('transaction_id', revision.transaction_id) AS details
            FROM journal_entries AS revision
            LEFT JOIN current_transactions AS current
              ON current.ledger_id = revision.ledger_id
             AND current.journal_entry_id = revision.id
            WHERE revision.ledger_id = :ledger_id
              AND revision.status = 'posted'
              AND current.id IS NULL
        """,
    ),
    LedgerIntegrityCheck(
        code="revision_crosses_transaction_lineage",
        severity="critical",
        description="A supersedes edge crosses ledger or logical transaction identity.",
        query="""
            SELECT successor.id::text AS entity_id,
                   jsonb_build_object(
                       'predecessor_id', predecessor.id,
                       'successor_transaction_id', successor.transaction_id,
                       'predecessor_transaction_id', predecessor.transaction_id
                   ) AS details
            FROM journal_entries AS successor
            JOIN journal_entries AS predecessor
              ON predecessor.id = successor.supersedes_journal_entry_id
            WHERE successor.ledger_id = :ledger_id
              AND (
                  predecessor.ledger_id <> successor.ledger_id
                  OR predecessor.transaction_id <> successor.transaction_id
              )
        """,
    ),
    LedgerIntegrityCheck(
        code="posting_scope_or_currency_invalid",
        severity="critical",
        description="A Posting crosses ledger scope or differs from account currency.",
        query="""
            SELECT posting.id::text AS entity_id,
                   jsonb_build_object(
                       'journal_entry_id', posting.journal_entry_id,
                       'posting_ledger_id', posting.ledger_id,
                       'account_ledger_id', account.ledger_id,
                       'posting_currency', posting.currency,
                       'account_currency', account.currency
                   ) AS details
            FROM postings AS posting
            JOIN accounts AS account ON account.id = posting.account_id
            LEFT JOIN journal_entries AS revision
              ON revision.id = posting.journal_entry_id
            WHERE posting.ledger_id = :ledger_id
              AND (
                  account.ledger_id <> posting.ledger_id
                  OR revision.ledger_id <> posting.ledger_id
                  OR posting.currency <> account.currency
              )
        """,
    ),
    LedgerIntegrityCheck(
        code="posted_journal_shape_invalid",
        severity="critical",
        description="A posted revision violates Vestry entry-kind Posting shape.",
        query="""
            SELECT revision.id::text AS entity_id,
                   jsonb_build_object(
                       'entry_kind', revision.entry_kind,
                       'roles', jsonb_agg(posting.posting_role ORDER BY posting.posting_role),
                       'distinct_accounts', count(DISTINCT posting.account_id)
                   ) AS details
            FROM journal_entries AS revision
            LEFT JOIN postings AS posting ON posting.journal_entry_id = revision.id
            WHERE revision.ledger_id = :ledger_id
              AND revision.status = 'posted'
            GROUP BY revision.id
            HAVING
                (
                    revision.entry_kind = 'income'
                    AND NOT (
                        count(*) FILTER (
                            WHERE posting.posting_role = 'primary'
                              AND posting.amount_signed > 0
                        ) = 1
                        AND count(posting.id) = 1
                    )
                )
                OR (
                    revision.entry_kind IN (
                        'expense', 'foreign_purchase', 'subscription_charge',
                        'installment_charge', 'adjustment'
                    )
                    AND NOT (
                        count(*) FILTER (
                            WHERE posting.posting_role = 'settlement'
                              AND posting.amount_signed < 0
                        ) = 1
                        AND count(*) FILTER (
                            WHERE posting.posting_role = 'fx_fee'
                              AND posting.amount_signed < 0
                        ) <= 1
                        AND count(posting.id) = 1 + count(*) FILTER (
                            WHERE posting.posting_role = 'fx_fee'
                        )
                    )
                )
                OR (
                    revision.entry_kind IN (
                        'transfer', 'fx_exchange', 'reconciliation'
                    )
                    AND NOT (
                        count(*) FILTER (
                            WHERE posting.posting_role = 'source'
                              AND posting.amount_signed < 0
                        ) = 1
                        AND count(*) FILTER (
                            WHERE posting.posting_role = 'destination'
                              AND posting.amount_signed > 0
                        ) = 1
                        AND count(*) FILTER (
                            WHERE posting.posting_role = 'transfer_fee'
                              AND posting.amount_signed < 0
                        ) <= 1
                        AND count(posting.id) = 2 + count(*) FILTER (
                            WHERE posting.posting_role = 'transfer_fee'
                        )
                        AND count(DISTINCT posting.account_id) >= 2
                    )
                )
        """,
    ),
    LedgerIntegrityCheck(
        code="journal_uses_parent_category",
        severity="critical",
        description="A current financial revision uses a non-leaf category.",
        query="""
            SELECT revision.id::text AS entity_id,
                   jsonb_build_object(
                       'category_id', category.id,
                       'category_name', category.name
                   ) AS details
            FROM journal_entries AS revision
            JOIN categories AS category ON category.id = revision.primary_category_id
            WHERE revision.ledger_id = :ledger_id
              AND revision.status = 'posted'
              AND EXISTS (
                  SELECT 1 FROM categories AS child
                  WHERE child.parent_id = category.id
              )
        """,
    ),
    LedgerIntegrityCheck(
        code="duplicate_canonical_source_identity",
        severity="critical",
        description="A canonical provider/account/event identity is claimed twice.",
        query="""
            SELECT duplicate.identity AS entity_id,
                   jsonb_build_object('claim_count', duplicate.row_count) AS details
            FROM (
                SELECT concat_ws(
                           ':', lower(btrim(provider)), source_account_id, external_id
                       ) AS identity,
                       count(*) AS row_count
                FROM transaction_source_identities
                WHERE ledger_id = :ledger_id
                GROUP BY lower(btrim(provider)), source_account_id, external_id
                HAVING count(*) > 1
            ) AS duplicate
        """,
    ),
    LedgerIntegrityCheck(
        code="credit_card_due_date_not_after_closing",
        severity="critical",
        description="Card statement due date does not follow its closing date.",
        query="""
            SELECT statement.id::text AS entity_id,
                   jsonb_build_object(
                       'account_id', statement.account_id,
                       'closing_date', statement.closing_date,
                       'due_date', statement.due_date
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
            SELECT installment.id::text AS entity_id,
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
