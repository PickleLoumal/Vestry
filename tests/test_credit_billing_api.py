from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from vestry.presentation.dependencies.auth import AdminPrincipal
from vestry.presentation.routers import admin_credit_billing
from vestry.presentation.routers.admin_credit_billing import (
    ProviderStatementRequest,
)


def test_deepseek_uses_platform_billing_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin_credit_billing.settings,
        "deepseek_provider_account_id",
        "deepseek-platform-account",
    )
    monkeypatch.setattr(
        admin_credit_billing.settings,
        "deepseek_provider_billing_timezone",
        "Asia/Shanghai",
    )

    assert admin_credit_billing._provider_defaults("deepseek") == (
        "deepseek-platform-account",
        "Asia/Shanghai",
    )


@pytest.mark.asyncio
async def test_statement_import_normalizes_decimal_usd_without_float(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    async def record(draft, *, imported_by: str):
        captured["draft"] = draft
        captured["imported_by"] = imported_by
        statement_id = uuid4()
        return {
            "id": statement_id,
            "provider": draft.provider,
            "provider_account_id": draft.provider_account_id,
            "billing_timezone": draft.billing_timezone,
            "period_start": draft.period_start,
            "period_end": draft.period_end,
            "external_statement_id": draft.external_statement_id,
            "revision": draft.revision,
            "source_digest": draft.source_digest,
            "status": "active",
            "supersedes_statement_id": None,
            "superseded_at": None,
            "gross_cost_usd_ticks": draft.gross_cost_usd_ticks,
            "provider_credit_usd_ticks": draft.provider_credit_usd_ticks,
            "net_cost_usd_ticks": draft.net_cost_usd_ticks,
            "currency": draft.currency,
            "payload_hash": draft.payload_hash,
            "metadata": {},
            "imported_by": imported_by,
            "created_at": datetime.now(timezone.utc),
            "lines": [
                {
                    "id": uuid4(),
                    "statement_id": statement_id,
                    **line.hash_payload(),
                    "created_at": datetime.now(timezone.utc),
                }
                for line in draft.lines
            ],
            "inserted": True,
        }

    monkeypatch.setattr(
        admin_credit_billing,
        "record_provider_billing_statement",
        record,
    )
    response = await admin_credit_billing.import_provider_statement(
        ProviderStatementRequest(
            provider="voyage",
            period_start=date(2026, 7, 1),
            period_end=date(2026, 7, 31),
            external_statement_id="voyage-2026-07",
            source_digest="a" * 64,
            lines=[
                {
                    "external_line_id": "invoice-total",
                    "usage_kind": "embedding",
                    "input_type": "query",
                    "gross_cost_usd": Decimal("0.1200000000"),
                    "provider_credit_usd": Decimal("0.1000000000"),
                    "net_cost_usd": Decimal("0.0200000000"),
                }
            ],
        ),
        AdminPrincipal(sub="admin", via="cookie"),
    )

    assert captured["draft"].gross_cost_usd_ticks == 1_200_000_000
    assert captured["draft"].provider_credit_usd_ticks == 1_000_000_000
    assert captured["draft"].net_cost_usd_ticks == 200_000_000
    assert captured["imported_by"] == "admin"
    assert response.gross_cost_usd == "0.1200000000"
    assert response.provider_credit_usd == "0.1000000000"
    assert response.net_cost_usd == "0.0200000000"


@pytest.mark.asyncio
async def test_reconciliation_keeps_provider_credit_out_of_gross_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def load(**_kwargs):
        return {
            "provider": "voyage",
            "provider_account_id": "voyage-platform-default",
            "billing_timezone": "UTC",
            "period_start": "2026-07-01",
            "period_end": "2026-07-31",
            "occurred_from": "2026-07-01T00:00:00+00:00",
            "occurred_to": "2026-08-01T00:00:00+00:00",
            "status": "matched",
            "receipt_count": 10,
            "statement_count": 1,
            "pending_attempt_count": 0,
            "uncertain_attempt_count": 0,
            "total_tokens": 1_000_000,
            "shadow_credit_microcredits": 48_000_000,
            "metered_gross_cost_usd_ticks": 1_200_000_000,
            "statement_gross_cost_usd_ticks": 1_200_000_000,
            "provider_credit_usd_ticks": 1_000_000_000,
            "statement_net_cost_usd_ticks": 200_000_000,
            "gross_delta_usd_ticks": 0,
            "tolerance_usd_ticks": 1_000_000,
            "breakdown": [
                {
                    "model": "voyage-finance-2",
                    "usage_kind": "embedding",
                    "input_type": "query",
                    "billing_scope": "user",
                    "receipt_count": 10,
                    "total_tokens": 1_000_000,
                    "gross_cost_usd_ticks": 1_200_000_000,
                    "shadow_credit_microcredits": 48_000_000,
                }
            ],
            "statements": [
                {
                    "id": uuid4(),
                    "provider_account_id": "voyage-platform-default",
                    "billing_timezone": "UTC",
                    "period_start": "2026-07-01",
                    "period_end": "2026-07-31",
                    "external_statement_id": "voyage-2026-07",
                    "revision": 1,
                    "source_digest": "a" * 64,
                    "supersedes_statement_id": None,
                    "gross_cost_usd_ticks": 1_200_000_000,
                    "provider_credit_usd_ticks": 1_000_000_000,
                    "net_cost_usd_ticks": 200_000_000,
                    "imported_by": "admin",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "lines": [
                        {
                            "id": uuid4(),
                            "statement_id": uuid4(),
                            "external_line_id": "invoice-total",
                            "model": "voyage-finance-2",
                            "usage_kind": "embedding",
                            "input_type": "query",
                            "gross_cost_usd_ticks": 1_200_000_000,
                            "provider_credit_usd_ticks": 1_000_000_000,
                            "net_cost_usd_ticks": 200_000_000,
                            "metadata": {},
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        }
                    ],
                }
            ],
        }

    monkeypatch.setattr(
        admin_credit_billing,
        "load_provider_reconciliation",
        load,
    )
    response = await admin_credit_billing.get_provider_reconciliation(
        provider="voyage",
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        provider_account_id=None,
        billing_timezone=None,
    )

    assert response.status == "matched"
    assert response.metered_gross_cost_usd == "0.1200000000"
    assert response.provider_credit_usd == "0.1000000000"
    assert response.statement_net_cost_usd == "0.0200000000"
    assert response.gross_delta_usd == "0.0000000000"
    assert response.breakdown[0].input_type == "query"
    assert response.breakdown[0].shadow_credit_microcredits == 48_000_000
    assert response.statements[0].external_statement_id == "voyage-2026-07"
