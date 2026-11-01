"""One owner-scoped PostgreSQL snapshot for reproducible ledger diagnosis.

The model receives a compact decision surface. The immutable tool result retains
the exact records for analysis_exec, without a second SQL tool or connection.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from vestry.ledger.db import ledger_read_snapshot_scope
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.transaction_sources import is_external_source


def canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def json_records(value: Any) -> Any:
    """Retain exact NUMERIC values through JSON transport."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: json_records(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_records(v) for v in value]
    return value


# One statement has one MVCC snapshot even at READ COMMITTED. These are fixed,
# ledger-scoped relations, not caller-authored SQL. Currency quotes are the only
# scoped facts; credentials, profiles and other users' ledgers are never exported.
_SNAPSHOT_SQL = text("""
WITH owned AS MATERIALIZED (
    SELECT * FROM ledgers WHERE id = :ledger_id AND owner_user_id = :owner
), a AS MATERIALIZED (
    SELECT a.* FROM accounts a JOIN owned l ON l.id = a.ledger_id
), j AS MATERIALIZED (
    SELECT j.* FROM journal_entries j JOIN owned l ON l.id = j.ledger_id
), s AS MATERIALIZED (
    SELECT s.* FROM transaction_source_identities s JOIN owned l ON l.id = s.ledger_id
)
SELECT jsonb_build_object(
    'ledger', (SELECT to_jsonb(l) FROM owned l),
    'accounts', COALESCE((SELECT jsonb_agg(to_jsonb(a) ORDER BY id) FROM a), '[]'),
    'journals', COALESCE((SELECT jsonb_agg(to_jsonb(j) ORDER BY id) FROM j), '[]'),
    'postings', COALESCE((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.id)
        FROM postings p JOIN owned l ON l.id = p.ledger_id), '[]'),
    'sources', COALESCE((SELECT jsonb_agg(to_jsonb(s) ORDER BY id) FROM s), '[]'),
    'reconciliations', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM account_reconciliations r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'statements', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM credit_card_statements r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'installments', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM installments r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'installment_payments', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM installment_payment_requests r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'fx_rates', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM fx_rates r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'observations', COALESCE((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.id)
        FROM account_balance_observations r JOIN owned l ON l.id = r.ledger_id), '[]'),
    'frontier', (SELECT f.revision FROM ledger_mutation_frontiers f
        JOIN owned l ON l.id = f.ledger_id)
)::text
""")


class LedgerDiagnosticsService(LedgerRepositoryBase):
    async def snapshot(self, *, as_of: date, session=None) -> dict[str, Any]:
        if session is None:
            async with ledger_read_snapshot_scope(reuse_existing=True) as owned:
                return await self.snapshot(as_of=as_of, session=owned)
        if not self._owner_user_id:
            raise ValueError("An authenticated ledger owner is required")
        ledger_id = self._coerce_uuid(self._ledger_id)
        if ledger_id is None:
            ledger = await self._find_existing_ledger(session)
            if ledger is None:
                raise ValueError("Ledger not found")
            ledger_id = ledger.id
            self._ledger_id = str(ledger_id)
        # The owned CTE checks the actor even when an explicit UUID is supplied.
        raw = await session.scalar(
            _SNAPSHOT_SQL,
            {
                "ledger_id": ledger_id,
                "owner": self._owner_user_id,
            },
        )
        records = json_records(json.loads(raw, parse_float=Decimal))
        if records["ledger"] is None:
            raise ValueError("Ledger not found")
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": as_of.isoformat(),
            "includes_archived": True,
            "contract_version": 1,
        }
        revision = canonical_hash(records)
        return {
            "query_scope": scope,
            "source_revision": revision,
            "records": records,
            **diagnose(records, as_of=as_of),
        }


def diagnose(records: dict, *, as_of: date) -> dict:
    accounts = {a["id"]: a for a in records["accounts"] if not a["is_system"]}
    journals = {j["id"]: j for j in records["journals"] if j["status"] == "posted"}
    sources = {s["transaction_id"]: s for s in records["sources"] if s["is_primary"]}
    per_account = defaultdict(list)
    monthly = defaultdict(lambda: {"transaction_count": 0, "import_count": 0})
    for j in journals.values():
        period = j["occurred_at"][:7]
        monthly[period]["transaction_count"] += 1
        source = sources.get(j["transaction_id"], {})
        monthly[period]["import_count"] += is_external_source(source.get("provider"))
    for p in records["postings"]:
        if p["journal_entry_id"] in journals and p["account_id"] in accounts:
            per_account[p["account_id"]].append(
                (journals[p["journal_entry_id"]], Decimal(p["amount_signed"]))
            )
    late = {}
    late_dates = []
    for aid, account in accounts.items():
        boundary = account.get("opening_balance_as_of") or account["created_at"][:10]
        recorded = datetime.fromisoformat(
            account.get("opening_balance_recorded_at") or account["created_at"]
        )
        items = [
            (j, amount)
            for j, amount in per_account[aid]
            if j["occurred_at"] <= boundary
            and datetime.fromisoformat(j["created_at"]) > recorded
            and is_external_source(sources.get(j["transaction_id"], {}).get("provider"))
        ]
        if items:
            late[aid] = items
            late_dates.extend(datetime.fromisoformat(j["created_at"]) for j, _ in items)
    candidate_transactions = set()
    matched = []
    if late_dates:
        earliest_import = min(late_dates)
        # Candidate discovery only. Exact per-account pairing and the original
        # notes remain reviewable; date/kind alone never authorizes a deletion.
        candidates = {
            r["correction_transaction_id"]: r
            for r in records["reconciliations"]
            if r["status"] == "posted"
            and not r["statement_id"]
            and datetime.fromisoformat(r["created_at"]) >= earliest_import
        }
        for aid, imported in late.items():
            import_delta = sum((amount for _, amount in imported), Decimal(0))
            corrections = [
                (j, amount)
                for j, amount in per_account[aid]
                if j["transaction_id"] in candidates
            ]
            correction_delta = sum((amount for _, amount in corrections), Decimal(0))
            if corrections and import_delta + correction_delta == 0:
                candidate_transactions.update(
                    j["transaction_id"] for j, _ in corrections
                )
                matched.append(
                    {
                        "account_id": aid,
                        "account_name": accounts[aid]["name"],
                        "currency": accounts[aid]["currency"],
                        "import_delta": str(import_delta),
                        "compensation_delta": str(correction_delta),
                        "import_count": len(imported),
                        "compensation_count": len(corrections),
                    }
                )
    candidate_ids = sorted(candidate_transactions)
    candidate_set = (
        {
            "candidate_set_id": canonical_hash(candidate_ids),
            "transaction_ids": candidate_ids,
            "accounts": matched,
            "requires_review": True,
            "basis": "late_import_and_unbound_reconciliation_exact_native_net_pairing",
        }
        if candidate_ids
        else None
    )
    starts = [j["occurred_at"] for j in journals.values()]
    year_counts = defaultdict(int)
    for day in starts:
        year_counts[day[:4]] += 1
    return {
        "availability": "available",
        "as_of": as_of.isoformat(),
        "summary": {
            **{
                f"posted_{year}_count": count
                for year, count in sorted(year_counts.items())
            },
            "account_count": len(accounts),
            "archived_account_count": sum(
                a["archived_at"] is not None for a in accounts.values()
            ),
            "posted_transaction_count": len(journals),
            "first_transaction_date": min(starts, default=None),
            "last_transaction_date": max(starts, default=None),
            "late_import_account_count": len(late),
        },
        "monthly_coverage": [
            {"period": period, **counts} for period, counts in sorted(monthly.items())
        ],
        "repair_candidate": candidate_set,
        "account_coverage": [
            {
                "account_id": aid,
                "name": a["name"],
                "currency": a["currency"],
                "archived_at": a["archived_at"],
                "opening_balance": a["opening_balance"],
                "opening_balance_as_of": a["opening_balance_as_of"],
                "opening_balance_recorded_at": a["opening_balance_recorded_at"],
                "first_activity": min(
                    (j["occurred_at"] for j, _ in per_account[aid]), default=None
                ),
            }
            for aid, a in accounts.items()
        ],
    }
