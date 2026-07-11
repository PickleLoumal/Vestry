from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.recurring import create_csv_recurring_proposals


async def test_recurring_candidates_use_existing_proposal_card_handlers() -> None:
    calls: list[tuple[str, dict, str, str]] = []

    async def subscription_handler(
        arguments: dict,
        *,
        session_id: str,
        actor: str,
    ) -> dict:
        calls.append(("subscription", arguments, session_id, actor))
        return {
            "proposal_group": {
                "group_id": "grp_subscription",
                "kind": "subscription_change",
                "title": "1 subscription change ready",
                "status": "pending",
                "items": [{}],
            }
        }

    async def installment_handler(
        arguments: dict,
        *,
        session_id: str,
        actor: str,
    ) -> dict:
        calls.append(("installment", arguments, session_id, actor))
        return {
            "proposal_group": {
                "group_id": "grp_installment",
                "kind": "create_installment",
                "title": "1 installment ready",
                "status": "pending",
                "items": [{}],
            }
        }

    now = datetime.now(timezone.utc)
    import_id = UUID("00000000-0000-0000-0000-000000000111")
    session = CsvImportSession(
        id=import_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        status=CsvImportStatus.COMMITTED,
        filename="statement.csv",
        content_type="text/csv",
        file_size_bytes=100,
        file_sha256="a" * 64,
        schema_fingerprint="b" * 64,
        encoding="utf-8",
        delimiter=",",
        header_row=0,
        version=1,
        progress=CsvImportProgress(stage="committed", completed=1, total=1),
        task_id=None,
        counts={"total": 1, "included": 1, "committed": 1},
        mapping={
            "candidate_proposals": {
                "subscriptions": [
                    {
                        "merchant": "Netflix",
                        "cadence": "monthly",
                        "amount": "88",
                        "currency": "HKD",
                        "row_indexes": [0],
                        "confidence": 0.91,
                    }
                ],
                "installments": [
                    {
                        "merchant": "MacBook",
                        "payment_amount": "1000",
                        "total_amount": "12000",
                        "installment_count": 12,
                        "currency": "HKD",
                        "row_indexes": [0],
                        "confidence": 0.82,
                    }
                ],
            }
        },
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000333"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "description": "Netflix",
            "amount": 88,
            "currency": "HKD",
            "account": {"id": "00000000-0000-0000-0000-000000000444"},
            "category": {"id": "00000000-0000-0000-0000-000000000555"},
        },
        confidence=0.9,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=UUID("00000000-0000-0000-0000-000000000666"),
    )

    result = await create_csv_recurring_proposals(
        session=session,
        rows_by_number={1: row},
        handlers={
            "propose_subscription_change": subscription_handler,
            "propose_installment": installment_handler,
        },
    )

    assert [value[0] for value in calls] == ["subscription", "installment"]
    assert calls[0][1]["changes"][0]["action"] == "create"
    assert calls[0][1]["changes"][0]["account_id"].endswith("444")
    assert calls[1][1]["installments_total"] == 12
    assert calls[1][1]["tags"] == ["Fixed Expenses"]
    assert all(value[2] == f"csv-import:{import_id}" for value in calls)
    assert all(value[3] == "owner-1" for value in calls)
    assert [group["group_id"] for group in result.proposal_groups] == [
        "grp_subscription",
        "grp_installment",
    ]
    assert result.warnings == ()

    calls.clear()
    excluded_result = await create_csv_recurring_proposals(
        session=session,
        rows_by_number={
            1: replace(row, decision="exclude", transaction_id=None),
        },
        handlers={
            "propose_subscription_change": subscription_handler,
            "propose_installment": installment_handler,
        },
    )

    assert calls == []
    assert excluded_result.proposal_groups == ()
