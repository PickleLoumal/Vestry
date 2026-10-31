from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from vestry.application.services.ledger_commands.context import (
    require_command_execution,
)
from vestry.application.services.proposal_models import (
    ProposalGroupDocument,
    assert_proposal_document_successor,
    build_proposal_group_document,
    grouped_tool_result,
    validate_grouped_proposal_tool_result,
)
from vestry.application.services.proposals import (
    ProposalService,
    ProposalVersionConflictError,
)
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.ledger.db import session_scope


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_method", ["approve_all", "approve_item"])
async def test_approval_canonicalizes_executor_result_for_durable_json(
    approval_method: str,
) -> None:
    async def _pay_statement(_payload: dict[str, object]) -> dict[str, object]:
        return {
            "statement": {
                "statement_balance": Decimal("234.36"),
                "closing_date": date(2026, 9, 1),
            },
            "transaction": {"id": "tx-1"},
        }

    store = InMemoryProposalStore()
    service = ProposalService(
        store=store,
        executors={"pay_credit_card_statement": _pay_statement},
    )
    document = await service.create_single_item_group(
        session_id="s-json-result",
        actor="a1",
        action_type="pay_credit_card_statement",
        title="Pay card statement",
        summary="Pay latest statement",
        payload={"statement_id": "statement-1"},
    )

    if approval_method == "approve_all":
        approved = await service.approve_all(
            document.group_id,
            actor="a1",
            expected_version=document.version,
        )
    else:
        approved = await service.approve_item(
            document.group_id,
            document.items[0].item_id,
            actor="a1",
            expected_version=document.version,
        )

    execution_result = approved.items[0].execution_result
    assert execution_result == {
        "statement": {
            "statement_balance": "234.36",
            "closing_date": "2026-09-01",
        },
        "transaction": {"id": "tx-1"},
    }
    json.dumps(execution_result, allow_nan=False)
    reloaded = await service.get_group_document(document.group_id, actor="a1")
    assert reloaded is not None
    assert reloaded.items[0].execution_result == execution_result


def test_grouped_tool_result_fails_closed_on_anchor_mismatch() -> None:
    document = build_proposal_group_document(
        session_id="s1",
        actor="a1",
        title="One transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": "10.00"},
                "summary": "Transaction",
            }
        ],
    )
    output = grouped_tool_result(document=document, summary="Ready for approval")
    output["answer_token"] = "[proposal:another-group]"

    with pytest.raises(ValueError, match="answer token"):
        validate_grouped_proposal_tool_result(output)


def test_proposal_aggregate_rejects_cross_item_current_revision() -> None:
    document = build_proposal_group_document(
        session_id="s1",
        actor="a1",
        title="Two transactions",
        summary="",
        entries=[
            {"action_type": "create_transaction", "payload": {}, "summary": "A"},
            {"action_type": "create_transaction", "payload": {}, "summary": "B"},
        ],
    )
    corrupt = document.model_dump(mode="python")
    corrupt["items"][0]["current_revision_id"] = corrupt["items"][1][
        "current_revision_id"
    ]

    with pytest.raises(ValueError, match="crosses item ownership"):
        ProposalGroupDocument.model_validate(corrupt)


def test_proposal_successor_rejects_existing_revision_content_rewrite() -> None:
    previous = build_proposal_group_document(
        session_id="s1",
        actor="a1",
        title="Transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "summary": "A",
            }
        ],
    )
    candidate = previous.model_copy(deep=True)
    candidate.version += 1
    current = candidate.require_current_revision(candidate.items[0])
    current.payload["amount"] = 999.0

    with pytest.raises(ValueError, match="payload is append-only"):
        assert_proposal_document_successor(previous, candidate)


@pytest.mark.asyncio
async def test_approval_rejects_corrupt_revision_ownership_before_executor() -> None:
    calls: list[dict[str, object]] = []

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        calls.append(payload)
        return {"ok": True}

    store = InMemoryProposalStore()
    service = ProposalService(store=store, executors={"create_transaction": _tx})
    document = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="Two transactions",
        summary="",
        entries=[
            {"action_type": "create_transaction", "payload": {}, "summary": "A"},
            {"action_type": "create_transaction", "payload": {}, "summary": "B"},
        ],
    )
    store._groups[document.group_id]["items"][0]["current_revision_id"] = (  # type: ignore[index]
        document.items[1].current_revision_id
    )

    with pytest.raises(ValueError, match="crosses item ownership"):
        await service.approve_item(
            document.group_id,
            document.items[0].item_id,
            actor="a1",
            expected_version=document.version,
        )
    assert calls == []


@pytest.mark.asyncio
async def test_in_memory_store_rejects_revision_content_rewrite() -> None:
    store = InMemoryProposalStore()
    document = build_proposal_group_document(
        session_id="s1",
        actor="a1",
        title="Transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "summary": "A",
            }
        ],
    )
    await store.save_group(document.model_dump(mode="python"))
    candidate = document.model_copy(deep=True)
    candidate.version += 1
    candidate.require_current_revision(candidate.items[0]).payload["amount"] = 999.0

    with pytest.raises(ValueError, match="payload is append-only"):
        await store.save_group(
            candidate.model_dump(mode="python"),
            expected_version=document.version,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("approval_method", ["approve_all", "approve_item"])
async def test_every_approval_path_rejects_noncanonical_frozen_payload(
    approval_method: str,
) -> None:
    calls: list[dict[str, object]] = []

    async def _normalize(payload: dict[str, object]) -> dict[str, object]:
        return {**payload, "currency": "USD"}

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        calls.append(payload)
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
        payload_normalizers={"create_transaction": _normalize},
    )
    document = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="Transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "summary": "A",
            }
        ],
    )

    with pytest.raises(ValueError, match="payload is not canonical"):
        if approval_method == "approve_all":
            await service.approve_all(
                document.group_id,
                actor="a1",
                expected_version=document.version,
            )
        else:
            await service.approve_item(
                document.group_id,
                document.items[0].item_id,
                actor="a1",
                expected_version=document.version,
            )
    assert calls == []


@pytest.mark.asyncio
async def test_patched_approval_executes_exact_persisted_revision_payload() -> None:
    calls: list[dict[str, object]] = []

    async def _normalize(payload: dict[str, object]) -> dict[str, object]:
        return {"amount": float(payload["amount"]), "currency": "USD"}

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        calls.append(dict(payload))
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
        payload_normalizers={"create_transaction": _normalize},
        editable_fields={"create_transaction": ("amount",)},
    )
    document = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="Transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": "10"},
                "summary": "A",
            }
        ],
    )
    approved = await service.approve_item(
        document.group_id,
        document.items[0].item_id,
        actor="a1",
        expected_version=document.version,
        patch={"amount": "12.5"},
    )
    revision = approved.require_current_revision(approved.items[0])

    assert revision.payload == {"amount": 12.5, "currency": "USD"}
    assert calls == [revision.payload]


@pytest.mark.asyncio
@pytest.mark.parametrize("approve_one", [False, True])
async def test_pending_proposals_remain_approvable_after_review_delay(
    approve_one,
) -> None:
    now = datetime(2026, 8, 7, tzinfo=UTC)
    store = InMemoryProposalStore()

    async def execute(_payload):
        return {"ok": True}

    service = ProposalService(store=store, executors={"create_subscription": execute})
    document = await service.create_single_item_group(
        session_id="s1",
        actor="a1",
        action_type="create_subscription",
        title="Subscription",
        summary="",
        payload={},
        now=now,
    )
    assert document.expires_at is None
    # Existing pending drafts may still carry a timestamp from an older version.
    store._groups[document.group_id]["expires_at"] = now + timedelta(minutes=15)
    later = now + timedelta(days=30)
    read = await service.get_group_document(document.group_id, actor="a1")
    assert read.status == "pending"
    assert read.version == document.version
    assert await service.get_pending_session_ids(["s1"], actor="a1") == {"s1"}
    assert (await service.get_session_summary("s1", actor="a1"))[0][
        "status"
    ] == "pending"
    if approve_one:
        approved = await service.approve_item(
            document.group_id,
            document.items[0].item_id,
            actor="a1",
            expected_version=document.version,
            now=later,
        )
    else:
        approved = await service.approve_all(
            document.group_id,
            actor="a1",
            expected_version=document.version,
            now=later,
        )
    assert approved.status == "approved"


@pytest.mark.asyncio
async def test_pending_session_ids_tracks_live_group_status() -> None:
    async def _tx(_payload: dict[str, object]) -> dict[str, object]:
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )
    doc = await service.create_group_transaction_batch(
        session_id="needs-input-session",
        actor="a1",
        title="Pending transaction",
        summary="Approve this transaction",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "impact_snapshot": {},
                "summary": "Transaction",
                "details": {},
            }
        ],
    )

    assert await service.get_pending_session_ids(
        ["needs-input-session", "other-session"],
        actor="a1",
    ) == {"needs-input-session"}

    await service.approve_all(doc.group_id, actor="a1", expected_version=doc.version)

    assert (
        await service.get_pending_session_ids(
            ["needs-input-session"],
            actor="a1",
        )
        == set()
    )


@pytest.mark.asyncio
async def test_live_summary_is_actor_scoped_compact_and_tracks_approval():
    async def write(_payload):
        return {"success": True, "large_receipt": "x" * 10000}

    service = ProposalService(
        store=InMemoryProposalStore(), executors={"create_transaction": write}
    )
    doc = await service.create_group_transaction_batch(
        session_id="chat",
        actor="owner",
        title="100 transactions",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10},
                "details": {},
                "summary": "row",
                "impact_snapshot": {},
            }
            for _ in range(100)
        ],
    )
    assert await service.get_session_summary("chat", actor="other") == []
    assert await service.get_session_summary("other", actor="owner") == []
    before = await service.get_session_summary("chat", actor="owner")
    assert before[0]["status"] == "pending"
    await service.approve_all(doc.group_id, actor="owner", expected_version=doc.version)
    after = await service.get_session_summary("chat", actor="owner")
    assert after[0]["status"] == "approved"
    assert after[0]["approved"] == 100
    assert after[0]["version"] == 2
    assert len(json.dumps(after)) < 600
    assert "large_receipt" not in json.dumps(after)


@pytest.mark.asyncio
async def test_create_group_two_items_edit_one_preserves_sibling_payload() -> None:
    store = InMemoryProposalStore()

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        return {"ok": True, "amount": payload.get("amount")}

    service = ProposalService(
        store=store,
        executors={"create_transaction": _tx},
    )
    doc = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="Two",
        summary="sum",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 1.0, "description": "A"},
                "impact_snapshot": {},
                "summary": "A",
                "details": {},
            },
            {
                "action_type": "create_transaction",
                "payload": {"amount": 2.0, "description": "B"},
                "impact_snapshot": {},
                "summary": "B",
                "details": {},
            },
        ],
    )
    item_b = next(i for i in doc.items if i.display_order == 2)
    item_a = next(i for i in doc.items if i.display_order == 1)

    updated = await service.edit_item(
        doc.group_id,
        item_b.item_id,
        actor="a1",
        patch={"amount": 99.0, "description": "B2"},
        expected_version=doc.version,
    )
    ib2 = next(i for i in updated.items if i.item_id == item_b.item_id)
    ia2 = next(i for i in updated.items if i.item_id == item_a.item_id)
    rev_a = updated.require_revision(ia2.current_revision_id)
    rev_b = updated.require_revision(ib2.current_revision_id)
    assert rev_a.payload["amount"] == 1.0
    assert rev_b.payload["amount"] == 99.0
    assert rev_b.payload["description"] == "B2"
    assert updated.version == doc.version + 1


@pytest.mark.asyncio
async def test_approve_all_version_conflict() -> None:
    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        del payload
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )
    doc = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="t",
        summary="s",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 1.0},
                "impact_snapshot": {},
                "summary": "x",
                "details": {},
            },
        ],
    )
    with pytest.raises(ProposalVersionConflictError):
        await service.approve_all(doc.group_id, actor="a1", expected_version=99)


@pytest.mark.asyncio
async def test_approve_all_runs_all_pending() -> None:
    calls: list[float] = []

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        calls.append(float(payload["amount"]))  # type: ignore[arg-type]
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )
    doc = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="t",
        summary="s",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "impact_snapshot": {},
                "summary": "a",
                "details": {},
            },
            {
                "action_type": "create_transaction",
                "payload": {"amount": 20.0},
                "impact_snapshot": {},
                "summary": "b",
                "details": {},
            },
        ],
    )
    out = await service.approve_all(
        doc.group_id,
        actor="a1",
        expected_version=doc.version,
    )
    assert sorted(calls) == [10.0, 20.0]
    assert out.status == "approved"
    assert all(i.status == "approved" for i in out.items)


@pytest.mark.asyncio
async def test_approve_item_can_patch_payload_and_supersede_siblings() -> None:
    calls: list[dict[str, object]] = []

    async def _save_budget_plan(payload: dict[str, object]) -> dict[str, object]:
        calls.append(dict(payload))
        return {"ok": True, "scope": payload.get("scope")}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"save_budget_plan": _save_budget_plan},
        editable_fields={"save_budget_plan": ("scope",)},
    )
    doc = await service.create_group(
        session_id="s1",
        actor="a1",
        kind="budget_plan",
        title="Budget scenarios",
        summary="Pick one",
        entries=[
            {
                "action_type": "save_budget_plan",
                "payload": {"month": "2026-05", "total_amount": 18000.0},
                "impact_snapshot": {},
                "summary": "A",
                "details": {},
            },
            {
                "action_type": "save_budget_plan",
                "payload": {"month": "2026-05", "total_amount": 19000.0},
                "impact_snapshot": {},
                "summary": "B",
                "details": {},
            },
        ],
    )
    first = doc.items[0]

    out = await service.approve_item(
        doc.group_id,
        first.item_id,
        actor="a1",
        expected_version=doc.version,
        patch={"scope": "this_month"},
        supersede_pending_siblings=True,
    )

    assert calls == [
        {"month": "2026-05", "total_amount": 18000.0, "scope": "this_month"}
    ]
    assert out.status == "approved"
    assert out.items[0].status == "approved"
    assert out.items[1].status == "superseded"
    assert out.require_revision(out.items[1].current_revision_id).status == "superseded"


@pytest.mark.asyncio
async def test_reject_item_rejects_only_that_row() -> None:
    async def _save_budget_plan(payload: dict[str, object]) -> dict[str, object]:
        del payload
        return {"ok": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"save_budget_plan": _save_budget_plan},
    )
    doc = await service.create_group(
        session_id="s1",
        actor="a1",
        kind="budget_plan",
        title="Budget scenarios",
        summary="Pick one",
        entries=[
            {
                "action_type": "save_budget_plan",
                "payload": {"month": "2026-05", "total_amount": 18000.0},
                "impact_snapshot": {},
                "summary": "A",
                "details": {},
            },
            {
                "action_type": "save_budget_plan",
                "payload": {"month": "2026-05", "total_amount": 19000.0},
                "impact_snapshot": {},
                "summary": "B",
                "details": {},
            },
        ],
    )

    out = await service.reject_item(
        doc.group_id,
        doc.items[0].item_id,
        actor="a1",
        expected_version=doc.version,
    )

    assert out.status == "pending"
    assert out.version == doc.version + 1
    assert out.items[0].status == "rejected"
    assert out.items[1].status == "pending"
    assert out.require_revision(out.items[0].current_revision_id).status == "rejected"
    assert out.require_revision(out.items[1].current_revision_id).status == "pending"


@pytest.mark.asyncio
async def test_cross_actor_group_mutations_are_blocked_before_executor_or_persist() -> (
    None
):
    calls: list[dict[str, object]] = []

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        calls.append(dict(payload))
        return {"ok": True}

    store = InMemoryProposalStore()
    service = ProposalService(
        store=store,
        executors={"create_transaction": _tx},
        editable_fields={"create_transaction": ("amount", "description")},
    )
    doc = await service.create_group_transaction_batch(
        session_id="s1",
        actor="a1",
        title="one",
        summary="s",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 5.0, "description": "coffee"},
                "impact_snapshot": {},
                "summary": "coffee",
                "details": {},
            },
        ],
    )

    with pytest.raises(KeyError):
        await service.approve_all(doc.group_id, actor="a2")
    with pytest.raises(KeyError):
        await service.reject_all(doc.group_id, actor="a2")
    with pytest.raises(KeyError):
        await service.edit_item(
            doc.group_id,
            doc.items[0].item_id,
            actor="a2",
            patch={"amount": 10.0},
        )
    assert calls == []
    unchanged = await service.get_group_document(doc.group_id, actor="a1")
    assert unchanged is not None
    assert unchanged.version == doc.version
    assert unchanged.status == "pending"
    assert unchanged.items[0].status == "pending"
    assert (
        unchanged.require_revision(unchanged.items[0].current_revision_id).status
        == "pending"
    )


@pytest.mark.asyncio
async def test_approve_all_rolls_back_every_write_and_retries_once() -> None:
    class _LedgerSession:
        def __init__(self) -> None:
            self.transactions: list[float] = []

    class _TransactionalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.ledger_session = _LedgerSession()

        @asynccontextmanager
        async def approval_unit_of_work(self, group_id: str, *, actor: str):
            before = list(self.ledger_session.transactions)
            try:
                async with super().approval_unit_of_work(
                    group_id,
                    actor=actor,
                ) as unit_of_work:
                    unit_of_work.session = self.ledger_session
                    yield unit_of_work
            except Exception:
                self.ledger_session.transactions = before
                raise

    store = _TransactionalStore()
    fail_second = True
    execution_count = 0

    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        nonlocal execution_count, fail_second
        context = require_command_execution()
        assert context.session is store.ledger_session
        amount = float(payload["amount"])  # type: ignore[arg-type]
        context.session.transactions.append(amount)
        execution_count += 1
        if amount == 20.0 and fail_second:
            raise RuntimeError("second transaction failed")
        return {"transaction_id": f"tx-{int(amount)}"}

    service = ProposalService(
        store=store,
        executors={"create_transaction": _tx},
    )
    created = await service.create_group_transaction_batch(
        session_id="s-atomic",
        actor="a1",
        title="Two transactions",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "summary": "first",
            },
            {
                "action_type": "create_transaction",
                "payload": {"amount": 20.0},
                "summary": "second",
            },
        ],
    )

    with pytest.raises(RuntimeError, match="second transaction failed"):
        await service.approve_all(
            created.group_id,
            actor="a1",
            expected_version=created.version,
        )

    after_failure = await service.get_group_document(created.group_id, actor="a1")
    assert after_failure is not None
    assert after_failure.status == "pending"
    assert after_failure.version == created.version
    assert all(item.status == "pending" for item in after_failure.items)
    assert store.ledger_session.transactions == []

    fail_second = False
    approved = await service.approve_all(
        created.group_id,
        actor="a1",
        expected_version=created.version,
    )
    retried = await service.approve_all(
        created.group_id,
        actor="a1",
        expected_version=created.version,
    )

    assert approved.status == "approved"
    assert retried == approved
    assert store.ledger_session.transactions == [10.0, 20.0]
    assert execution_count == 4
    assert all(
        str(
            approved.require_revision(item.current_revision_id).payload.get(
                "idempotency_key"
            )
        ).startswith(f"proposal:transaction:{created.group_id}:")
        for item in approved.items
    )


@pytest.mark.asyncio
async def test_approval_executor_repositories_share_the_locked_unit_of_work() -> None:
    class _LedgerSession:
        pass

    class _TransactionalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.ledger_session = _LedgerSession()

        @asynccontextmanager
        async def approval_unit_of_work(self, group_id: str, *, actor: str):
            async with super().approval_unit_of_work(
                group_id,
                actor=actor,
            ) as unit_of_work:
                unit_of_work.session = self.ledger_session
                yield unit_of_work

    store = _TransactionalStore()

    async def _repository_backed_executor(
        _payload: dict[str, object],
    ) -> dict[str, object]:
        async with session_scope() as session:
            assert session is store.ledger_session
        return {"ok": True}

    service = ProposalService(
        store=store,
        executors={"create_subscription": _repository_backed_executor},
    )
    created = await service.create_single_item_group(
        session_id="s-shared-uow",
        actor="a1",
        action_type="create_subscription",
        title="Subscription",
        summary="Create subscription",
        payload={"name": "Service"},
    )

    approved = await service.approve_all(
        created.group_id,
        actor="a1",
        expected_version=created.version,
    )

    assert approved.status == "approved"


@pytest.mark.asyncio
async def test_nontransaction_effect_rolls_back_when_proposal_save_fails() -> None:
    class _LedgerSession:
        def __init__(self) -> None:
            self.effects: list[str] = []

    class _FailingSaveStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.ledger_session = _LedgerSession()

        @asynccontextmanager
        async def approval_unit_of_work(self, group_id: str, *, actor: str):
            before = list(self.ledger_session.effects)
            try:
                async with super().approval_unit_of_work(
                    group_id,
                    actor=actor,
                ) as unit_of_work:
                    unit_of_work.session = self.ledger_session

                    async def _fail_save(
                        _document: dict[str, object],
                        *,
                        expected_version: int,
                    ) -> None:
                        del expected_version
                        raise RuntimeError("proposal CAS write failed")

                    unit_of_work.save_group = _fail_save  # type: ignore[method-assign]
                    yield unit_of_work
            except Exception:
                self.ledger_session.effects = before
                raise

    store = _FailingSaveStore()

    async def _subscription_executor(
        _payload: dict[str, object],
    ) -> dict[str, object]:
        async with session_scope() as session:
            session.effects.append("subscription-created")
        return {"subscription_id": "sub-1"}

    service = ProposalService(
        store=store,
        executors={"create_subscription": _subscription_executor},
    )
    created = await service.create_single_item_group(
        session_id="s-save-failure",
        actor="a1",
        action_type="create_subscription",
        title="Subscription",
        summary="Create subscription",
        payload={"name": "Service"},
    )

    with pytest.raises(RuntimeError, match="proposal CAS write failed"):
        await service.approve_item(
            created.group_id,
            created.items[0].item_id,
            actor="a1",
            expected_version=created.version,
        )

    current = await service.get_group_document(created.group_id, actor="a1")
    assert current is not None
    assert current.status == "pending"
    assert current.items[0].status == "pending"
    assert store.ledger_session.effects == []


@pytest.mark.asyncio
async def test_concurrent_approve_all_serializes_to_one_execution() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    execution_count = 0

    async def _tx(_payload: dict[str, object]) -> dict[str, object]:
        nonlocal execution_count
        execution_count += 1
        started.set()
        await release.wait()
        return {"transaction_id": "tx-once"}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )
    created = await service.create_group_transaction_batch(
        session_id="s-concurrent",
        actor="a1",
        title="One transaction",
        summary="",
        entries=[
            {
                "action_type": "create_transaction",
                "payload": {"amount": 10.0},
                "summary": "one",
            }
        ],
    )

    first = asyncio.create_task(
        service.approve_all(
            created.group_id,
            actor="a1",
            expected_version=created.version,
        )
    )
    await started.wait()
    concurrent_retry = asyncio.create_task(
        service.approve_all(
            created.group_id,
            actor="a1",
            expected_version=created.version,
        )
    )
    await asyncio.sleep(0)
    release.set()
    first_result, retry_result = await asyncio.gather(first, concurrent_retry)

    assert first_result.status == "approved"
    assert retry_result == first_result
    assert execution_count == 1
