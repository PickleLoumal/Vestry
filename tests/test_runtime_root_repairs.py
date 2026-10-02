"""Regressions at the producer/consumer seams exposed by the runtime audit."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from vestry.agents.quant.models import FinancialStructure
from vestry.agents.quant.tools import quant_get_balance_impl
from vestry.application.services.quant_tool_contract import QuantBalance


def test_progress_uses_observations_not_fresh_references_and_capture_times():
    from decimal import Decimal

    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.references import (
        ModelEvidenceReferenceIndex,
        model_evidence_cell,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.model_loop import _tool_frontier_fingerprint

    def fingerprint(
        identity,
        *,
        source="ledger",
        amount="100",
        revision="ledger-7",
        period="2026-09",
        captured="2026-09-28T12:00:00Z",
        extra=None,
    ):
        run = AttributionRun.open(run_id=identity, session_id="session")
        draft = EvidenceDraft(
            source=source,
            kind="fact",
            label="Balance",
            display_value=f"{amount} HKD",
            quantity=CanonicalQuantity(
                decimal_value=Decimal(amount),
                dimension="currency",
                canonical_unit="HKD",
                currency="HKD",
                temporal_scope=period,
            ),
            source_revision=revision,
            locator="balance.net_worth",
            captured_at=captured,
        )
        if identity == "later":
            run.ingest_tool_result(
                call_id="unrelated",
                tool_name="balance",
                drafts=[draft.model_copy(update={"locator": "unrelated"})],
            )
        handle = run.ingest_tool_result(
            call_id=identity, tool_name="balance", drafts=[draft]
        )[0]
        snapshot = run.freeze()
        index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        ref = index.reference_by_evidence_id[handle.evidence_id]
        cell = model_evidence_cell(
            ref, index.evidence_by_reference[ref].model_dump(mode="json")
        )
        if extra:
            cell.update(extra)
        calls = [
            SimpleNamespace(
                call_id=identity, effective_tool_name="balance", arguments={}
            )
        ]
        return _tool_frontier_fingerprint(
            calls, [{"call_id": identity, "output": cell}], snapshot=snapshot
        )

    first = fingerprint("first")
    assert first == fingerprint("later", captured="2026-09-28T12:01:00Z")
    assert first != fingerprint("later", amount="101")
    assert first != fingerprint("later", revision="ledger-8")
    assert first != fingerprint("later", period="2026-08")
    assert first != fingerprint("later", extra={"pending_operations": 1})
    assert fingerprint("first", source="market") != fingerprint(
        "later", source="market", captured="2026-09-28T12:01:00Z"
    )


@pytest.mark.parametrize(
    "text",
    [
        "这笔 {value} 足以保证未来投资盈利。",
        "每月净收入为 {value}。",
        "This balance of {value} guarantees future investment profits.",
        "Monthly net income is {value}.",
    ],
)
def test_valid_balance_binding_cannot_verify_an_unrelated_predicate(text):
    from decimal import Decimal

    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun

    run = AttributionRun.open(run_id="run", session_id="session")
    handle = run.ingest_tool_result(
        call_id="read",
        tool_name="balance",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="100 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-7",
                locator="balance.net_worth",
            )
        ],
    )[0]
    compiled = AnswerAttributor.compile(
        raw_markdown=text.format(value=f"[100 HKD](value:{handle.alias})"),
        evidence=run.freeze(),
    )
    assert all(a.confidence == 0 for a in compiled.attribution.assessments)
    assert any(
        "SEMANTIC_CHECK_PENDING" in a.reason_codes
        for a in compiled.attribution.assessments
    )


def _structure(**changes):
    return {
        "liquid_assets": 100.0,
        "cash_assets": 50.0,
        "liquidity_coverage": {
            "state": "available",
            "months": 2.0,
            "liquid_assets": 100.0,
            "average_monthly_expense": 50.0,
        },
        "mortgage_debt": 0.0,
        "other_debt": 0.0,
        "installment_commitments": 0.0,
        **changes,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "currency, amount, expected", [("HKD", 50.0, 50.0), ("KWD", 50.0005, 50.001)]
)
async def test_balance_tool_returns_one_strict_financial_structure(
    currency, amount, expected
):
    async def read(**_kwargs):
        return {
            "total_assets": 100.0,
            "total_liabilities": 0.0,
            "net_worth": 100.0,
            "reporting_currency": currency,
            "assets_breakdown": [],
            "financial_structure": _structure(cash_assets=amount),
        }

    result = await quant_get_balance_impl(
        SimpleNamespace(sql_repo=SimpleNamespace(get_net_worth=read))
    )
    balance = QuantBalance.model_validate(result["balance"])
    assert isinstance(balance.financial_structure, FinancialStructure)
    assert balance.financial_structure.cash_assets == expected
    assert "report" not in result


@pytest.mark.parametrize(
    "change",
    [
        {"unknown_amount": 1},
        {"cash_assets": float("nan")},
        {"liquid_assets": float("inf")},
        {"installment_commitments": -1},
    ],
)
def test_financial_structure_rejects_invalid_data_in_both_views(change):
    with pytest.raises(ValidationError):
        FinancialStructure.model_validate(_structure(**change))
    with pytest.raises(ValidationError):
        QuantBalance.model_validate(
            {
                "total_assets": 100.0,
                "total_liabilities": 0.0,
                "net_worth": 100.0,
                "liquid_assets": 100.0,
                "currency": "HKD",
                "financial_structure": _structure(**change),
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["failed", "interrupted"])
@pytest.mark.parametrize("client_id", ["correction", None])
async def test_unsuccessful_terminal_commits_and_replays_accepted_inputs(
    kind, client_id
):
    from tests.test_chat_run_events_rollout_items import _FakeMemory
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_pool import ToolPoolRequest, tool_pool_request_payload
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
    from vestry.runtime.contracts import (
        RunError,
        RunFailedEvent,
        RunInterruptedEvent,
        RunStartedEvent,
    )
    from vestry.runtime.durable_intent import (
        IntentContractSnapshot,
        IntentFrontierCheckpoint,
        NullDurableIntentCheckpointStore,
    )
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.session_actor import SessionActor
    from vestry.runtime.transcript_items import (
        response_item_from_function_call,
        response_item_from_function_call_output,
        response_item_from_message,
    )

    class IntentStore(NullDurableIntentCheckpointStore):
        checkpoint = None

        async def read_checkpoint(self, **identity):
            assert identity == {
                "user_id": "user",
                "session_id": "thread",
                "run_id": "run",
            }
            return self.checkpoint

    memory, intents = _FakeMemory(), IntentStore()

    class Journal(ChatRunEventStore):
        async def append_thread_items(self, **kwargs):
            return await self.append_thread_items_on_connection(memory.conn, **kwargs)

    journal = Journal(memory=memory)
    control = InMemoryChatTurnControl(intent_store=intents, event_store=journal)
    admitted = IntentFrontierCheckpoint(
        phase="admitted",
        run_id="run",
        session_id="thread",
        user_id="user",
        actor="user",
        query="Original question",
        provider="test",
        provider_model="test",
        runtime_metadata={},
        frontier_index=0,
    )
    await control.admit_start(
        checkpoint=admitted,
        lease_id="lease",
        kind="regular",
        client_user_message_id="root",
        input_items=({"type": "text", "text": "Original question"},),
    )
    await control.steer(
        user_id="user",
        thread_id="thread",
        expected_turn_id="run",
        client_user_message_id=client_id,
        input_items=({"type": "text", "text": "Accepted correction"},),
    )
    await control.drain_pending_inputs(
        user_id="user", thread_id="thread", turn_id="run"
    )
    # This input was accepted but never committed to the executing loop.
    await control.steer(
        user_id="user",
        thread_id="thread",
        expected_turn_id="run",
        client_user_message_id="pending",
        input_items=({"type": "text", "text": "Pending correction"},),
    )
    internal = [
        response_item_from_message(
            role="user",
            content="Accepted correction",
            run_id="run",
            client_user_message_id=client_id,
        ),
        response_item_from_function_call(
            run_id="run",
            call_id="read",
            wire_tool_name="read_balance",
            effective_tool_name="read_balance",
            tool_ref="read_balance@1",
            arguments="{}",
        ),
        response_item_from_function_call_output(
            run_id="run", call_id="read", output='{"balance":100}'
        ),
    ]
    intents.checkpoint = IntentFrontierCheckpoint(
        **{
            **admitted.model_dump(mode="python"),
            "phase": "frontier",
            "frontier_index": 1,
            "tool_pool_request": tool_pool_request_payload(
                ToolPoolRequest(provider="test", model="test")
            ),
            "loop_state": ResponsesLoopState.create(
                response_items=tuple(
                    i.model_dump(mode="json", exclude_none=True) for i in internal
                )
            ),
            "attribution_snapshot": AttributionRun.open(
                run_id="run", session_id="thread"
            )
            .freeze()
            .model_dump(mode="json"),
            "contract_snapshot": IntentContractSnapshot.create(
                system_prompt="SYS",
                active_user_request="Original question",
                tool_snapshot_id="sha256:" + "1" * 64,
                provider="test",
                provider_model="test",
            ),
        }
    )
    actor = SessionActor(
        "thread",
        owner_user_id="user",
        coordinator=object(),
        event_store=journal,
        turn_control=control,
        intent_checkpoint_store=intents,
    )
    terminal = (
        RunFailedEvent(
            run_id="run",
            sequence=10,
            error=RunError(code="TEST", message="failure", retryable=False),
        )
        if kind == "failed"
        else RunInterruptedEvent(run_id="run", sequence=10)
    )
    await actor._commit_terminal(
        run_id="run",
        query="Original question",
        events=[
            RunStartedEvent(
                run_id="run", sequence=0, input="Original question", thread_id="thread"
            )
        ],
        terminal=terminal,
    )
    transcript = await CanonicalChatTranscriptStore.from_turn_control(
        control, "thread", user_id="user"
    )
    history = transcript.history_messages()
    user_text = [item["content"] for item in history if item.get("role") == "user"]
    assert user_text[:2] == ["Original question", "Accepted correction"]
    assert len(user_text) == 3
    assert "Pending correction" not in str(history)
    assert not any(item.get("role") == "assistant" for item in history)
    assert [item["type"] for item in history].count("function_call_output") == 1
    assert [row["item_kind"] for row in memory.conn.rows][-2:] == [
        "attribution_frontier",
        "emitted_event",
    ]
    assert (
        await control.get_turn(user_id="user", thread_id="thread", turn_id="run")
    ).status.value == kind
    assert control._inputs[("user", "thread", "run")][-1].state == "cancelled"


@pytest.mark.asyncio
async def test_terminal_commit_excludes_concurrent_steer_until_lifecycle_finishes():
    import asyncio

    from tests.test_chat_turn_control import _completed, _control, _EventStore, _start
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    class GatedJournal(_EventStore):
        def __init__(self):
            super().__init__()
            self.entered, self.release = asyncio.Event(), asyncio.Event()

        async def commit_terminal(self, **_kwargs):
            self.entered.set()
            await self.release.wait()
            return []

    journal = GatedJournal()
    control = _control(journal)
    await _start(control, "turn")
    commit = asyncio.create_task(
        control.commit_terminal(
            user_id="user-1",
            thread_id="thread-1",
            turn_id="turn",
            items=[],
            terminal=_completed("turn"),
        )
    )
    await journal.entered.wait()
    steer = asyncio.create_task(
        control.steer(
            user_id="user-1",
            thread_id="thread-1",
            expected_turn_id="turn",
            client_user_message_id="late",
            input_items=({"type": "text", "text": "late"},),
        )
    )
    await asyncio.sleep(0)
    assert not steer.done()
    journal.release.set()
    await commit
    with pytest.raises(ChatTurnControlError, match="no active turn"):
        await steer
    assert not any(
        item.client_user_message_id == "late"
        for item in control._inputs[("user-1", "thread-1", "turn")]
    )
