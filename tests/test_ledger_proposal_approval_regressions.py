from __future__ import annotations

from contextlib import asynccontextmanager
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_goal_proposal_contract import _goal_row
from vestry.agents.ledger import tools as ledger_tools
from vestry.application.services.goal_funding_contract import (
    GoalFundingBindingActionability,
)
from vestry.application.services.proposals_store import InMemoryProposalStore

ACCOUNT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
INSTALLMENT_ACCOUNT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeef"
CATEGORY_ID = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
PROVIDER = CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER


@pytest.fixture
def proposal_runtime(monkeypatch):
    """Exercise production proposal wiring with only data/commit edges replaced."""
    state = SimpleNamespace(rate=Decimal("7.8"), quotes=0, transactions=[], plans=[])
    accounts = [
        {"id": ACCOUNT_ID, "name": "Cash", "currency_code": "HKD", "type": "asset"},
        {
            "id": INSTALLMENT_ACCOUNT_ID,
            "name": "Installment liability",
            "currency_code": "HKD",
            "type": "liability",
        },
    ]
    categories = [
        {
            "id": CATEGORY_ID,
            "name": "Food",
            "full_path": "Living/Food",
            "type": "expense",
        }
    ]

    class References:
        async def get_account_identities(self):
            return accounts

        async def get_categories(self):
            return categories

    async def account_guard(value, **_kwargs):
        if value not in {ACCOUNT_ID, INSTALLMENT_ACCOUNT_ID}:
            raise ValueError("Account not found")

    async def category_guard(value, **_kwargs):
        if value != CATEGORY_ID:
            raise ValueError("Category not found in ledger")

    class Fx:
        async def get_rate(self, *_args, **_kwargs):
            state.quotes += 1
            return state.rate

    class Store(InMemoryProposalStore):
        @asynccontextmanager
        async def approval_unit_of_work(self, *args, **kwargs):
            async with super().approval_unit_of_work(*args, **kwargs) as uow:
                uow.session = state
                yield uow

    class Transactions:
        async def create(self, payload, *, session):
            assert session is state
            state.transactions.append(deepcopy(payload))
            return {"success": True, "transaction_id": "created-transaction"}

    class Installments:
        async def create(self, command):
            state.plans.append(command)
            return {"id": "created-installment"}

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "InMemoryProposalStore", Store)
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", lambda **_kw: References()
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", account_guard)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", category_guard)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", lambda **_kw: Fx())
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionModule", lambda **_kw: Transactions()
    )
    monkeypatch.setattr(
        ledger_tools, "InstallmentLifecycle", lambda **_kw: Installments()
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=PROVIDER
    )
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=PROVIDER
    )
    return service, handlers, state


def _transaction(**changes):
    return {
        "type": "expense",
        "amount": 17.74,
        "currency": "USD",
        "description": "Foreign purchase",
        "date": "2026-09-21",
        "source_account_id": ACCOUNT_ID,
        "tags": ["Daily Expenses"],
        **changes,
    }


def _installment(**changes):
    return {
        "name": "Laptop",
        "amount_basis": "principal_total",
        "amount": 1200,
        "fee_basis": "none",
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 12,
        "start_date": "2026-09-21",
        "account_id": INSTALLMENT_ACCOUNT_ID,
        "category_id": CATEGORY_ID,
        "tags": ["Fixed Expenses"],
        **changes,
    }


async def _propose(handlers, name, arguments):
    result = await handlers[name](arguments, session_id="regression", actor="owner")
    return result["proposal_group"]


@pytest.mark.parametrize("tool_name", ["propose_transaction", "propose_transactions"])
@pytest.mark.parametrize("transaction_type", ["expense", "income", "transfer"])
@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_transaction_memo_ablation_preserves_edit_and_decision(
    proposal_runtime, tool_name, transaction_type, decision
):
    service, handlers, state = proposal_runtime
    observations = []
    for memo in ["Routine booking; confirm the receipt.", None]:
        transaction = _transaction(type=transaction_type, currency="HKD")
        if transaction_type == "transfer":
            transaction["destination_account_id"] = INSTALLMENT_ACCOUNT_ID
            transaction.pop("tags")
        else:
            transaction["category_id"] = CATEGORY_ID
        rows = [transaction, {**transaction, "description": "Second booking"}]
        arguments = (
            {"items": rows} if tool_name == "propose_transactions" else transaction
        )
        if memo is not None:
            arguments["memo"] = memo
        group = await _propose(handlers, tool_name, arguments)
        assert group["summary"] == ""
        doc = await service.get_group_document(group["group_id"], actor="owner")
        assert doc is not None
        # Proposing and editing never post a ledger write.
        assert not state.transactions
        original = doc.require_current_revision(doc.items[0])
        assert original.summary == transaction["description"]
        changed = await service.edit_item(
            doc.group_id,
            doc.items[0].item_id,
            actor="owner",
            expected_version=doc.version,
            patch={"amount": 25, "description": "Edited booking"},
        )
        assert not state.transactions
        frozen = [
            changed.require_current_revision(item).payload for item in changed.items
        ]
        assert frozen[0]["amount"] == 25
        assert frozen[0]["description"] == "Edited booking"
        assert all("memo" not in payload for payload in frozen)
        if decision == "approve":
            result = await service.approve_all(
                changed.group_id, actor="owner", expected_version=changed.version
            )
            retry = await service.approve_all(
                changed.group_id, actor="owner", expected_version=changed.version
            )
            assert retry == result
            assert state.transactions == frozen
        else:
            result = await service.reject_all(
                changed.group_id, actor="owner", expected_version=changed.version
            )
            assert not state.transactions
        replayed = await service.get_group_document(result.group_id, actor="owner")
        assert replayed == result
        observations.append(
            (
                result.status,
                [
                    (
                        revision.summary,
                        revision.details,
                        revision.impact_snapshot,
                        {
                            k: v
                            for k, v in revision.payload.items()
                            if k != "idempotency_key"
                        },
                    )
                    for item in result.items
                    for revision in [result.require_current_revision(item)]
                ],
            )
        )
        state.transactions.clear()
    assert observations[0] == observations[1]


@pytest.mark.parametrize("transaction_type", ["expense", "income"])
@pytest.mark.parametrize("explicit_settlement", [False, True])
@pytest.mark.parametrize("approval", ["all", "item"])
async def test_foreign_proposal_approval_preserves_frozen_quote_and_retry(
    proposal_runtime,
    transaction_type,
    explicit_settlement,
    approval,
):
    service, handlers, state = proposal_runtime
    extra = (
        {"settled_amount": 139.12, "settled_currency": "HKD"}
        if explicit_settlement
        else {}
    )
    group = await _propose(
        handlers, "propose_transaction", _transaction(type=transaction_type, **extra)
    )
    frozen = group["items"][0]["current_revision"]["payload"]
    assert frozen["fx_rate_source"] == (
        "actual_received_amount" if explicit_settlement else "fx_rates"
    )
    # Approval must neither refresh the quote nor infer a rounded effective rate.
    state.rate = Decimal("8.0")
    args = [group["group_id"]]
    if approval == "item":
        args.append(group["items"][0]["item_id"])
    approve = service.approve_all if approval == "all" else service.approve_item
    approved = await approve(*args, actor="owner", expected_version=group["version"])
    retry = await approve(*args, actor="owner", expected_version=group["version"])
    assert approved == retry
    assert state.transactions == [frozen]
    assert approved.require_current_revision(approved.items[0]).payload == frozen
    assert state.quotes == (0 if explicit_settlement else 1)


@pytest.mark.parametrize(
    "patch, total, due",
    [
        ({"amount": 2400}, 2400, "2026-09-21"),
        ({"fee_basis": "total", "fee_amount": 120}, 1320, "2026-09-21"),
        ({"start_date": "2026-10-21"}, 1200, "2026-10-21"),
        ({"name": "Renamed laptop"}, 1200, "2026-09-21"),
    ],
)
@pytest.mark.parametrize("inline_approval", [False, True])
async def test_installment_patch_rederives_then_approves_exact_revision(
    proposal_runtime,
    patch,
    total,
    due,
    inline_approval,
):
    service, handlers, state = proposal_runtime
    group = await _propose(handlers, "propose_installment", _installment())
    item = group["items"][0]
    old = deepcopy(item["current_revision"])
    if inline_approval:
        document = await service.approve_item(
            group["group_id"],
            item["item_id"],
            actor="owner",
            patch=patch,
            expected_version=group["version"],
        )
    else:
        document = await service.edit_item(
            group["group_id"],
            item["item_id"],
            actor="owner",
            patch=patch,
            expected_version=group["version"],
        )
        assert state.plans == []
        frozen = deepcopy(document.require_current_revision(document.items[0]).payload)
        document = await service.approve_all(
            group["group_id"],
            actor="owner",
            expected_version=document.version,
        )
        assert document.require_current_revision(document.items[0]).payload == frozen
    current = document.require_current_revision(document.items[0])
    assert current.payload["total_amount"] == total
    assert current.payload["next_due_date"] == due
    assert current.payload["idempotency_key"] == old["payload"]["idempotency_key"]
    assert current.details["repayment_total"] == total
    assert current.details["installments_total"] == 12
    assert set(current.details) == set(old["details"])
    assert document.revisions[old["revision_id"]].payload == old["payload"]
    assert len(state.plans) == 1
    assert state.plans[0].contract.total_amount == Decimal(str(total))
    await service.approve_all(group["group_id"], actor="owner")
    assert len(state.plans) == 1


async def test_installment_patch_keeps_user_payment_assertion_and_scope_checks(
    proposal_runtime,
):
    service, handlers, state = proposal_runtime
    group = await _propose(
        handlers, "propose_installment", _installment(regular_payment_amount=100)
    )
    for patch in (
        {"amount": 2400},
        {"account_id": "other-ledger"},
        {"category_id": "other-ledger"},
    ):
        with pytest.raises(ValueError):
            await service.edit_item(
                group["group_id"],
                group["items"][0]["item_id"],
                actor="owner",
                patch=patch,
            )
    unchanged = await service.get_group_document(group["group_id"], actor="owner")
    assert unchanged.version == group["version"]
    assert state.plans == []


@pytest.mark.parametrize(
    "patch, settled, source, quotes",
    [
        ({"description": "Renamed purchase"}, 138.37, "fx_rates", 1),
        ({"amount": 20}, 160, "fx_rates", 2),
        ({"date": "2026-09-22"}, 141.92, "fx_rates", 2),
        ({"settled_amount": 139.12}, 139.12, "actual_received_amount", 1),
    ],
)
async def test_foreign_proposal_edit_preserves_or_replaces_quote_by_user_intent(
    proposal_runtime,
    patch,
    settled,
    source,
    quotes,
):
    service, handlers, state = proposal_runtime
    group = await _propose(handlers, "propose_transaction", _transaction())
    state.rate = Decimal("8.0")
    changed = await service.edit_item(
        group["group_id"],
        group["items"][0]["item_id"],
        actor="owner",
        patch=patch,
    )
    revision = changed.require_current_revision(changed.items[0])
    assert revision.payload["settled_amount"] == settled
    assert revision.payload["fx_rate_source"] == source
    await service.approve_all(
        changed.group_id, actor="owner", expected_version=changed.version
    )
    assert state.transactions == [revision.payload]
    assert state.quotes == quotes


@pytest.mark.parametrize(
    "corruption",
    [
        {"executed_fx_rate": 8.0},
        {"executed_fx_rate": None},
        {"settled_amount": 140},
    ],
)
async def test_foreign_proposal_approval_rejects_inconsistent_frozen_quote(
    proposal_runtime,
    corruption,
):
    service, handlers, state = proposal_runtime
    group = await _propose(handlers, "propose_transaction", _transaction())
    frozen = group["items"][0]["current_revision"]["payload"]
    invalid = await service.create_group_transaction_batch(
        session_id="corrupt-snapshot",
        actor="owner",
        title="Corrupt quote",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {**frozen, **corruption},
                "summary": "Corrupt quote",
            }
        ],
    )
    with pytest.raises(ValueError, match="Frozen FX quote"):
        await service.approve_all(invalid.group_id, actor="owner")
    assert state.transactions == []


@pytest.mark.parametrize("action", ["bind", "rebind"])
@pytest.mark.parametrize("include_balance", [False, True])
async def test_goal_binding_approval_forwards_entire_frozen_command(
    proposal_runtime,
    monkeypatch,
    action,
    include_balance,
):
    service, handlers, _ = proposal_runtime
    writes = []

    class Actions:
        async def preview_binding(self, **_kwargs):
            return GoalFundingBindingActionability(
                goal_id="goal-1",
                goal_title="Reserve",
                action=action,
                funding_mode="existing",
                plan_currency="HKD",
                selected_account_id=ACCOUNT_ID,
                selected_account_name="Cash",
                selected_account_currency="HKD",
                current_binding_revision=None if action == "bind" else 3,
                current_funding_amount=Decimal("0"),
                current_attributed_amount=Decimal("0"),
                current_funding_source_revision="source-revision-1",
                expected_state={
                    "definition_revision_id": "revision-1",
                    "lifecycle_state": "paused",
                    "funding_binding_revision": None if action == "bind" else 3,
                },
                can_execute=True,
                blockers=[],
            )

    class Goals:
        async def bind_funding(self, goal_id, payload):
            assert goal_id == "goal-1"
            writes.append(deepcopy(payload))
            return _goal_row(
                lifecycle_state="paused",
                receipt_key=payload["idempotency_key"],
                receipt_kind="funding_bind",
            )

        async def rebind_funding(self, goal_id, payload):
            assert goal_id == "goal-1"
            writes.append(deepcopy(payload))
            return _goal_row(
                lifecycle_state="paused",
                receipt_key=payload["idempotency_key"],
                receipt_kind="funding_rebind",
            )

    monkeypatch.setattr(
        ledger_tools, "GoalFundingActionService", lambda **_kw: Actions()
    )
    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", lambda **_kw: Goals())
    args = {
        "action": action,
        "goal_id": "goal-1",
        "funding_mode": "existing",
        "existing_account_id": ACCOUNT_ID,
        "include_account_balance": include_balance,
    }
    if action == "rebind":
        args.update(funds_disposition="return", reason="Move savings")
    group = await _propose(handlers, "propose_goal_funding_binding_change", args)
    frozen = group["items"][0]["current_revision"]["payload"]
    expected = {k: v for k, v in frozen.items() if k not in {"goal_id", "action"}}
    await service.approve_all(
        group["group_id"], actor="owner", expected_version=group["version"]
    )
    await service.approve_all(
        group["group_id"], actor="owner", expected_version=group["version"]
    )
    assert writes == [expected]
    assert writes[0]["include_account_balance"] is include_balance
    if action == "rebind":
        assert writes[0]["funds_disposition"] == "return"
        assert writes[0]["expected_funding_source_revision"] == "source-revision-1"
