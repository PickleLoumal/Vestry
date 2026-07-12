from __future__ import annotations

import pytest

from vestry.application.services.proposals import (
    ProposalService,
    ProposalVersionConflictError,
)
from vestry.application.services.proposals_store import InMemoryProposalStore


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

    assert await service.get_pending_session_ids(
        ["needs-input-session"],
        actor="a1",
    ) == set()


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
async def test_legacy_proposal_alias_round_trip() -> None:
    async def _tx(payload: dict[str, object]) -> dict[str, object]:
        del payload
        return {"transaction_id": "t1"}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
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
                "legacy_proposal_id": "prop_manual",
            },
        ],
    )
    assert doc.items[0].legacy_proposal_id == "prop_manual"
    rec = await service.get_proposal("prop_manual", actor="a1")
    assert rec is not None
    assert rec.proposal_id == "prop_manual"
    assert rec.status == "pending"
    approved = await service.approve_proposal("prop_manual", actor="a1")
    assert approved.status == "approved"
    assert approved.execution_result == {"transaction_id": "t1"}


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
                "legacy_proposal_id": "prop_manual",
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
    with pytest.raises(KeyError):
        await service.approve_proposal("prop_manual", actor="a2")
    with pytest.raises(KeyError):
        await service.reject_proposal("prop_manual", actor="a2")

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
