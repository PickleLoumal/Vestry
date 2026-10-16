from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.ledger import tools as ledger_tools
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.ledger.db import session_scope
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["create", "update", "delete"])
async def test_account_change_approval_uses_same_repository_transaction_and_actor(
    monkeypatch, action
):
    ledger_session = object()

    class Store(InMemoryProposalStore):
        @asynccontextmanager
        async def approval_unit_of_work(self, group_id, *, actor):
            async with super().approval_unit_of_work(group_id, actor=actor) as unit:
                unit.session = ledger_session
                yield unit

    store = Store()
    writes = []

    class Repository:
        def __init__(self, *, owner_user_id, **_kwargs):
            assert owner_user_id == "actor-1"

        async def get_account_by_id(self, account_id):
            return {"id": account_id, "name": "Daily", "is_system": False}

        async def create_account(self, **fields):
            async with session_scope() as borrowed:
                assert borrowed is ledger_session
            writes.append(fields)
            return {"id": "account-1", "name": fields["name"]}

        async def update_account(self, **fields):
            return await self.create_account(**fields)

        async def delete_account(self, account_id):
            async with session_scope() as borrowed:
                assert borrowed is ledger_session
            writes.append(account_id)
            return True

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "InMemoryProposalStore", lambda: store)
    monkeypatch.setattr(ledger_tools, "LedgerAccountRepository", Repository)
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    args = {"action": action}
    if action != "create":
        args["account_id"] = "account-1"
    if action != "delete":
        args["fields"] = {
            "name": "Updated",
            "currency_code": "HKD",
            "opening_balance": "9007199254740993.01",
        }
        if action == "create":
            args["fields"]["opening_balance_as_of"] = "2026-01-01"
    result = await handlers["propose_account_change"](
        args, actor="actor-1", session_id="session-1"
    )
    assert writes == []  # Preparing a proposal cannot write an account.
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert set(payload) == {"action", "account_id", "fields"}  # No hash handshake.
    if action != "delete":
        assert payload["fields"]["opening_balance"] == "9007199254740993.01"
    approved = await service.approve_all(
        group["group_id"], actor="actor-1", expected_version=group["version"]
    )
    assert approved.status == "approved"
    assert len(writes) == 1
    if action != "delete":
        assert writes[0]["opening_balance"] == Decimal("9007199254740993.01")
        if action == "create":
            assert writes[0]["opening_balance_as_of"] == date(2026, 1, 1)
    await service.approve_all(
        group["group_id"], actor="actor-1", expected_version=approved.version
    )
    assert len(writes) == 1


def test_account_tool_publishes_all_api_fields_and_exact_money():
    parameters = ledger_tools._account_change_parameters()
    create, update = [
        branch["properties"]["fields"] for branch in parameters["oneOf"][:2]
    ]
    assert set(create["properties"]) == set(AccountCreateRequest.model_fields)
    assert set(update["properties"]) == set(AccountUpdateRequest.model_fields)
    assert create["properties"]["opening_balance"]["type"] == "string"
    assert (
        create["properties"]["credit_card"]["anyOf"][0]["properties"]["credit_limit"][
            "anyOf"
        ][0]["type"]
        == "string"
    )
    request = ledger_tools._account_change_request(
        "update",
        {"card_last4": None, "credit_card": {"credit_limit": "1234567890123.45"}},
    )
    assert request.model_dump(mode="json", exclude_unset=True) == {
        "card_last4": None,
        "credit_card": {"credit_limit": "1234567890123.45"},
    }


@pytest.mark.parametrize(
    "arguments,valid",
    [
        ({"action": "create", "fields": {"name": "Card"}}, False),
        (
            {"action": "create", "fields": {"name": "Cash", "currency_code": "HKD"}},
            True,
        ),
        (
            {"action": "update", "account_id": "account-1", "fields": {"name": "New"}},
            True,
        ),
        ({"action": "update", "fields": {"name": "New"}}, False),
        ({"action": "update", "account_id": "account-1", "fields": {}}, False),
        ({"action": "delete", "account_id": "account-1"}, True),
        (
            {"action": "delete", "account_id": "account-1", "fields": {"name": "New"}},
            False,
        ),
    ],
)
def test_account_tool_schema_binds_fields_to_action(arguments, valid):
    from jsonschema import Draft202012Validator

    assert (
        Draft202012Validator(ledger_tools._account_change_parameters()).is_valid(
            arguments
        )
        is valid
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "profile,missing",
    [
        (None, ["closing_date", "due_date"]),
        ({}, ["closing_date", "due_date"]),
        ({"closing_date": "2026-10-14"}, ["due_date"]),
        ({"due_date": "2026-11-08"}, ["closing_date"]),
    ],
)
async def test_missing_card_dates_are_repairable_at_the_runtime_boundary(
    profile, missing
):
    from pydantic import ValidationError

    from vestry.application.services.proposals import ProposalService
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_outcome import ToolOutcome, ToolOutcomeKind
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.spec import _proposal_tool_def

    service = ProposalService(store=InMemoryProposalStore(), executors={})
    schemas, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    name = "propose_account_change"
    definition = _proposal_tool_def(
        next(s for s in schemas if s["name"] == name), handler=handlers[name]
    )
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={name: handlers[name]},
        tool_defs=(definition,),
        attribution_run=AttributionRun.open(
            run_id="card-validation", session_id="card-validation"
        ),
    )[name]
    fields = {
        "name": "Card",
        "account_type": "credit_card",
        "currency_code": "HKD",
        "credit_card": profile,
    }
    # REST and Chat retain the same nested field locations.
    with pytest.raises(ValidationError) as error:
        AccountCreateRequest.model_validate(fields)
    assert [e["loc"] for e in error.value.errors()] == [
        ("credit_card", field) for field in missing
    ]
    with ledger_tools.proposal_runtime_context(
        session_id="card-validation", actor="actor-1"
    ):
        outcome = await runtime(
            {"action": "create", "fields": fields}, call_id="missing-dates"
        )
    assert outcome.kind is ToolOutcomeKind.INPUT_REJECTED
    payload = outcome.public_payload()
    assert payload["validation_issues"] == [
        {
            "path": f"$.fields.credit_card.{field}",
            "code": "missing",
            "message": "Field required",
        }
        for field in missing
    ]
    assert "temporarily unavailable" not in payload["summary"]
    assert (
        ToolOutcome.from_durable_payload(outcome.to_durable_payload()).public_payload()
        == payload
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"opening_balance": 0.1},
        {"credit_card": {"credit_limit": 1.23}},
        {"id": "another-account"},
        {"currency_code": "INVALID"},
    ],
)
def test_account_change_rejects_lossy_amounts_and_unwritable_fields(fields):
    with pytest.raises(ValueError):
        ledger_tools._account_change_request("update", fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("current", [None, {"is_system": True, "name": "Goal"}])
async def test_account_change_cannot_target_missing_foreign_or_system_accounts(
    monkeypatch, current
):
    class Repository:
        def __init__(self, *, owner_user_id, **_kwargs):
            assert owner_user_id == "actor-1"

        async def get_account_by_id(self, _account_id):
            return current

    monkeypatch.setattr(ledger_tools, "LedgerAccountRepository", Repository)
    from vestry.application.services.proposals import ProposalService

    service = ProposalService(store=InMemoryProposalStore(), executors={})
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    with pytest.raises(ValueError):
        await handlers["propose_account_change"](
            {"action": "update", "account_id": "account-1", "fields": {"name": "Oops"}},
            actor="actor-1",
            session_id="s",
        )


@pytest.mark.asyncio
async def test_account_chat_repository_roundtrip_postgres():
    """Exercise the shared writer against PostgreSQL, then roll back every change."""
    import os
    from uuid import UUID, uuid4

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from vestry.ledger.db import ledger_unit_of_work_scope
    from vestry.ledger.models import AccountModel, Base, LedgerModel
    from vestry.ledger.repositories.account import LedgerAccountRepository

    dsn = os.getenv("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires a PostgreSQL test DSN")
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                schema = f"account_chat_{uuid4().hex}"
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                await connection.run_sync(Base.metadata.create_all)
                async with AsyncSession(
                    bind=connection, expire_on_commit=False
                ) as session:
                    with ledger_unit_of_work_scope(session):
                        owner = f"account-chat-{uuid4().hex}"
                        ledger = LedgerModel(
                            name="Chat test",
                            owner_user_id=owner,
                            reporting_currency="HKD",
                        )
                        session.add(ledger)
                        await session.flush()
                        repo = LedgerAccountRepository(
                            owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        )
                        created = await repo.create_account(
                            name="Chat account",
                            currency_code="HKD",
                            opening_balance=Decimal("0"),
                            opening_balance_as_of=date(2026, 1, 1),
                        )
                        account_id = created["id"]
                        await repo.update_account(
                            account_id,
                            name="Renamed",
                            opening_balance=Decimal("9007199254740993.02"),
                            opening_balance_as_of=date(2026, 2, 1),
                            display_order=7,
                            notes="Keep",
                            card_last4="1234",
                        )
                        await repo.update_account(account_id, include_net_worth=False)
                        stored = await session.get(AccountModel, UUID(account_id))
                        assert stored.opening_balance == Decimal("9007199254740993.02")
                        assert stored.opening_balance_as_of == date(2026, 2, 1)
                        assert stored.display_order == 7
                        assert stored.notes == "Keep"
                        assert stored.card_last4 == "1234"
                        await repo.update_account(
                            account_id, notes=None, card_last4=None
                        )
                        assert stored.notes is None
                        assert stored.card_last4 is None
                        foreign = LedgerAccountRepository(
                            owner_user_id="other-actor",
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                        )
                        assert (
                            await foreign.update_account(account_id, name="Wrong")
                            is None
                        )
                        assert not await foreign.delete_account(account_id)
                        empty = await repo.create_account(
                            name="Empty", currency_code="HKD"
                        )
                        assert await repo.delete_account(empty["id"])
                        assert await repo.get_account_by_id(empty["id"]) is None
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


@pytest.mark.parametrize("stale", [False, True])
async def test_cycle_proposal_freezes_original_dates_until_approval(monkeypatch, stale):
    class Store(InMemoryProposalStore):
        @asynccontextmanager
        async def approval_unit_of_work(self, group_id, *, actor):
            async with super().approval_unit_of_work(group_id, actor=actor) as unit:
                unit.session = object()
                yield unit

    store = Store()
    writes = []
    original = (date(2026, 10, 14), date(2026, 11, 8))

    class Repository:
        def __init__(self, **_kwargs):
            pass

        async def get_account_by_id(self, account_id):
            return {
                "id": account_id,
                "name": "Card",
                "credit_card": {
                    "current_statement_date": original[0].isoformat(),
                    "current_payment_due_date": original[1].isoformat(),
                },
            }

        async def update_account(self, **fields):
            assert fields["expected_credit_card_cycle"] == original
            if stale:
                raise ValueError("The cycle has changed. Refresh and try again.")
            writes.append(fields)
            return {"id": "card", "name": "Card"}

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "InMemoryProposalStore", lambda: store)
    monkeypatch.setattr(ledger_tools, "LedgerAccountRepository", Repository)
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["propose_account_change"](
        {
            "action": "update",
            "account_id": "card",
            "fields": {
                "credit_card": {"closing_date": "2026-10-15", "due_date": "2026-11-09"},
            },
        },
        actor="actor-1",
        session_id="session-1",
    )
    group = result["proposal_group"]
    assert writes == []
    assert group["items"][0]["current_revision"]["payload"][
        "expected_credit_card_cycle"
    ] == {
        "closing_date": "2026-10-14",
        "due_date": "2026-11-08",
    }
    if stale:
        with pytest.raises(ValueError, match="cycle has changed"):
            await service.approve_all(
                group["group_id"], actor="actor-1", expected_version=group["version"]
            )
        assert writes == []
    else:
        approved = await service.approve_all(
            group["group_id"], actor="actor-1", expected_version=group["version"]
        )
        assert approved.status == "approved"
        assert len(writes) == 1
