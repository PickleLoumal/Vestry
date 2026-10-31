from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_commands import command_harness, patch_command_dependency
from vestry.application.services.ledger_commands import service as command_service
from vestry.application.services.ledger_commands import support as command_support
from vestry.application.services.ledger_commands.contracts import AccountChange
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

    monkeypatch.setattr(command_service.settings, "proposal_store_backend", "memory")
    patch_command_dependency(monkeypatch, "InMemoryProposalStore", lambda: store)
    patch_command_dependency(monkeypatch, "LedgerAccountRepository", Repository)
    service = command_service.build_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    _, handlers = command_harness(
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
    result = await handlers["account.change"](
        args, actor="actor-1", session_id="session-1"
    )
    assert writes == []
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert set(payload) == {"action", "account_id", "fields"}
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
    parameters = AccountChange.model_json_schema()
    definitions = parameters["$defs"]
    create = definitions["AccountCreateRequest"]
    update = definitions["AccountUpdateRequest"]
    assert set(create["properties"]) == set(AccountCreateRequest.model_fields)
    assert set(update["properties"]) == set(AccountUpdateRequest.model_fields)
    assert any(
        branch.get("type") == "string"
        for branch in create["properties"]["opening_balance"]["anyOf"]
    )
    assert create["additionalProperties"] is False
    assert update["additionalProperties"] is False
    request = command_support._account_change_request(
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
        Draft202012Validator(AccountChange.model_json_schema()).is_valid(arguments)
        is valid
    )


@pytest.mark.parametrize(
    "profile", [None, {}, {"statement_day": 14}, {"payment_due_day": 8}]
)
def test_credit_card_identity_does_not_require_unknown_calendar(profile):
    request = AccountCreateRequest.model_validate(
        {
            "name": "Card",
            "account_type": "credit_card",
            "currency_code": "HKD",
            "credit_card": profile,
        }
    )
    assert request.account_type == "credit_card"
    assert (
        request.credit_card is None
        if profile is None
        else request.credit_card.model_dump(exclude_unset=True) == profile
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
        command_support._account_change_request("update", fields)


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

    patch_command_dependency(monkeypatch, "LedgerAccountRepository", Repository)
    from vestry.application.services.proposals import ProposalService

    service = ProposalService(store=InMemoryProposalStore(), executors={})
    _, handlers = command_harness(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    with pytest.raises(ValueError):
        await handlers["account.change"](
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
