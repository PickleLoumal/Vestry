"""Automatic approval through the production ledger writer on isolated PostgreSQL."""

import asyncio
import os
from uuid import UUID

import pytest
from sqlalchemy import delete, func, select

from tests.support.vql_commands import command_harness
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.proposals import ProposalService
from vestry.ledger.db import session_scope
from vestry.ledger.models import CurrentTransactionModel, ProposalApprovalPreferencesORM
from vestry.ledger.repositories.proposal_store import PostgresProposalStore

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def cleanup(actor):
    async with session_scope() as session:
        await session.execute(
            delete(ProposalApprovalPreferencesORM).where(
                ProposalApprovalPreferencesORM.actor == actor
            )
        )


@pytest.mark.asyncio
async def test_real_tool_auto_executes_and_replays_once_then_revokes(
    card_case, monkeypatch
):
    c = card_case
    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "postgres")
    provider = c["transactions"]._market_data_provider
    service = command_service.build_proposal_service(market_data_provider=provider)
    _, handlers = command_harness(service, market_data_provider=provider)
    try:
        grant = await service.set_approval_mode(actor=c["owner"], mode="approve_for_me")
        args = {
            "rows": [
                {
                    "type": "expense",
                    "amount": 10,
                    "currency": "HKD",
                    "description": "Auto approval regression",
                    "date": "2026-10-03",
                    "source_account_id": c["cash"],
                    "category_id": c["expense_category"],
                    "tags": ["Daily Expenses"],
                }
            ]
        }
        result = await handlers["transaction.insert"](
            args, session_id="auto-regression", actor=c["owner"]
        )
        group = result["proposal_group"]
        assert group["status"] == "approved", result
        assert group["approval_grant"]["grant_id"] == grant.grant_id
        assert group["items"][0]["execution_result"]
        replay = command_service.build_proposal_service(market_data_provider=provider)
        assert (
            await replay.get_group_document(group["group_id"], actor=c["owner"])
        ).approval_grant == grant
        await asyncio.gather(
            *[
                replay.approve_all(
                    group["group_id"], actor=c["owner"], expected_version=1
                )
                for _ in range(3)
            ]
        )
        async with session_scope() as session:
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(CurrentTransactionModel)
                    .where(CurrentTransactionModel.ledger_id == c["ledger"])
                )
                == 1
            )
        await replay.set_approval_mode(actor=c["owner"], mode="manual")
        pending = await handlers["transaction.insert"](
            args, session_id="auto-regression", actor=c["owner"]
        )
        assert pending["proposal_group"]["status"] == "pending"
        assert (
            await replay.get_approval_preferences(actor=str(UUID(int=0)))
        ).mode == "manual"
    finally:
        await cleanup(c["owner"])


@pytest.mark.asyncio
async def test_revocation_waits_for_admitted_approval_and_blocks_next(card_case):
    c = card_case
    started, finish = (asyncio.Event(), asyncio.Event())

    async def executor(_):
        started.set()
        await finish.wait()
        return {"saved": True}

    service = ProposalService(
        store=PostgresProposalStore(), executors={"change": executor}
    )
    try:
        await service.set_approval_mode(actor=c["owner"], mode="approve_for_me")
        args = {
            "session_id": "race",
            "actor": c["owner"],
            "title": "Race",
            "summary": "",
            "entries": [{"action_type": "change", "payload": {}, "summary": ""}],
        }
        creation = asyncio.create_task(service.create_group(**args))
        await asyncio.wait_for(started.wait(), 5)
        revoke = asyncio.create_task(
            service.set_approval_mode(actor=c["owner"], mode="manual")
        )
        await asyncio.sleep(0.05)
        assert not revoke.done()
        finish.set()
        assert (await asyncio.wait_for(creation, 5)).status == "approved"
        assert (await asyncio.wait_for(revoke, 5)).mode == "manual"
        assert (await service.create_group(**args)).status == "pending"
    finally:
        finish.set()
        await cleanup(c["owner"])


@pytest.mark.asyncio
async def test_failed_auto_batch_rolls_back_ledger_and_preserves_proposal(card_case):
    c = card_case

    async def executor(payload):
        await c["transactions"].create(
            {
                "type": "expense",
                "amount": "10",
                "currency": "HKD",
                "description": "Rollback regression",
                "date": "2026-10-03",
                "source_account_id": c["cash"],
                "tags": ["Daily Expenses"],
            }
        )
        if payload.get("fail"):
            raise ValueError("regression rollback")
        return {"saved": True}

    service = ProposalService(
        store=PostgresProposalStore(), executors={"change": executor}
    )
    try:
        await service.set_approval_mode(actor=c["owner"], mode="approve_for_me")
        doc = await service.create_group(
            session_id="rollback",
            actor=c["owner"],
            title="Rollback",
            summary="",
            entries=[
                {"action_type": "change", "payload": {"fail": fail}, "summary": ""}
                for fail in (False, True)
            ],
        )
        assert doc.status == "pending"
        assert doc.automatic_approval_error
        assert all(item.execution_result is None for item in doc.items)
        async with session_scope() as session:
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(CurrentTransactionModel)
                    .where(CurrentTransactionModel.ledger_id == c["ledger"])
                )
                == 0
            )
    finally:
        await cleanup(c["owner"])
