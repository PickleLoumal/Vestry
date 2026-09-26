from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.goal_funding_actions import GoalFundingActionService
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    LedgerModel,
    TransactionAggregateModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL Goal integration.",
)


@pytest.fixture(autouse=True)
async def _dispose_shared_engine_after_test():
    yield
    await close_ledger_engine()


async def test_virtual_goal_funding_lifecycle_preserves_money_and_visibility() -> None:
    """Bind, contribute, release, and archive one canonical virtual account."""

    owner_user_id = f"goal-funding-integration-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                source = AccountModel(
                    ledger_id=ledger_id,
                    name="HSBC Savings integration",
                    type="asset",
                    currency="HKD",
                    opening_balance=Decimal("3000.00"),
                    # The opening snapshot is the prior day's closing balance;
                    # today's Goal transfer must therefore move that money.
                    opening_balance_as_of=date.today() - timedelta(days=1),
                )
                db.add(source)
                await db.flush()
                source_id = str(source.id)

            analytics = LedgerAnalyticsRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            before = await analytics.get_net_worth()

            goals = LedgerGoalRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            created = await goals.create(
                {
                    "idempotency_key": f"goal-create-{uuid.uuid4()}",
                    "definition": {
                        "title": "Emergency reserve integration",
                        "effective_from": date.today().isoformat(),
                        "factors": [],
                        "funding_plan": {
                            "currency": "HKD",
                            "target_amount": "3000.00",
                        },
                    },
                }
            )
            bound = await goals.bind_funding(
                created["id"],
                {
                    "funding_mode": "virtual",
                    "expected_state": {
                        "definition_revision_id": created["definition"]["id"],
                        "lifecycle_state": created["lifecycle_state"],
                        "funding_binding_revision": None,
                    },
                    "idempotency_key": f"goal-bind-{uuid.uuid4()}",
                },
            )
            assert bound is not None
            funding_service = GoalFundingActionService(
                goal_repository=goals,
                account_repository=LedgerAccountRepository(
                    owner_user_id=owner_user_id,
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                ),
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            quote = await funding_service.quote_transfer(
                goal_id=created["id"],
                direction="contribution",
                counterparty_account_id=source_id,
                amount=Decimal("3000.00"),
            )
            result = await funding_service.execute_transfer(
                quote.write_payload,
                idempotency_key=f"goal-contribution-{uuid.uuid4()}",
            )

            source_after = await LedgerAccountRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).get_account_by_id(source_id)
            goal_after = await goals.get_by_id(created["id"])
            after = await analytics.get_net_worth()

            assert result is not None
            assert result["transaction"]["source_account_id"] == source_id
            assert source_after is not None
            assert source_after["current_balance"] == 0.0
            assert goal_after is not None
            assert Decimal(str(goal_after["funding"]["current_amount"])) == Decimal(
                "3000.00"
            )
            assert before["net_worth"] == 3000.0
            assert after["net_worth"] == before["net_worth"]

            funding_account_id = str(goal_after["funding"]["funding_account"]["id"])
            release_quote = await funding_service.quote_transfer(
                goal_id=created["id"],
                direction="release",
                counterparty_account_id=source_id,
                amount=Decimal("3000.00"),
            )
            release_result = await funding_service.execute_transfer(
                release_quote.write_payload,
                idempotency_key=f"goal-release-{uuid.uuid4()}",
            )
            source_released = await LedgerAccountRepository(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ).get_account_by_id(source_id)
            after_release = await analytics.get_net_worth()

            assert release_result["transaction"]["destination_account_id"] == source_id
            assert source_released is not None
            assert source_released["current_balance"] == 3000.0
            assert Decimal(
                str(release_result["goal"]["funding"]["current_amount"])
            ) == Decimal("0.00")
            assert after_release["net_worth"] == before["net_worth"]

            archive_preview = await funding_service.preview_archive(
                goal_id=created["id"],
                replacement_account_ids={},
            )
            assert archive_preview.preview.can_archive is True
            assert archive_preview.write_payload is not None
            archived = await funding_service.execute_archive(
                archive_preview.write_payload,
                idempotency_key=f"goal-archive-{uuid.uuid4()}",
            )

            assert archived["lifecycle_state"] == "archived"
            assert (
                await LedgerAccountRepository(
                    owner_user_id=owner_user_id,
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                ).get_account_by_id(funding_account_id)
                is None
            )
            assert (await analytics.get_net_worth())["net_worth"] == before["net_worth"]
        finally:
            if ledger_id is not None:
                async with session_scope() as db:
                    await db.execute(
                        delete(TransactionAggregateModel).where(
                            TransactionAggregateModel.ledger_id == ledger_id
                        )
                    )
                    await db.execute(
                        delete(JournalEntryModel).where(
                            JournalEntryModel.ledger_id == ledger_id
                        )
                    )
                    await db.execute(
                        delete(LedgerModel).where(LedgerModel.id == ledger_id)
                    )
