"""Real transaction isolation, approval and backfill invariants on synthetic ledgers."""

import asyncio
import copy
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.ledger_history_action import (
    LedgerHistoryPreviewReference,
    LedgerHistoryReadRequest,
    load_ledger_history_preview,
    prepare_ledger_history,
    read_ledger_history,
)
from vestry.application.services.ledger_history_repair import LedgerHistoryRepairService
from vestry.application.services.proposals import ProposalService
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountBalanceObservationModel, AccountModel
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.orchestrator.tool_result_store import FileToolResultStore

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
DAY = date(2026, 10, 3)


async def prepared(c, tmp_path):
    provider = c["transactions"]._market_data_provider
    svc = LedgerHistoryRepairService(
        str(c["ledger"]), owner_user_id=c["owner"], market_data_provider=provider
    )
    store = FileToolResultStore(base_dir=tmp_path)
    sid = str(uuid4())
    preview = await read_ledger_history(
        LedgerHistoryReadRequest(as_of=DAY, coverage_start=date(2026, 9, 1)),
        owner=c["owner"],
        session_id=sid,
        market_data_provider=provider,
        store=store,
    )
    service = ProposalService(
        store=PostgresProposalStore(), executors={"repair_ledger_history": svc.execute}
    )
    prepared = await prepare_ledger_history(
        LedgerHistoryPreviewReference(preview_ref=preview["preview_ref"]),
        owner=c["owner"],
        session_id=sid,
        store=store,
    )
    from vestry.application.services.ledger_commands.context import (
        CommandRequestContext,
    )
    from vestry.application.services.ledger_commands.service import submit_proposal

    result = await submit_proposal(
        prepared,
        proposal_service=service,
        context=CommandRequestContext(sid, c["owner"]),
        approval_grant_id=None,
    )
    return (svc, service, preview, result["proposal_group"])


async def balances(c):
    async with session_scope() as session:
        accounts = list(
            (
                await session.scalars(
                    select(AccountModel).where(
                        AccountModel.ledger_id == c["ledger"],
                        AccountModel.is_system.is_(False),
                    )
                )
            ).all()
        )
        return await compute_account_balances(
            session=session, ledger_id=c["ledger"], accounts=accounts, as_of=DAY
        )


async def test_preview_reference_uses_the_runtime_result_session(card_case, tmp_path):
    store = FileToolResultStore(base_dir=tmp_path)
    sid = str(uuid4())
    result = await read_ledger_history(
        LedgerHistoryReadRequest(as_of=DAY, coverage_start=date(2026, 9, 1)),
        owner=card_case["owner"],
        session_id=sid,
        market_data_provider=card_case["transactions"]._market_data_provider,
        store=store,
    )
    reference = LedgerHistoryPreviewReference(preview_ref=result["preview_ref"])
    fetched = store.fetch(
        session_id=sid, reference_id=reference.preview_ref, view="full"
    )["value"]
    assert fetched["owner"] == card_case["owner"]
    assert fetched["preview"]["verification"]["rollback_verified"]
    loaded = await load_ledger_history_preview(
        reference, owner=card_case["owner"], session_id=sid, store=store
    )
    assert loaded == fetched["preview"]
    with pytest.raises(ValueError, match="owner and session"):
        await load_ledger_history_preview(
            reference, owner=str(uuid4()), session_id=sid, store=store
        )


async def test_repair_approval_and_backfill_preserve_balances(card_case, tmp_path):
    c = card_case
    before = await balances(c)
    svc, service, preview, group = await prepared(c, tmp_path)
    assert preview["preview"]["verification"]["rollback_verified"]
    assert before == await balances(c)
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountBalanceObservationModel)
                .where(AccountBalanceObservationModel.ledger_id == c["ledger"])
            )
            == 0
        )
    approved = await service.approve_all(
        group["group_id"], actor=c["owner"], expected_version=group["version"]
    )
    assert approved.status == "approved"
    repeated = await service.approve_all(
        group["group_id"], actor=c["owner"], expected_version=group["version"]
    )
    assert repeated.version == approved.version
    assert before == await balances(c)
    payload = {
        "type": "income",
        "amount": "100",
        "currency": "HKD",
        "source_account_id": c["cash"],
        "date": "2026-09-05",
        "description": "Historical balance fact",
        "exclude_from_budget": True,
        "exclude_from_ei": True,
        "sources": [
            {
                "provider": "fixture",
                "external_id": str(uuid4()),
                "record_kind": "balance_adjustment",
            }
        ],
        "balance_effect": "backfill",
    }
    await c["transactions"].create(payload)
    assert (await c["transactions"].create(payload))["idempotent_replay"]
    assert before == await balances(c)
    with pytest.raises(RuntimeError, match="caller-owned unit of work"):
        await svc.execute(preview["preview"]["plan"])


async def test_stale_approval_rolls_back_all_openings(card_case, tmp_path):
    c = card_case
    svc, service, _preview, group = await prepared(c, tmp_path)
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(c["cash"]))
        cash.opening_balance += Decimal("1")
    before = await svc.snapshot(as_of=DAY)
    with pytest.raises(ValueError, match="Ledger changed"):
        await service.approve_all(
            group["group_id"], actor=c["owner"], expected_version=group["version"]
        )
    assert (await svc.snapshot(as_of=DAY))["source_revision"] == before[
        "source_revision"
    ]


async def test_tampered_opening_never_executes(card_case, tmp_path):
    c = card_case
    _svc, service, preview, _ = await prepared(c, tmp_path)
    plan = copy.deepcopy(preview["preview"]["plan"])
    plan["accounts"][0]["opening_after"] = "999999"
    doc = await service.create_single_item_group(
        session_id=str(uuid4()),
        actor=c["owner"],
        action_type="repair_ledger_history",
        title="Tampered fixture",
        summary="Test",
        payload=plan,
    )
    before = await balances(c)
    with pytest.raises(ValueError, match="modified"):
        await service.approve_all(
            doc.group_id, actor=c["owner"], expected_version=doc.version
        )
    assert before == await balances(c)


async def test_failed_rehearsal_rolls_back_even_after_writer_runs(
    card_case, monkeypatch
):
    c = card_case
    svc = LedgerHistoryRepairService(
        str(c["ledger"]),
        owner_user_id=c["owner"],
        market_data_provider=c["transactions"]._market_data_provider,
    )
    before = await svc.snapshot(as_of=DAY)
    original = svc._commit

    async def fail_after_write(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("injected after write")

    monkeypatch.setattr(svc, "_commit", fail_after_write)
    with pytest.raises(RuntimeError, match="injected"):
        await svc.preview(
            as_of=DAY,
            coverage_start=date(2026, 9, 1),
            expected_source_revision=before["source_revision"],
        )
    assert (await svc.snapshot(as_of=DAY))["source_revision"] == before[
        "source_revision"
    ]


async def test_backdated_reconciliation_uses_selected_date_not_todays_balance(
    card_case,
):
    c = card_case
    await c["transactions"].create(
        {
            "type": "income",
            "category_id": c["income_category"],
            "amount": "100",
            "currency": "HKD",
            "source_account_id": c["cash"],
            "date": "2026-10-01",
            "description": "Later income",
        }
    )
    svc = AccountReconciliationService(
        owner_user_id=c["owner"],
        market_data_provider=c["transactions"]._market_data_provider,
    )
    snap = await svc.get_target_balance_snapshot(
        account_id=c["cash"], as_of=date(2026, 9, 25)
    )
    assert Decimal(snap.current_balance) == Decimal("5000")
    result = await svc.apply_target_balance(
        account_id=c["cash"],
        target_balance="5050",
        currency="HKD",
        expected_current_balance=snap.current_balance,
        expected_source_revision=snap.source_revision,
        idempotency_key=str(uuid4()),
        transaction_date=date(2026, 9, 25),
        notes=None,
        trigger_source="test",
    )
    assert Decimal(str(result["reconciliation"]["difference_amount"])) == Decimal("50")
    assert (await balances(c))[UUID(c["cash"])] == Decimal("5150")


async def test_cancelled_rehearsal_rolls_back_after_writer(card_case, monkeypatch):
    c = card_case
    svc = LedgerHistoryRepairService(
        str(c["ledger"]),
        owner_user_id=c["owner"],
        market_data_provider=c["transactions"]._market_data_provider,
    )
    before = await svc.snapshot(as_of=DAY)
    apply = svc._commit

    async def cancelled(*args, **kwargs):
        await apply(*args, **kwargs)
        raise asyncio.CancelledError()

    monkeypatch.setattr(svc, "_commit", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await svc.preview(
            as_of=DAY,
            coverage_start=date(2026, 9, 1),
            expected_source_revision=before["source_revision"],
        )
    assert (await svc.snapshot(as_of=DAY))["source_revision"] == before[
        "source_revision"
    ]


async def test_stale_batch_void_rolls_back_earlier_rows(card_case):
    c = card_case
    transactions = []
    for amount in ("10", "20"):
        result = await c["transactions"].create(
            {
                "type": "expense",
                "category_id": c["expense_category"],
                "tags": ["Daily Expenses"],
                "amount": amount,
                "currency": "HKD",
                "source_account_id": c["cash"],
                "date": DAY.isoformat(),
                "description": "Batch rollback fixture",
            }
        )
        transactions.append(result["transaction"])
    transactions.sort(key=lambda t: t["id"])
    revisions = {t["id"]: t["journal_entry_id"] for t in transactions}
    revisions[transactions[-1]["id"]] = str(uuid4())
    before = await balances(c)
    with pytest.raises(ValueError, match="revision conflict"):
        async with session_scope() as session:
            await c["transactions"].void_many(
                expected_revisions=revisions, session=session, ledger_id=c["ledger"]
            )
    assert await balances(c) == before
    for transaction in transactions:
        assert (await c["transactions"].get(transaction["id"]))["transaction"][
            "journal_entry_id"
        ] == transaction["journal_entry_id"]


async def test_first_backfill_preserves_new_accounts_precise_observation(card_case):
    c = card_case
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(c["cash"]))
        cash.opening_balance_recorded_at = datetime(2026, 9, 20, tzinfo=UTC)
    before = await balances(c)
    await c["transactions"].create(
        {
            "type": "expense",
            "category_id": c["expense_category"],
            "tags": ["Daily Expenses"],
            "amount": "100",
            "currency": "HKD",
            "source_account_id": c["cash"],
            "date": "2026-09-05",
            "description": "Earlier receipt included in the observed balance",
            "sources": [
                {
                    "provider": "fixture",
                    "external_id": str(uuid4()),
                    "record_kind": "transaction",
                }
            ],
            "balance_effect": "backfill",
        }
    )
    assert await balances(c) == before
    async with session_scope() as session:
        observed = await session.scalar(
            select(AccountBalanceObservationModel).where(
                AccountBalanceObservationModel.account_id == UUID(c["cash"]),
                AccountBalanceObservationModel.source == "opening",
            )
        )
        assert observed.balance == Decimal("5000")
        assert observed.as_of == date(2026, 9, 20)


@pytest.mark.parametrize(
    "ordinary_date", ["2026-09-04", "2026-09-05", "2026-09-10", "2026-09-23"]
)
@pytest.mark.parametrize("ordinary_first", [False, True])
async def test_mixed_backfill_preserves_ordinary_movement(
    card_case, ordinary_date, ordinary_first
):
    c = card_case
    account_id = UUID(c["cash"])
    async with session_scope() as session:
        cash = await session.get(AccountModel, account_id)
        cash.opening_balance_recorded_at = datetime(2026, 9, 20, tzinfo=UTC)
    starting = (await balances(c))[account_id]

    def income(description, day, amount):
        return {
            "type": "income",
            "category_id": c["income_category"],
            "date": day,
            "amount": amount,
            "currency": "HKD",
            "source_account_id": c["cash"],
            "description": description,
            "sources": [
                {
                    "provider": "fixture",
                    "external_id": str(uuid4()),
                    "record_kind": "transaction",
                }
            ],
        }

    backfill = {
        **income("Included in observed balance", "2026-09-05", "100"),
        "balance_effect": "backfill",
    }
    ordinary = income("New income", ordinary_date, "35")
    batch = [ordinary, backfill] if ordinary_first else [backfill, ordinary]
    for _ in range(2):
        async with session_scope() as session:
            await c["transactions"].create_many(
                batch, session=session, ledger_id=c["ledger"]
            )
        assert (await balances(c))[account_id] == starting + Decimal("35")
    async with session_scope() as session:
        proofs = list(
            await session.scalars(
                select(AccountBalanceObservationModel).where(
                    AccountBalanceObservationModel.account_id == account_id,
                    AccountBalanceObservationModel.source == "historical_import",
                )
            )
        )
        assert len(proofs) == 1
        assert proofs[0].balance == starting
        assert len(proofs[0].details["transaction_ids"]) == 1


async def test_rest_preview_proposal_and_existing_approval_share_one_writer(
    card_case, tmp_path, monkeypatch
):
    from vestry.presentation.dependencies import (
        CurrentUser,
        get_current_user,
        get_market_data_engine,
        get_proposal_service,
    )
    from vestry.presentation.routers.agents import router as agents_router
    from vestry.presentation.routers.ledgers import router as ledgers_router

    c = card_case
    provider = c["transactions"]._market_data_provider
    app = FastAPI()
    app.include_router(ledgers_router, prefix="/ledgers")
    app.include_router(agents_router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(c["owner"]),
        username="fixture",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_market_data_engine] = lambda: provider
    service = command_service.build_proposal_service(market_data_provider=provider)
    app.dependency_overrides[get_proposal_service] = lambda: service
    store = FileToolResultStore(base_dir=tmp_path)
    monkeypatch.setattr(
        "vestry.application.services.ledger_history_action.FileToolResultStore",
        lambda: store,
    )
    before = await balances(c)
    sid = str(uuid4())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        response = await http.post(
            "/ledgers/history/preview",
            params={"session_id": sid},
            json={"as_of": DAY.isoformat(), "coverage_start": "2026-09-01"},
        )
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview["preview"]["verification"]["rollback_verified"]
        assert await balances(c) == before
        wrong_session = await http.post(
            "/ledgers/history/proposals",
            params={"session_id": str(uuid4())},
            json={"preview_ref": preview["preview_ref"]},
        )
        assert wrong_session.status_code == 403, wrong_session.text
        proposed = await http.post(
            "/ledgers/history/proposals",
            params={"session_id": sid},
            json={"preview_ref": preview["preview_ref"]},
        )
        assert proposed.status_code == 200, proposed.text
        group = proposed.json()["proposal_group"]
        approved = await http.post(
            f"/agents/proposal-groups/{group['group_id']}/approve-all",
            json={"expected_version": group["version"]},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["proposal_group"]["status"] == "approved"
        assert await balances(c) == before


async def test_native_vql_history_repair_uses_domain_transaction_without_approval(
    card_case, monkeypatch
):
    from vestry.application.services import ledger_history_action
    from vestry.application.services.ledger_commands.context import (
        command_request_scope,
    )
    from vestry.application.services.vql_commands import build_command_executor

    case = card_case
    provider = case["transactions"]._market_data_provider
    before = await balances(case)

    async def no_review(*_a, **_k):
        raise AssertionError("Native intent must not rehearse or prepare approval")

    monkeypatch.setattr(ledger_history_action, "load_ledger_history_preview", no_review)
    monkeypatch.setattr(LedgerHistoryRepairService, "preview", no_review)
    monkeypatch.setattr(
        command_service.LedgerCommandService, "prepare_validated", no_review
    )
    with command_request_scope(session_id=str(uuid4()), actor=case["owner"]):
        result = await build_command_executor(provider).execute(
            {
                "commands": [
                    {
                        "domain": "ledger",
                        "action": "repair_history",
                        "parameters": {
                            "as_of": DAY.isoformat(),
                            "coverage_start": "2026-09-01",
                        },
                    }
                ]
            }
        )
    assert result["committed"] and result["observations"]
    assert before == await balances(case)
