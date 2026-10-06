"""Exercise onboarding HTTP writes against PostgreSQL with unavailable FX."""

from __future__ import annotations

import os
import runpy
from datetime import date
from decimal import Decimal
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.support.analysis_runtime import ConstructionOnlyMarketDataProvider
from tests.test_form_onboarding import valid_draft
from vestry.ledger.db import ledger_unit_of_work_scope
from vestry.ledger.models import AccountModel, LedgerModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.onboarding.ledger_apply import LedgerOnboardingApplier
from vestry.onboarding.postgres import PostgresOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires a PostgreSQL test DSN"
)


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_currency", ["CNY", "HKD", "USD"])
@pytest.mark.parametrize("resume_old_draft", [False, True])
async def test_manual_completion_does_not_require_account_valuation(
    existing_currency, resume_old_draft, monkeypatch
):
    engine = create_async_engine(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    owner, other_owner = str(uuid4()), str(uuid4())
    market = ConstructionOnlyMarketDataProvider()
    fx = AsyncMock(return_value={})
    monkeypatch.setattr(market, "get_historical_fx_pair_rates", fx)
    service = OnboardingService(
        repository=PostgresOnboardingRepository(),
        applier=LedgerOnboardingApplier(
            account_repository_factory=partial(
                LedgerAccountRepository, market_data_provider=market
            )
        ),
    )
    app = FastAPI()
    app.include_router(onboarding.router, prefix="/onboarding")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=owner,
        username="onboarding-fx",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="session",
    )
    app.dependency_overrides[onboarding.get_onboarding_service] = lambda: service
    app.dependency_overrides[onboarding.get_csv_import_service] = object
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False) as db:
                    with ledger_unit_of_work_scope(db):
                        if resume_old_draft:
                            for table in ("user_onboarding", "user_financial_profiles"):
                                await db.execute(
                                    text(
                                        f"CREATE TEMP TABLE {table} "
                                        f"(LIKE public.{table} INCLUDING ALL) "
                                        "ON COMMIT DROP"
                                    )
                                )
                            await db.execute(
                                text(
                                    "ALTER TABLE pg_temp.user_financial_profiles "
                                    "ADD COLUMN age_band varchar(16) NOT NULL, "
                                    "ADD COLUMN employment_status varchar(32) NOT NULL"
                                )
                            )
                        ledger = LedgerModel(
                            name="Onboarding",
                            owner_user_id=owner,
                            reporting_currency="HKD",
                        )
                        other_ledger = LedgerModel(
                            name="Other owner",
                            owner_user_id=other_owner,
                            reporting_currency="CNY",
                        )
                        db.add_all([ledger, other_ledger])
                        await db.flush()
                        existing = AccountModel(
                            ledger_id=ledger.id,
                            name="Existing",
                            type="asset",
                            currency=existing_currency,
                            opening_balance=Decimal("7"),
                            opening_balance_as_of=date(2026, 10, 1),
                        )
                        unrelated = AccountModel(
                            ledger_id=other_ledger.id,
                            name="test",
                            type="asset",
                            currency="CNY",
                            opening_balance=Decimal("99"),
                            opening_balance_as_of=date(2026, 10, 1),
                        )
                        db.add_all([existing, unrelated])
                        await db.flush()
                        draft = valid_draft()
                        draft.update(
                            preferred_name="FG",
                            reporting_currency="CNY",
                            average_monthly_take_home_income="0",
                            average_monthly_all_in_expenses="0",
                            accounts=[
                                {
                                    "name": "test",
                                    "currency_code": "CNY",
                                    "opening_balance": "1",
                                    "card_last4": "1234",
                                },
                                {
                                    "name": "Existing",
                                    "currency_code": existing_currency,
                                    "opening_balance": "7",
                                },
                            ],
                        )
                        async with httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app),
                            base_url="http://test",
                        ) as client:
                            started = await client.post("/onboarding/start")
                            assert started.status_code == 200
                            saved = await client.put(
                                "/onboarding/draft",
                                json={
                                    "expected_version": started.json()["version"],
                                    "current_step": "review",
                                    "draft": {
                                        **draft,
                                        **(
                                            {
                                                "age_band": "25_34",
                                                "employment_status": "employed",
                                            }
                                            if resume_old_draft
                                            else {}
                                        ),
                                    },
                                },
                            )
                            assert saved.status_code == 200
                            if resume_old_draft:
                                migration = runpy.run_path(
                                    str(
                                        Path(__file__).parents[1] / "alembic/versions/"
                                        "20261005_0108_remove_onboarding_demographics.py"
                                    )
                                )

                                def upgrade(sync_connection):
                                    with Operations.context(
                                        MigrationContext.configure(sync_connection)
                                    ):
                                        migration["upgrade"]()

                                await connection.run_sync(upgrade)
                                saved = await client.get("/onboarding/state")
                                assert saved.json()["draft"] == draft
                            payload = {"expected_version": saved.json()["version"]}
                            completed = await client.post(
                                "/onboarding/complete", json=payload
                            )
                            assert completed.status_code == 200, completed.text
                            retry = await client.post(
                                "/onboarding/complete", json=payload
                            )
                            assert retry.status_code == 200
                            assert retry.json()["idempotent_retry"] is True
                            state = (await client.get("/onboarding/state")).json()
                        assert state["status"] == "completed"
                        assert state["draft"] == draft
                        assert (
                            await db.scalar(
                                text(
                                    "SELECT preferred_name "
                                    "FROM user_financial_profiles "
                                    "WHERE owner_user_id=:owner"
                                ),
                                {"owner": owner},
                            )
                            == "FG"
                        )
                        assert set(
                            state["completion_entity_ids_by_type"]["accounts"]
                        ) == {
                            str(row.id)
                            for row in (
                                await db.execute(
                                    select(AccountModel).where(
                                        AccountModel.ledger_id == ledger.id
                                    )
                                )
                            ).scalars()
                        }
                        assert (
                            len(state["completion_entity_ids_by_type"]["accounts"]) == 2
                        )
                        identities = LedgerAccountRepository(
                            owner_user_id=owner, market_data_provider=market
                        )
                        assert await identities.get_account_identities([]) == []
                        assert [
                            row["id"]
                            for row in await identities.get_account_identities(
                                [str(existing.id), str(unrelated.id), str(existing.id)]
                            )
                        ] == [str(existing.id)]
                        created = await db.scalar(
                            select(AccountModel).where(
                                AccountModel.ledger_id == ledger.id,
                                AccountModel.name == "test",
                            )
                        )
                        assert created.opening_balance == Decimal("1")
                        assert created.currency == "CNY"
                        assert created.card_last4 == "1234"
                        await db.refresh(existing)
                        await db.refresh(unrelated)
                        await db.refresh(ledger)
                        assert existing.opening_balance == Decimal("7")
                        assert unrelated.opening_balance == Decimal("99")
                        assert ledger.reporting_currency == "CNY"
                        assert (
                            await db.scalar(
                                text(
                                    "SELECT average_monthly_take_home_income FROM "
                                    "user_financial_baselines "
                                    "WHERE owner_user_id=:owner"
                                ),
                                {"owner": owner},
                            )
                            == 0
                        )
                        fx.assert_not_awaited()
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()
