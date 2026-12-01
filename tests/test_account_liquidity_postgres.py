"""Financial classification persistence against rollback-only PostgreSQL data."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_database import relational_session
from vestry.agents.quant.overview_period import QuantOverviewPeriodReader
from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import MonthlyCashFlow, RunwayMetric
from vestry.ledger.db import ledger_unit_of_work_scope
from vestry.ledger.models import AccountModel, LedgerModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires a PostgreSQL test DSN"
)
DAY = date(2026, 9, 14)


@pytest.mark.asyncio
async def test_classification_survives_rename_and_defaults_to_liquid(monkeypatch):
    engine = create_async_engine(
        os.environ["VESTRY_TEST_POSTGRES_DSN"].replace(
            "postgresql://", "postgresql+asyncpg://", 1
        )
    )
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(
                    bind=connection, expire_on_commit=False
                ) as session:
                    with ledger_unit_of_work_scope(session):
                        owner = f"classification-test-{uuid4().hex}"
                        ledger = LedgerModel(
                            name="Classification",
                            owner_user_id=owner,
                            reporting_currency="HKD",
                        )
                        session.add(ledger)
                        await session.flush()
                        accounts = [
                            AccountModel(
                                ledger_id=ledger.id,
                                name=name,
                                type=kind,
                                currency="HKD",
                                opening_balance=Decimal(amount),
                                opening_balance_as_of=DAY,
                                created_at=datetime(2026, 1, 1, tzinfo=UTC),
                                is_liquid=liquidity,
                                debt_class=None,
                                include_in_net_worth=included,
                            )
                            for name, kind, amount, liquidity, included in [
                                (
                                    "香港滙豐定期存款",
                                    "asset",
                                    "31000",
                                    False,
                                    True,
                                ),
                                ("OKX", "asset", "1000", True, True),
                                ("Card surplus", "credit_card", "500", False, True),
                                ("Debt", "credit_card", "-100", False, True),
                                ("Overdraft", "asset", "-25", True, True),
                                ("Excluded", "asset", "250", True, False),
                                ("Empty", "asset", "0", True, True),
                            ]
                        ]
                        session.add_all(accounts)
                        await session.flush()
                        repo = LedgerAnalyticsRepository(
                            ledger_id=str(ledger.id),
                            owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        )
                        writes = LedgerAccountRepository(
                            ledger_id=str(ledger.id),
                            owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        )
                        monkeypatch.setattr(repo, "_today", lambda: DAY)
                        for name in (
                            "香港滙豐定期存款",
                            "HSBC time deposit",
                            "Unlocked savings",
                        ):
                            await writes.update_account(str(accounts[0].id), name=name)
                            result = await repo.get_net_worth(as_of=DAY, exact=True)
                            assert result["total_assets"] == Decimal("32500")
                            assert result["total_liabilities"] == Decimal("125")
                            assert result["financial_structure"][
                                "liquid_assets"
                            ] == Decimal("1000")
                            positions = {p["name"]: p for p in result["positions"]}
                            assert "Excluded" not in positions
                            assert "Empty" in positions
                            assert positions["Overdraft"]["account_type"] == "asset"
                            assert positions["Overdraft"]["liability_amount"] == 25
                            assert (
                                positions["Overdraft"]["net_worth_contribution"] == -25
                            )
                            assert not positions["Overdraft"][
                                "included_in_liquid_assets"
                            ]
                            assert (
                                positions["Card surplus"]["account_type"]
                                == "credit_card"
                            )
                            assert positions["Card surplus"]["asset_amount"] == 500
                            assert not positions["Card surplus"][
                                "included_in_liquid_assets"
                            ]
                            for field, total in (
                                ("asset_amount", "total_assets"),
                                ("liability_amount", "total_liabilities"),
                                ("net_worth_contribution", "net_worth"),
                            ):
                                assert (
                                    sum(p[field] for p in positions.values())
                                    == result[total]
                                )
                            goal = await repo.get_goal_assessment_basis(
                                position_dates=[DAY],
                                flow_start_date=None,
                                flow_end_date=None,
                                flow_buckets=(),
                            )
                            assert goal["positions"][DAY]["financial_structure"][
                                "liquid_assets"
                            ] == Decimal("1000")
                        for classification, expected in (
                            (True, Decimal("32000")),
                            (False, Decimal("1000")),
                        ):
                            await writes.update_account(
                                str(accounts[0].id), is_liquid=classification
                            )
                            result = await repo.get_net_worth(as_of=DAY, exact=True)
                            assert (
                                result["financial_structure"]["liquid_assets"]
                                == expected
                            )
                            published = await repo.get_net_worth(as_of=DAY)
                            assert published["financial_structure"][
                                "liquid_assets"
                            ] == float(expected)
                            positions = await repo.get_position_series(
                                position_dates=[DAY]
                            )
                            assert positions["positions"][DAY]["financial_structure"][
                                "liquid_assets"
                            ] == float(expected)
                            matrix = await repo.get_category_month_matrix(months=1)
                            assert matrix["cash_series"] == [float(expected)]
                            overview = await QuantOverviewPeriodReader(repo).read(
                                start_date=DAY, end_date=DAY
                            )
                            assert overview.liquid_assets is not None
                            assert overview.liquid_assets.current == float(expected)
                        created = await writes.create_account(
                            name="Unknown", currency_code="HKD", business_date=DAY
                        )
                        assert created["is_liquid"] is True
                        assert "liquidity_class" not in created
                        accounts[-1].is_system = True
                        await session.flush()
                        system_id = str(accounts[-1].id)
                        assert (
                            await writes.update_account(system_id, is_liquid=False)
                        )["is_liquid"] is False
                        assert (
                            await writes.update_account(
                                system_id, name="Forbidden", is_liquid=True
                            )
                            is None
                        )
                        await session.refresh(accounts[-1])
                        assert accounts[-1].is_liquid is False
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_net_worth_report_preserves_minor_units_from_postgres():
    amount = Decimal("90071992547409.91")
    async with relational_session() as session:
        with ledger_unit_of_work_scope(session):
            owner = f"exact-net-worth-{uuid4().hex}"
            ledger = LedgerModel(
                name="Precision", owner_user_id=owner, reporting_currency="HKD"
            )
            session.add(ledger)
            await session.flush()
            session.add(
                AccountModel(
                    ledger_id=ledger.id,
                    name="Cash",
                    type="asset",
                    currency="HKD",
                    opening_balance=amount,
                    opening_balance_as_of=DAY,
                    is_liquid=True,
                    include_in_net_worth=True,
                    created_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
            await session.flush()
            repo = LedgerAnalyticsRepository(
                ledger_id=str(ledger.id),
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            snapshot = await repo.get_net_worth(as_of=DAY, exact=True)
            report = build_report(
                expenses=[],
                incomes=[],
                cash_flow=MonthlyCashFlow.from_rows([]),
                burn_stats=dict.fromkeys(("mean", "median", "std", "mad"), 0.0),
                runway=RunwayMetric.unavailable(),
                tx_count=0,
                reporting_currency="HKD",
                net_worth=snapshot,
            )
            published = report.model_dump(mode="json")["metrics"]["net_worth"]
            for value in (
                published["total_assets"],
                published["net_worth"],
                published["assets_breakdown"][0]["value"],
                published["financial_structure"]["liquid_assets"],
            ):
                assert value == str(amount)
