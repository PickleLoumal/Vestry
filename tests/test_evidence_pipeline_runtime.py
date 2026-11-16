"""Cross-layer proof for explicitly attributed evidence publication.

The fast test runs a synthetic source through the production tool contract,
AnswerVerifier, and VestryLoop. The integration test adds SessionActor and the
real PostgreSQL event/proof stores, using a uniquely created disposable
database.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from collections.abc import AsyncGenerator
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from tests.support.responses import assistant_message_events
from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.attribution.anchors import value_anchor
from vestry.attribution.source_snapshot import (
    ToolResultProofRef,
    ToolResultSnapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.repositories.ledger import LedgerReportingContext
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.prompts.date_header import get_date_header
from vestry.runtime.chat_protocol import protocol_record_notification
from vestry.runtime.chat_run_events import (
    ITEM_KIND_ATTRIBUTION_FRONTIER,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ChatRunEventStore,
)
from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    EvidenceFrontierUpdatedEvent,
    RunCompletedEvent,
    ToolResultEvent,
    VerificationEvent,
)
from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.execution import build_loop_services
from vestry.runtime.loop.models import (
    TurnRequest,
    TurnStatus,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.session_actor import SessionActor, TurnStartOp

RUN_ID = "stage5-evidence-pipeline-run"
SESSION_ID = "stage5-evidence-pipeline-session"
USER_ID = "stage5-evidence-pipeline-user"
LEDGER_ID = "stage5-evidence-pipeline-ledger"
CALL_ID = "stage5-balance-call"
FIXTURE_BUSINESS_DATE = date(2026, 7, 28)
FIXTURE_AS_OF = FIXTURE_BUSINESS_DATE.isoformat()
QUERY = (
    "Call fixture_balance with include_breakdown=false and report the four "
    "exact balance figures."
)
FINAL_TEXT = (
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Net Worth is 12,345.67 HKD. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Total Assets are 20,000.00 HKD. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Total Liabilities are 7,654.33 HKD. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Liquid Assets are 5,000.00 HKD."
)
FINAL_DRAFT = (
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Net Worth is [value:v1]. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Total Assets are [value:v2]. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Total Liabilities are [value:v3]. "
    f"For ledger:{LEDGER_ID} on {FIXTURE_AS_OF}, Liquid Assets are [value:v4]."
)
DISPLAY_VALUES = {
    "12,345.67 HKD",
    "20,000.00 HKD",
    "7,654.33 HKD",
    "5,000.00 HKD",
    "0.00 HKD",
}


def _freeze_fixture_business_date(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolver(**_kwargs: object) -> date:
        return FIXTURE_BUSINESS_DATE

    monkeypatch.setattr("vestry.runtime.loop.context.ledger_business_date", resolver)
    monkeypatch.setattr(
        "vestry.application.services.financial_context.ledger_business_date",
        resolver,
    )


class _BalanceRepository:
    def __init__(self) -> None:
        self.balance_reads = 0

    async def get_net_worth(self, *, as_of: date | None = None) -> dict[str, Any]:
        assert as_of == FIXTURE_BUSINESS_DATE
        self.balance_reads += 1
        return {
            "total_assets": Decimal("20000.00"),
            "total_liabilities": Decimal("7654.33"),
            "net_worth": Decimal("12345.67"),
            "reporting_currency": "HKD",
            "financial_structure": {
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": Decimal("5000.00"),
                    "average_monthly_expense": None,
                    "reason": "Not required for the balance fixture.",
                },
                "mortgage_debt": Decimal("0.00"),
                "other_debt": Decimal("7654.33"),
                "installment_commitments": Decimal("0.00"),
                "liquid_assets": Decimal("5000.00"),
            },
        }

    async def resolved_ledger_id(self) -> str:
        return LEDGER_ID

    async def get_reporting_currency(self) -> str:
        return "HKD"


class _ScriptedResponsesClient:
    enabled = True

    def __init__(self) -> None:
        self.create_calls: list[dict[str, Any]] = []
        self._streams = [
            [
                ResponseToolCall(
                    call_id=CALL_ID,
                    tool_name="fixture_balance",
                    arguments=('{"as_of":"2026-07-28","include_breakdown":false}'),
                ),
                ResponseCompleted(
                    response_id="stage5-tool-response",
                    usage={"input_tokens": 10, "output_tokens": 4},
                ),
            ],
            [
                *assistant_message_events(FINAL_DRAFT),
                ResponseCompleted(
                    response_id="stage5-final-response",
                    usage={"input_tokens": 5, "output_tokens": 32},
                ),
            ],
        ]

    async def create(self, **kwargs: Any) -> AsyncGenerator[Any, None]:
        self.create_calls.append(kwargs)
        events = self._streams.pop(0)
        if len(self.create_calls) == 2:
            cells = []

            def collect(value):
                if isinstance(value, dict):
                    if "value_marker" in value:
                        cells.append(value)
                    for item in value.values():
                        collect(item)
                elif isinstance(value, list):
                    for item in value:
                        collect(item)

            for item in kwargs["input"]:
                if item.get("type") == "function_call_output":
                    collect(json.loads(item["output"]))
            markers = {}
            for value in DISPLAY_VALUES:
                matching = [
                    cell
                    for cell in cells
                    if cell["value_marker"] == value_anchor(cell["ref"], value)
                ]
                assert matching, f"Tool projection did not expose {value}"
                markers[value] = matching[0]["value_marker"]
            # One replacement pass: 0.00 HKD is also a suffix of 20,000.00 HKD.
            draft = re.sub(
                "|".join(
                    re.escape(value) for value in sorted(markers, key=len, reverse=True)
                ),
                lambda match: markers[match.group()],
                FINAL_TEXT,
            )
            events = [*assistant_message_events(draft), events[-1]]

        async def _stream() -> AsyncGenerator[Any, None]:
            for event in events:
                yield event

        return _stream()

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


class _StaticProviderRegistry:
    def __init__(self, client: _ScriptedResponsesClient) -> None:
        self._client = client

    def resolve(
        self,
        *,
        provider: ProviderName | str | None,
        provider_model: str | None,
    ) -> ResolvedProvider:
        assert provider in {ProviderName.GLM, "glm"}
        return ResolvedProvider(
            name=ProviderName.GLM,
            model=provider_model or "glm-test",
            client=self._client,
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )

    async def close(self) -> None:
        return None


class _SnapshotMemorySpy:
    def __init__(self) -> None:
        self.snapshots: list[ToolResultSnapshot] = []

    async def latest_chat_artifact(self, **_kwargs):
        return None

    async def fetch_user_instructions(self, *, user_id: str) -> list[Any]:
        assert user_id == USER_ID
        return []

    async def save_tool_result_snapshot(
        self,
        snapshot: ToolResultSnapshot,
    ) -> ToolResultSnapshot:
        self.snapshots.append(snapshot)
        return snapshot


class _GatedSnapshotMemorySpy(_SnapshotMemorySpy):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.completed = asyncio.Event()

    async def save_tool_result_snapshot(
        self,
        snapshot: ToolResultSnapshot,
    ) -> ToolResultSnapshot:
        self.started.set()
        await self.release.wait()
        saved = await super().save_tool_result_snapshot(snapshot)
        self.completed.set()
        return saved


class _FailingSnapshotMemorySpy(_GatedSnapshotMemorySpy):
    def __init__(self, error_type=RuntimeError) -> None:
        super().__init__()
        self.attempts = 0
        self.error_type = error_type

    async def save_tool_result_snapshot(
        self,
        _snapshot: ToolResultSnapshot,
    ) -> ToolResultSnapshot:
        self.started.set()
        await self.release.wait()
        self.attempts += 1
        raise self.error_type("proof store unavailable")


async def _reporting_context(
    _ledger_id: str | None,
    _owner_user_id: str | None,
) -> LedgerReportingContext:
    return LedgerReportingContext(
        ledger_id=LEDGER_ID,
        reporting_currency="HKD",
    )


def _build_loop(
    *,
    repository: _BalanceRepository,
    client: _ScriptedResponsesClient,
    memory_service: Any,
    provider_registry=None,
    provider="glm",
    provider_model="glm-test",
) -> VestryLoop:
    async def read_balance(arguments):
        balance = await repository.get_net_worth(
            as_of=date.fromisoformat(arguments.get("as_of", FIXTURE_AS_OF))
        )
        return {
            "tool_name": "fixture_balance",
            "availability": "available",
            "summary_text": "Synthetic dated balance for runtime publication tests.",
            "claim_constraints": [
                "Report only this ledger's balance on the stated date."
            ],
            "query_scope": {
                "ledger_id": LEDGER_ID,
                "entity_scope": f"ledger:{LEDGER_ID}",
                "as_of": arguments.get("as_of", FIXTURE_AS_OF),
                "timezone": "Asia/Hong_Kong",
            },
            "balance": {
                "net_worth": balance["net_worth"],
                "total_assets": balance["total_assets"],
                "total_liabilities": balance["total_liabilities"],
                "reporting_currency": balance["reporting_currency"],
                "financial_structure": {
                    key: balance["financial_structure"][key]
                    for key in ("liquid_assets", "mortgage_debt")
                },
            },
        }

    tool_registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="fixture_balance",
                    input_schema={
                        "type": "object",
                        "properties": {
                            "as_of": {"type": "string", "format": "date"},
                            "include_breakdown": {"type": "boolean"},
                        },
                        "required": [],
                        "additionalProperties": False,
                    },
                    handler=read_balance,
                    display=ToolDisplaySpec(capability_kind="read"),
                    results=ToolResultSpec(model_view="evidence_only"),
                    evidence=ToolEvidenceSpec(extractors=(extract_balance_evidence,)),
                ),
            )
        ),
        ToolPoolRequest(
            provider=provider,
            model=provider_model,
            route="agentic",
            mode="chat",
            enabled_tool_names=frozenset({"fixture_balance"}),
        ),
    )
    return VestryLoop(
        services=build_loop_services(
            tool_registry=tool_registry,
            system_prompt_builder=build_unified_system_prompt,
            memory_service=memory_service,
            chat_turn_control=InMemoryChatTurnControl(
                intent_store=NullDurableIntentCheckpointStore(),
                event_store=SimpleNamespace(),  # type: ignore[arg-type]
            ),
            guardian_agent=GuardianAgent(),
            reporting_currency_provider=_reporting_context,
        ),
        provider_registry=provider_registry or _StaticProviderRegistry(client),  # type: ignore[arg-type]
    )


def _turn_request() -> TurnRequest:
    return TurnRequest(
        run_id=RUN_ID,
        query=QUERY,
        provider=ProviderName.GLM,
        provider_model="glm-test",
        session_id=SESSION_ID,
        assistant_id="stage5-evidence-assistant",
        metadata={
            "actor": USER_ID,
            "user_id": USER_ID,
            "current_route": "/chat",
            "active_ledger_id": LEDGER_ID,
            "business_date": FIXTURE_AS_OF,
            "timezone": "Asia/Hong_Kong",
            "surface": "test.evidence_pipeline",
        },
    )


def _assert_pipeline_outcome(
    *,
    outcome: Any,
    repository: _BalanceRepository,
    client: _ScriptedResponsesClient,
    expected_proof_status: str = "available",
) -> None:
    assert outcome.status is TurnStatus.COMPLETED
    assert repository.balance_reads == 1
    assert len(client.create_calls) == 2
    system_messages = [
        item for item in client.create_calls[0]["input"] if item.get("role") == "system"
    ]
    assert len(system_messages) == 1
    assert get_date_header(FIXTURE_AS_OF) in str(system_messages[0].get("content"))
    assert outcome.output is not None
    assert outcome.output.document.plain_text == FINAL_TEXT
    assert "…" not in outcome.output.document.plain_text
    assert "..." not in outcome.output.document.plain_text

    tool_result = next(
        event for event in outcome.events if isinstance(event, ToolResultEvent)
    )
    frontiers = [
        event
        for event in outcome.events
        if isinstance(event, EvidenceFrontierUpdatedEvent)
    ]
    assert frontiers
    assert sum(len(event.added) for event in frontiers) == 5
    assert frontiers[-1].proof_status == expected_proof_status
    assert all(event.frontier_version == event.sequence for event in frontiers)
    assert all(event.frontier_size == 5 for event in frontiers)
    event_output = thaw_json_value(tool_result.output)
    assert isinstance(event_output, dict)
    assert "availability" in event_output, event_output
    assert event_output["availability"] == "available"
    assert event_output["query_scope"]["as_of"] == FIXTURE_AS_OF
    assert "evidence" not in event_output
    assert {
        entry.handle.display_value for frontier in frontiers for entry in frontier.added
    } == DISPLAY_VALUES

    continuation = client.create_calls[1]["input"]
    function_output = next(
        item for item in continuation if item.get("type") == "function_call_output"
    )
    model_output = json.loads(function_output["output"])
    assert set(model_output) == {
        "availability",
        "claim_constraints",
        "evidence",
        "query_scope",
        "summary_text",
        "tool_name",
    }
    assert model_output["query_scope"] == event_output["query_scope"]
    assert model_output["claim_constraints"]
    assert len(model_output["evidence"]) == len(DISPLAY_VALUES)
    assert all(
        any(
            entry["value_marker"] == value_anchor(entry["ref"], value)
            for entry in model_output["evidence"]
        )
        for value in DISPLAY_VALUES
    )

    verification = next(
        event for event in outcome.events if isinstance(event, VerificationEvent)
    )
    answer = next(
        event for event in outcome.events if isinstance(event, AnswerDocumentEvent)
    )
    terminal = next(
        event for event in outcome.events if isinstance(event, RunCompletedEvent)
    )
    assert verification.status == "passed", [
        [issue.model_dump(mode="json") for issue in verification.issues],
        [
            (item.label, item.quantity.model_dump(mode="json"))
            for item in outcome.events[-1].attribution_frontier.evidence
        ],
    ]
    assert verification.checked_claim_count == 4
    assert verification.checked_mention_count == 4
    assert verification.issues == ()
    assert len(answer.attribution.evidence) == 4
    assert len(answer.attribution.answer_spans) == 4
    assert len(answer.attribution.edges) == 4
    assert answer.attribution.graph_hash == verification.graph_hash
    assert terminal.output.document == answer.document
    assert terminal.output.attribution == answer.attribution
    assert terminal.attribution_frontier is not None
    assert len(terminal.attribution_frontier.evidence) == 5
    assert [event.sequence for event in outcome.events] == list(
        range(len(outcome.events))
    )
    indices = {type(event): index for index, event in enumerate(outcome.events)}
    assert (
        indices[ToolResultEvent]
        < indices[EvidenceFrontierUpdatedEvent]
        < indices[VerificationEvent]
        < indices[AnswerDocumentEvent]
        < indices[RunCompletedEvent]
    )


@pytest.mark.asyncio
async def test_registered_tool_reaches_canonical_visible_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _freeze_fixture_business_date(monkeypatch)
    repository = _BalanceRepository()
    client = _ScriptedResponsesClient()
    memory = _GatedSnapshotMemorySpy()
    loop = _build_loop(
        repository=repository,
        client=client,
        memory_service=memory,
    )

    run = loop.start(_turn_request())
    async for event in run.events():
        if isinstance(event, ToolResultEvent):
            await asyncio.wait_for(memory.started.wait(), timeout=0.2)
            assert not memory.completed.is_set()
            memory.release.set()
    outcome = await run.result()

    _assert_pipeline_outcome(
        outcome=outcome,
        repository=repository,
        client=client,
    )
    assert len(memory.snapshots) == 1
    assert memory.completed.is_set()
    proof_states = [
        event.proof_status
        for event in outcome.events
        if isinstance(event, EvidenceFrontierUpdatedEvent)
    ]
    assert proof_states == ["pending", "available"]
    snapshot = memory.snapshots[0]
    assert snapshot.run_id == RUN_ID
    assert snapshot.call_id == CALL_ID
    assert snapshot.tool_name == "fixture_balance"
    assert snapshot.ledger_id == LEDGER_ID
    assert snapshot.canonical_arguments == {
        "as_of": FIXTURE_AS_OF,
        "include_breakdown": False,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type,attempts", [(RuntimeError, 1), (TimeoutError, 3)])
async def test_proof_failure_terminalizes_pending_frontier_before_verification(
    monkeypatch: pytest.MonkeyPatch,
    error_type,
    attempts,
) -> None:
    _freeze_fixture_business_date(monkeypatch)
    repository = _BalanceRepository()
    client = _ScriptedResponsesClient()
    memory = _FailingSnapshotMemorySpy(error_type)
    loop = _build_loop(
        repository=repository,
        client=client,
        memory_service=memory,
    )

    run = loop.start(_turn_request())
    streamed = []
    async for event in run.events():
        streamed.append(event)
        if (
            isinstance(event, EvidenceFrontierUpdatedEvent)
            and event.proof_status == "pending"
        ):
            memory.release.set()
    outcome = await run.result()

    _assert_pipeline_outcome(
        outcome=outcome,
        repository=repository,
        client=client,
        expected_proof_status="missing",
    )
    assert streamed == list(outcome.events)
    assert memory.attempts == attempts
    frontiers = [
        event
        for event in outcome.events
        if isinstance(event, EvidenceFrontierUpdatedEvent)
    ]
    assert [event.proof_status for event in frontiers] == ["pending", "missing"]
    assert frontiers[-1].proof_attempts == attempts
    assert frontiers[-1].proof_error_type == error_type.__name__
    verification_index = next(
        index
        for index, event in enumerate(outcome.events)
        if isinstance(event, VerificationEvent)
    )
    assert outcome.events.index(frontiers[-1]) < verification_index


def _database_dsn(dsn: str, database: str) -> str:
    parsed = urlsplit(dsn)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, f"/{database}", parsed.query, parsed.fragment)
    )


class _LoopCoordinator:
    def __init__(self, *, loop: VestryLoop, memory: RuntimeStore) -> None:
        self._loop = loop
        self._memory = memory
        self.outcome: Any = None

    async def stream(self, **kwargs: Any) -> AsyncGenerator[Any, None]:
        metadata = dict(kwargs.get("_runtime_metadata") or {})
        metadata.update(
            {
                "actor": kwargs.get("actor"),
                "user_id": kwargs.get("user_id"),
                "current_route": kwargs.get("current_route"),
                "active_ledger_id": kwargs.get("active_ledger_id"),
                "surface": kwargs.get("_surface"),
            }
        )
        request = TurnRequest(
            run_id=str(kwargs["_run_id"]),
            query=str(kwargs["query"]),
            provider=str(kwargs["provider"]),
            provider_model=kwargs.get("provider_model"),
            session_id=str(kwargs["session_id"]),
            assistant_id="stage5-evidence-assistant",
            metadata=metadata,
        )
        run = self._loop.start(
            request,
            start_sequence=int(kwargs["_sequence_start"]),
        )
        async for event in run.events():
            yield event
        self.outcome = await run.result()
        assert self.outcome.output is not None
        await self._memory._store_to_conversations(
            Interaction(
                interaction_id=request.run_id,
                session_id=request.session_id or SESSION_ID,
                query=request.query,
                response_summary=self.outcome.output.document.plain_text,
                tools_used=["fixture_balance"],
                document=self.outcome.output.document,
                attribution=self.outcome.output.attribution,
                interaction_metadata={"user_id": USER_ID},
            ),
            user_id=USER_ID,
        )

    async def ensure_completed_interaction_persisted(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str,
    ) -> bool:
        interaction = await self._memory.get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id,
        )
        return interaction.interaction_id == interaction_id


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_persists_canonical_events_frontier_and_tool_proof(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _freeze_fixture_business_date(monkeypatch)
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for evidence integration")

    database = f"vestry_evidence_pipeline_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    memory: RuntimeStore | None = None
    actor: SessionActor | None = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        memory = RuntimeStore(
            dsn=_database_dsn(admin_dsn, database),
        )
        await memory.initialize()
        async with memory._pool.acquire() as conn:  # type: ignore[union-attr]
            await memory._create_table_if_needed(conn)
        memory._table_ensured = True
        await memory.register_session(SESSION_ID, user_id=USER_ID)

        repository = _BalanceRepository()
        client = _ScriptedResponsesClient()
        loop = _build_loop(
            repository=repository,
            client=client,
            memory_service=memory,
        )
        coordinator = _LoopCoordinator(loop=loop, memory=memory)
        store = ChatRunEventStore(memory=memory)
        actor = SessionActor(
            SESSION_ID,
            owner_user_id=USER_ID,
            coordinator=coordinator,  # type: ignore[arg-type]
            event_store=store,
        )
        subscriber = actor.attach(actor=USER_ID)
        monkeypatch.setattr(
            "vestry.application.services.profiles.ProfileService.get_timezone",
            AsyncMock(return_value="UTC"),
        )

        await actor._start_turn(
            TurnStartOp(
                kind="turn/start",
                query=QUERY,
                actor=USER_ID,
                user_id=USER_ID,
                provider="glm",
                provider_model="glm-test",
                current_route="/chat",
                active_ledger_id=LEDGER_ID,
                run_id=RUN_ID,
                surface="test.evidence_pipeline.postgres",
                runtime_metadata={},
            )
        )
        task = actor._active_turn
        assert task is not None
        await task

        assert coordinator.outcome is not None
        _assert_pipeline_outcome(
            outcome=coordinator.outcome,
            repository=repository,
            client=client,
        )

        emitted = await store.list_events(
            run_id=RUN_ID,
            user_id=USER_ID,
        )
        names = [record.event.get("event") for record in emitted]
        assert names.count("run_completed") == 1
        assert names.index("tool_result") < names.index("verification")
        assert names.index("verification") < names.index("answer_document")
        assert names.index("answer_document") < names.index("run_completed")

        live_answer = next(
            event
            for event in coordinator.outcome.events
            if isinstance(event, AnswerDocumentEvent)
        )
        canonical_answer = live_answer.model_dump(mode="json", exclude_none=True)
        persisted_answer = next(
            record.event
            for record in emitted
            if record.event.get("event") == "answer_document"
        )
        persisted_terminal = next(
            record.event
            for record in emitted
            if record.event.get("event") == "run_completed"
        )
        delivered_messages: list[dict[str, Any]] = []
        while not subscriber.queue.empty():
            delivered_messages.append(subscriber.queue.get_nowait())
        delivered_answer = next(
            message["data"]["params"]
            for message in delivered_messages
            if message.get("type") == "protocol_record"
            and message.get("data", {}).get("method") == "vestry/answer/document"
        )
        replayed_answer = next(
            notification["params"]
            for record in await actor.fetch_replay(
                after_seq=0,
                user_id=USER_ID,
            )
            if (notification := protocol_record_notification(record)) is not None
            and notification.get("method") == "vestry/answer/document"
        )
        assert persisted_answer == canonical_answer
        canonical_params = {
            key: value for key, value in canonical_answer.items() if key != "event"
        }
        assert delivered_answer == canonical_params
        assert replayed_answer == canonical_params
        assert persisted_answer["document"]["plain_text"] == FINAL_TEXT
        assert (
            persisted_answer["attribution"]["graph_hash"]
            == live_answer.attribution.graph_hash
        )
        assert (
            persisted_terminal["output"]["attribution"]["graph_hash"]
            == live_answer.attribution.graph_hash
        )
        assert (
            persisted_terminal["output"]["document"]["document_id"]
            == live_answer.document.document_id
        )

        rollout = await store.list_events(
            run_id=RUN_ID,
            user_id=USER_ID,
            item_kind=None,
        )
        assert (
            sum(
                record.item_kind == ITEM_KIND_ATTRIBUTION_FRONTIER for record in rollout
            )
            == 1
        )
        response_items = [
            record.event
            for record in rollout
            if record.item_kind == ITEM_KIND_RESPONSE_ITEM
        ]
        assert [item["type"] for item in response_items] == [
            "message",
            "function_call",
            "function_call_output",
            "message",
        ]
        assert sum(
            record.item_kind == ITEM_KIND_EMITTED_EVENT for record in rollout
        ) == len(emitted)

        interaction = await memory.get_interaction(
            session_id=SESSION_ID,
            interaction_id=RUN_ID,
            user_id=USER_ID,
        )
        assert interaction.document is not None
        assert interaction.attribution is not None
        assert interaction.document.plain_text == FINAL_TEXT
        assert interaction.attribution.graph_hash == live_answer.attribution.graph_hash
        assert (
            interaction.document.model_dump(
                mode="json",
                exclude_none=True,
            )
            == canonical_answer["document"]
        )
        assert (
            interaction.attribution.model_dump(
                mode="json",
                exclude_none=True,
            )
            == canonical_answer["attribution"]
        )

        async with memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT payload
                FROM rag_tool_result_snapshots
                WHERE user_id = $1 AND run_id = $2 AND call_id = $3
                """,
                USER_ID,
                RUN_ID,
                CALL_ID,
            )
        assert row is not None
        snapshot = RuntimeStore._tool_result_snapshot_from_row(row)
        proofs = await memory.get_tool_result_snapshots_for_proofs(
            session_id=SESSION_ID,
            proof_refs=(ToolResultProofRef.from_snapshot(snapshot),),
            user_id=USER_ID,
        )
        assert len(proofs) == 1
        assert proofs[0].payload_hash == snapshot.payload_hash
        assert proofs[0].ledger_id == LEDGER_ID
    finally:
        if actor is not None:
            await actor.close()
        if memory is not None:
            await memory.close()
        await admin.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = $1 AND pid <> pg_backend_pid()
            """,
            database,
        )
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        await admin.close()


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_LIVE_DEEPSEEK"), reason="Opt-in real provider calls"
)
@pytest.mark.parametrize("effort", ["none", "high"])
async def test_live_deepseek_publishes_verified_evidence(monkeypatch, effort):
    from dataclasses import replace

    from vestry.config import settings
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.ledger.db import close_ledger_engine
    from vestry.runtime.providers import ProviderRegistry

    _freeze_fixture_business_date(monkeypatch)
    client = DeepSeekResponsesClient(api_key=settings.deepseek_api_key, timeout=90)
    providers = ProviderRegistry(deepseek_factory=lambda: client)
    memory = _SnapshotMemorySpy()
    repository = _BalanceRepository()
    loop = _build_loop(
        repository=repository,
        client=client,
        memory_service=memory,
        provider_registry=providers,
        provider="deepseek",
        provider_model=settings.deepseek_model,
    )
    request = _turn_request()
    request = replace(
        request,
        provider=ProviderName.DEEPSEEK,
        provider_model=settings.deepseek_model,
        query=(
            "Read fixture_balance as of 2026-07-28. Return exactly four lines: "
            "Net Worth, Total Assets, Total Liabilities, Liquid Assets. Use the tool's "
            "published value markers for each amount, with the ledger and date scope. "
            "No calculations, charts or other metrics are needed."
        ),
        metadata={
            **request.metadata,
            "provider_options": {
                "thinking": effort != "none",
                "reasoning_effort": effort,
            },
        },
    )
    try:
        run = loop.start(request)
        events = [event async for event in run.events()]
        outcome = await run.result()
        assert outcome.status is TurnStatus.COMPLETED, outcome.error
        assert repository.balance_reads == 1
        assert memory.snapshots
        assert (
            len([event for event in events if isinstance(event, AnswerDocumentEvent)])
            == 1
        )
        assert (
            len([event for event in events if isinstance(event, VerificationEvent)])
            == 1
        )
        text = outcome.output.document.plain_text
        for amount in ("12,345.67", "20,000.00", "7,654.33", "5,000.00"):
            assert text.count(amount) == 1, text
        assert "[value:" not in text
        assert "{{value:" not in text
    finally:
        await providers.close()
        await close_ledger_engine()
