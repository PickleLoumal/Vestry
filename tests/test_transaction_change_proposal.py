from contextlib import asynccontextmanager
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import ValidationError

from tests.test_ledger_proposal_approval_regressions import (
    ACCOUNT_ID,
    CATEGORY_ID,
    PROVIDER,
    _propose,
    proposal_runtime,  # noqa: F401
)
from vestry.agents.ledger import tools
from vestry.application.services.transaction_write import LedgerTransactionModule

TX = "aaaaaaaa-0000-0000-0000-000000000001"
REV = "aaaaaaaa-0000-0000-0000-000000000002"


def args(**patch):
    return {"transaction_id": TX, "expected_journal_entry_id": REV, "patch": patch}


@pytest.fixture
def runtime(proposal_runtime, monkeypatch):  # noqa: F811
    service, handlers, state = proposal_runtime
    state.current = {
        "type": "expense",
        "amount": "100.00",
        "currency": "HKD",
        "date": "2026-09-22",
        "description": "Lunch",
        "source_account_id": ACCOUNT_ID,
        "category_id": CATEGORY_ID,
        "tags": ["Daily Expenses"],
        "entry_kind": "expense",
    }
    state.revision = REV

    class Transactions:
        async def revision_snapshot(self, transaction_id, expected, _patch):
            assert transaction_id == TX
            if expected != state.revision:
                raise ValueError("Transaction revision conflict")
            return deepcopy(state.current)

        async def revise(self, transaction_id, patch, *, session):
            assert session is state
            assert transaction_id == TX
            if patch["expected_journal_entry_id"] != state.revision:
                raise ValueError("Transaction revision conflict")
            state.transactions.append(deepcopy(patch))
            state.revision = "new"
            return {"success": True, "transaction_id": TX}

    monkeypatch.setattr(tools, "LedgerTransactionModule", lambda **_kw: Transactions())
    return service, handlers, state


@pytest.mark.parametrize(
    "patch",
    [
        {},
        {"amount": None},
        {"amount": -1},
        {"expected_journal_entry_id": REV},
        {"original_amount": 200},
        {"entry_kind": "income"},
        {"memo": "irrelevant"},
        {"tags": [42]},
    ],
)
def test_rejects_unsupported_patch(patch):
    with pytest.raises(ValidationError):
        tools.TransactionChangeArguments.model_validate(args(**patch))


def test_schema_only_exposes_supported_changes():
    schema = tools.TransactionChangeArguments.model_json_schema()
    fields = schema["$defs"]["TransactionChangePatch"]["properties"]
    assert "original_amount" not in fields
    assert "expected_journal_entry_id" not in fields
    assert {"amount", "category_id", "description", "exclude_from_ei"} <= fields.keys()


async def test_preview_edit_approve_retry_preserves_identity_and_patch(runtime):
    service, handlers, state = runtime
    group = await _propose(handlers, "propose_transaction_change", args(amount=120))
    item = group["items"][0]
    assert state.transactions == []
    assert group["summary"] == ""
    assert item["current_revision"]["details"]["changed_fields"] == ["amount"]
    assert Decimal(item["current_revision"]["details"]["before"]["amount"]) == 100
    edited = await service.edit_item(
        group["group_id"],
        item["item_id"],
        actor="owner",
        expected_version=group["version"],
        patch={"patch": {"description": "Dinner"}},
    )
    payload = edited.require_current_revision(edited.items[0]).payload
    assert payload["transaction_id"] == TX
    assert payload["expected_journal_entry_id"] == REV
    assert payload["patch"] == {"amount": "120", "description": "Dinner"}
    assert state.transactions == []
    approved = await service.approve_all(
        edited.group_id, actor="owner", expected_version=edited.version
    )
    retry = await service.approve_all(
        edited.group_id, actor="owner", expected_version=edited.version
    )
    assert approved == retry
    assert state.transactions == [
        {"amount": "120.0", "description": "Dinner", "expected_journal_entry_id": REV}
    ]


async def test_stale_approval_and_identity_edit_rejected(runtime):
    service, handlers, state = runtime
    group = await _propose(
        handlers, "propose_transaction_change", args(description="Dinner")
    )
    with pytest.raises(ValueError):
        await service.edit_item(
            group["group_id"],
            group["items"][0]["item_id"],
            actor="owner",
            patch={"transaction_id": REV},
        )
    state.revision = "changed-elsewhere"
    with pytest.raises(ValueError, match="revision conflict"):
        await service.approve_all(group["group_id"], actor="owner")
    assert state.transactions == []


async def test_explicit_clear_preserves_other_metadata_and_noop_rejected(runtime):
    _, handlers, state = runtime
    group = await _propose(
        handlers, "propose_transaction_change", args(category_id=None)
    )
    payload = group["items"][0]["current_revision"]["payload"]
    assert tools._revision_patch(payload) == {"category_id": None}
    assert payload["_after"]["tags"] == state.current["tags"]
    with pytest.raises(ValueError, match="unchanged"):
        await _propose(handlers, "propose_transaction_change", args(amount="100.0"))


async def test_fx_edit_freezes_new_quote_but_metadata_does_not_requote(runtime):
    service, handlers, state = runtime
    state.current.update(
        amount="780",
        currency="HKD",
        original_amount="100",
        original_currency="USD",
        settled_amount="780",
        settled_currency="HKD",
        executed_fx_rate="7.8",
        fx_rate_source="fx_rates",
        entry_kind="foreign_purchase",
    )
    metadata = await _propose(
        handlers, "propose_transaction_change", args(description="Dinner")
    )
    assert tools._revision_patch(
        metadata["items"][0]["current_revision"]["payload"]
    ) == {"description": "Dinner"}
    assert state.quotes == 0
    group = await _propose(handlers, "propose_transaction_change", args(amount=120))
    payload = group["items"][0]["current_revision"]["payload"]
    assert Decimal(payload["_after"]["settled_amount"]) == 936
    assert state.quotes == 1
    state.rate = Decimal("9")
    await service.approve_all(group["group_id"], actor="owner")
    assert state.quotes == 1
    assert Decimal(state.transactions[0]["settled_amount"]) == 936


@pytest.mark.parametrize("scenario", ["missing", "other-ledger", "stale", "valid"])
async def test_snapshot_checks_real_scope_and_revision(monkeypatch, scenario):
    import vestry.application.services.transaction_write as writes

    module = LedgerTransactionModule(market_data_provider=PROVIDER)
    row = SimpleNamespace(id=UUID(TX), ledger_id="ledger", journal_entry_id=UUID(REV))
    if scenario == "other-ledger":
        row.ledger_id = "elsewhere"
    if scenario == "stale":
        row.journal_entry_id = UUID(TX)

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(writes, "session_scope", session)
    monkeypatch.setattr(module, "_resolve_ledger_id", AsyncMock(return_value="ledger"))
    monkeypatch.setattr(
        module,
        "_load_current_transaction",
        AsyncMock(return_value=None if scenario == "missing" else row),
    )
    monkeypatch.setattr(module, "_assert_not_installment_contract_source", AsyncMock())
    monkeypatch.setattr(module, "_assert_transaction_user_revisable", lambda *_a: None)
    load = AsyncMock(return_value={"description": "Lunch"})
    monkeypatch.setattr(module, "_payload_from_existing_row", load)
    if scenario == "valid":
        assert await module.revision_snapshot(TX, REV, {"description": "Dinner"}) == {
            "description": "Lunch"
        }
    else:
        with pytest.raises(ValueError, match="revision conflict"):
            await module.revision_snapshot(TX, REV, {"description": "Dinner"})
        load.assert_not_awaited()


async def test_revision_checks_locked_current_version_before_any_write(monkeypatch):
    module = LedgerTransactionModule(market_data_provider=PROVIDER)
    session = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(id=UUID(TX), ledger_id="ledger"))
    )
    monkeypatch.setattr(
        module,
        "_load_current_transaction",
        AsyncMock(return_value=SimpleNamespace(journal_entry_id=UUID(TX))),
    )
    normalize = AsyncMock()
    monkeypatch.setattr(module, "_normalize_payload", normalize)
    with pytest.raises(ValueError, match="revision conflict"):
        await module.revise(
            TX,
            {"expected_journal_entry_id": REV, "amount": "120"},
            session=session,
            ledger_id="ledger",
        )
    assert session.get.await_args.kwargs == {"with_for_update": True}
    normalize.assert_not_awaited()
