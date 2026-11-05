"""No live models or user data: durable admission and private Git checkpoints."""

import pytest

from vestry.memories.config import MemoryConfig
from vestry.memories.publication import checkout
from vestry.memories.recovery import MemoryClient, restore_workspace, save_workspace
from vestry.memories.store import PHASE2, STAGE1, MemoryBudgetExceeded, MemoryStore
from vestry.memories.workspace import prepare_workspace


@pytest.mark.asyncio
async def test_waiting_for_online_token_does_not_admit_model_requests(
    tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    from vestry.config import settings
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.runtime.online_session import (
        OnlineSessionRequired,
        clear_online_session,
    )

    monkeypatch.setattr(settings, "inference_mode", "managed")
    monkeypatch.setattr(settings, "inference_gateway_url", "https://inference.example")
    clear_online_session()
    store = MemoryStore(tmp_path / "memory.sqlite")
    claim = store.claim_stage1("thread", "worker", 1, max_running_jobs=2)
    native = AsyncMock()
    client = MemoryClient(
        native,
        store=store,
        kind=STAGE1,
        key="thread",
        token=claim.ownership_token,
        config=MemoryConfig(),
        provider="deepseek",
    )
    with ledger_owner_scope("owner"):
        for _ in range(3):
            with pytest.raises(OnlineSessionRequired):
                await client.create(model="test", input="Remember", stream=True)
    native.create.assert_not_called()
    assert store.job(STAGE1, "thread")["request_count"] == 0


def reserve(store, token, limit=3):
    store.reserve_request(
        PHASE2, "global", token, max_requests=limit, max_tokens=1000, max_cost=1000
    )


def test_cancellation_restart_and_new_sources_do_not_refund_budget(tmp_path):
    path = tmp_path / "memory.sqlite"
    for index in range(3):
        store = MemoryStore(path)
        store.enqueue_consolidation(index)
        claim = store.claim_phase2("worker")
        reserve(store, claim.ownership_token)
        store.release_job(PHASE2, "global", claim.ownership_token)
    store = MemoryStore(path)
    claim = store.claim_phase2("restarted", user_requested=True)
    with pytest.raises(MemoryBudgetExceeded):
        reserve(store, claim.ownership_token)
    assert store.job(PHASE2, "global")["request_count"] == 3
    # Only completion followed by a genuinely new batch renews the budget.
    store.finish_phase2(claim.ownership_token, 2, [])
    store.enqueue_consolidation(3)
    next_claim = store.claim_phase2("worker")
    reserve(store, next_claim.ownership_token)
    assert store.job(PHASE2, "global")["request_count"] == 1


def test_expired_or_replaced_lease_cannot_spend(tmp_path):
    now = [10]
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: now[0])
    first = store.claim_phase2("worker", lease_seconds=5)
    now[0] = 16
    with pytest.raises(RuntimeError, match="lease lost"):
        reserve(store, first.ownership_token)
    second = store.claim_phase2("replacement")
    with pytest.raises(RuntimeError, match="lease lost"):
        reserve(store, first.ownership_token)
    reserve(store, second.ownership_token)


def test_exhausted_job_stops_background_retries_and_explicitly_continues(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite")
    first = store.claim_phase2("worker")
    reserve(store, first.ownership_token, limit=1)
    with pytest.raises(MemoryBudgetExceeded) as failure:
        reserve(store, first.ownership_token, limit=1)
    assert (failure.value.dimension, failure.value.used, failure.value.limit) == (
        "requests",
        1,
        1,
    )
    store.save_checkpoint(first.ownership_token, {"workspace": "existing-progress"})
    store.exhaust_job(PHASE2, "global", first.ownership_token, str(failure.value))
    store.enqueue_consolidation(100)
    assert store.claim_phase2("background").status == "skipped_budget_exhausted"
    resumed = store.claim_phase2("user", user_requested=True)
    assert resumed.status == "claimed"
    reserve(store, resumed.ownership_token, limit=1)
    assert "existing-progress" in store.job(PHASE2, "global")["checkpoint"]


def test_exhausted_extraction_requires_explicit_continuation(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite")

    def claim(*, user_requested=False, source=100):
        return store.claim_stage1(
            "thread",
            "worker",
            source,
            max_running_jobs=1,
            user_requested=user_requested,
        )

    first = claim()
    store.reserve_request(
        STAGE1,
        "thread",
        first.ownership_token,
        max_requests=1,
        max_tokens=1000,
        max_cost=1000,
    )
    with pytest.raises(MemoryBudgetExceeded) as failure:
        store.reserve_request(
            STAGE1,
            "thread",
            first.ownership_token,
            max_requests=1,
            max_tokens=1000,
            max_cost=1000,
        )
    store.exhaust_job(STAGE1, "thread", first.ownership_token, str(failure.value))
    assert claim(source=200).status == "skipped_budget_exhausted"
    resumed = claim(user_requested=True)
    assert resumed.status == "claimed"
    assert store.job(STAGE1, "thread")["request_count"] == 0


def test_reported_usage_is_idempotent_and_stops_later_requests(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite")
    claim = store.claim_phase2("worker")
    reserve(store, claim.ownership_token)
    for _ in range(2):
        store.account_response(
            PHASE2,
            "global",
            claim.ownership_token,
            response_id="r1",
            tokens=1000,
            cost=1200,
        )
    row = store.job(PHASE2, "global")
    assert row["token_count"] == 1000
    assert row["cost_usd_ticks"] == 1200
    with pytest.raises(MemoryBudgetExceeded):
        reserve(store, claim.ownership_token)


def test_restore_uses_committed_frontier_not_partial_tool_writes(tmp_path):
    published = tmp_path / "memories"
    prepare_workspace(published)
    store = MemoryStore(tmp_path / "memory.sqlite")
    token = store.claim_phase2("worker").ownership_token
    working = tmp_path / ".memory-consolidate-first/memories"
    base = checkout(published, working)
    (working / "note.md").write_text("finished tool")
    save_workspace(working, store, token, {"base": base, "phase": "generating"})
    import json

    saved = json.loads(store.job(PHASE2, "global")["checkpoint"])
    (working / "note.md").write_text("partial interrupted tool")
    target = tmp_path / ".memory-consolidate-second/memories"
    restore_workspace(tmp_path, target, saved)
    assert (target / "note.md").read_text() == "finished tool"
    assert not (target / ".git/objects/info/alternates").exists()


@pytest.mark.asyncio
async def test_actual_adapter_attempt_guard_counts_retries_and_cancelled_calls(
    tmp_path,
):
    from vestry.infrastructure import credit_costs
    from vestry.infrastructure.clients.responses_types import ResponseCompleted

    store = MemoryStore(tmp_path / "memory.sqlite")
    token = store.claim_phase2("worker").ownership_token
    sent = []

    class Adapter:
        async def create(self, **_kwargs):
            async def stream():
                # Actual pre-network hook also covers adapter retries.
                for index in range(3):
                    credit_costs._request_guard.get()()
                    sent.append(index)
                yield ResponseCompleted(response_id="done", usage={})

            return stream()

    client = MemoryClient(
        Adapter(),
        store=store,
        kind=PHASE2,
        key="global",
        token=token,
        config=MemoryConfig(max_consolidation_requests=2),
        provider="deepseek",
    )
    with pytest.raises(MemoryBudgetExceeded):
        async for _ in await client.create(model="deepseek-v4-flash", stream=True):
            pass
    assert sent == [0, 1]
    assert credit_costs._request_guard.get() is None


@pytest.mark.asyncio
async def test_budget_is_enforced_before_real_accounting_or_network_attempt(tmp_path):
    from vestry.infrastructure.credit_costs import (
        provider_request_guard,
        start_provider_usage_attempt,
    )

    store = MemoryStore(tmp_path / "memory.sqlite")
    token = store.claim_phase2("worker").ownership_token
    # If the guard did not run first this would open the real ledger session.
    with (
        provider_request_guard(lambda: reserve(store, token, limit=0)),
        pytest.raises(MemoryBudgetExceeded),
    ):
        await start_provider_usage_attempt(
            provider="deepseek",
            provider_account_id="test-budget",
            model="deepseek-v4-flash",
            usage_kind="inference",
            input_type=None,
            user_id="test",
            scenario="memory_generation",
            run_id="run",
            session_id="session",
        )
