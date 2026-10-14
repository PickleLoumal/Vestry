import asyncio
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from vestry.application.services.proposal_models import grouped_tool_result
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_proposal_service
from vestry.presentation.routers.agents import router


async def create(
    service, *, actor="owner", kind="proposal_group", entries=None, **kwargs
):
    return await service.create_group(
        actor=actor,
        session_id="chat",
        kind=kind,
        title="Change",
        summary="",
        entries=entries
        or [{"action_type": "change", "payload": {}, "summary": "Change"}],
        **kwargs,
    )


@pytest.mark.asyncio
async def test_opt_in_is_actor_owned_durable_and_only_applies_to_new_proposals():
    calls = []

    async def execute(payload):
        calls.append(payload)
        return {"saved": True}

    store = InMemoryProposalStore()
    service = ProposalService(store=store, executors={"change": execute})
    old = await create(service)
    assert old.status == "pending"
    grant = await service.set_approval_mode(actor="owner", mode="approve_for_me")
    assert (
        await service.set_approval_mode(actor="owner", mode="approve_for_me") == grant
    )
    assert (
        await service.get_group_document(old.group_id, actor="owner")
    ).status == "pending"
    assert (await create(service, actor="someone-else")).status == "pending"
    # A new service instance reads the persisted preference, not process-local mode.
    restarted = ProposalService(store=store, executors={"change": execute})
    approved = await create(restarted)
    assert approved.status == "approved"
    assert approved.approval_grant == grant
    assert approved.version == 2
    assert approved.items[0].execution_result == {"saved": True}
    # Retry from either old or current version is a read, not another write.
    for version in (1, 2):
        assert (
            await restarted.approve_all(
                approved.group_id, actor="owner", expected_version=version
            )
            == approved
        )
    await service.set_approval_mode(actor="owner", mode="manual")
    assert (await create(restarted)).status == "pending"
    assert len(calls) == 1
    assert (
        await restarted.get_group_document(approved.group_id, actor="owner")
    ).approval_grant == grant
    assert (
        await restarted.get_group_document(approved.group_id, actor="someone-else")
        is None
    )


@pytest.mark.asyncio
async def test_all_kinds_use_canonical_executor_and_publish_committed_tool_state():
    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"change": lambda _: asyncio.sleep(0, result={"id": "saved"})},
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    for kind in (
        "transaction_batch",
        "account_change",
        "category_change",
        "subscription",
        "installment",
        "goal",
        "credit_card_payment",
        "credit_card_statement_control",
        "ledger_history_repair",
        "budget_plan",
    ):
        approved = await create(service, kind=kind)
        result = grouped_tool_result(document=approved, summary="Ready for approval")
        assert result["proposal_group"]["status"] == "approved"
        assert result["proposal_group"]["items"][0]["execution_result"] == {
            "id": "saved"
        }
        projection = project_model_output(result, "interaction_ref")
        assert projection["proposal_state"]["status"] == "approved"
        assert "executed automatically" in projection["summary"]
        assert "proposal_group" not in projection


@pytest.mark.asyncio
async def test_validation_failure_preserves_reviewable_card_and_manual_retry():
    calls = []
    fail = True

    async def normalize(payload):
        if fail:
            raise ValueError("missing required account")
        return payload

    async def execute(payload):
        calls.append(payload)
        return {"saved": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"change": execute},
        payload_normalizers={"change": normalize},
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    pending = await create(service)
    assert pending.status == "pending"
    assert pending.automatic_approval_error
    assert not calls
    assert (
        grouped_tool_result(document=pending, summary="Ready")["summary"]
        == pending.automatic_approval_error
    )
    fail = False
    done = await service.approve_item(
        pending.group_id,
        pending.items[0].item_id,
        actor="owner",
        expected_version=pending.version,
    )
    assert done.status == "approved"
    assert done.automatic_approval_error is None
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_cancellation_does_not_turn_into_failed_auto_approval_or_retry():
    async def execute(_):
        raise asyncio.CancelledError()

    service = ProposalService(
        store=InMemoryProposalStore(), executors={"change": execute}
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    with pytest.raises(asyncio.CancelledError):
        await create(service)


@pytest.mark.asyncio
async def test_mode_revoked_between_creation_and_execution_prevents_write():
    store = InMemoryProposalStore()
    calls = []
    service = ProposalService(
        store=store,
        executors={"change": lambda p: asyncio.sleep(0, result=calls.append(p))},
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    original = store.get_approval_preferences

    async def revoke(actor):
        grant = await original(actor)
        await store.set_approval_mode(actor, "manual")
        return grant

    store.get_approval_preferences = revoke
    assert (await create(service)).status == "pending"
    assert not calls


@pytest.mark.asyncio
async def test_mutually_exclusive_budget_options_do_not_overwrite_each_other():
    calls = []
    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"change": lambda p: asyncio.sleep(0, result=calls.append(p))},
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    group = await create(
        service,
        kind="budget_plan",
        entries=[
            {"action_type": "change", "payload": {"amount": n}, "summary": str(n)}
            for n in (10, 20)
        ],
    )
    assert group.status == "pending"
    assert group.automatic_approval_error
    assert not calls


@pytest.mark.asyncio
async def test_preferences_api_rejects_actor_and_grant_injection():
    service = ProposalService(store=InMemoryProposalStore(), executors={})
    app = FastAPI()
    app.include_router(router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(int=1),
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_proposal_service] = lambda: service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get("/agents/proposal-approval-preferences")).json()[
            "mode"
        ] == "manual"
        assert (
            await client.put(
                "/agents/proposal-approval-preferences",
                json={"mode": "approve_for_me", "actor": "victim"},
            )
        ).status_code == 422
        response = await client.put(
            "/agents/proposal-approval-preferences", json={"mode": "approve_for_me"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["grant_id"]
        assert (await service.get_approval_preferences(actor="victim")).mode == "manual"
