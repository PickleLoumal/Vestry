from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.backfill_session_titles import backfill_session_titles
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.session_history import MemorySessionHistoryBackend
from vestry.application.services.session_read_state import SessionReadState
from vestry.application.services.session_titles import (
    SessionTitleResult,
    SessionTitleService,
)
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.infrastructure.rag.memory import MemoryService
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
    get_session_read_state_service,
)
from vestry.presentation.routers import agents
from vestry.presentation.schemas.agents import (
    SessionSummary,
    SessionTitleLookupResponse,
)
from vestry.runtime import RunCompletedEvent, RunOutput
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate


@pytest.fixture(autouse=True)
def _isolate_runtime_identity_lookups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.chat_service.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )


class _Generator:
    def __init__(self, title: str) -> None:
        self.title = title
        self.calls: list[dict[str, str]] = []

    async def generate_session_title(
        self,
        *,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> str:
        self.calls.append(
            {
                "first_user_query": first_user_query,
                "assistant_response_excerpt": assistant_response_excerpt,
            }
        )
        return self.title


class _FailingGenerator:
    async def generate_session_title(
        self,
        *,
        first_user_query: str,  # noqa: ARG002
        assistant_response_excerpt: str,  # noqa: ARG002
    ) -> str:
        raise RuntimeError("title model unavailable")


@pytest.mark.asyncio
async def test_session_title_service_uses_generator_and_normalizes_title() -> None:
    first_query = "What should I do about my RSU vesting taxes this year?"
    generator = _Generator('### "RSU vesting tax strategy!!!"')
    service = SessionTitleService(generator=generator)

    result = await service.generate_title(
        first_user_query=first_query,
        assistant_response_excerpt=(
            "You should model the vesting schedule and tax withholding first."
        ),
    )

    assert result.title == "RSU vesting tax strategy"
    assert result.status == "ready"
    assert result.source == "auto"
    assert result.error is None
    assert generator.calls == [
        {
            "first_user_query": first_query,
            "assistant_response_excerpt": (
                "You should model the vesting schedule and tax withholding first."
            ),
        }
    ]


@pytest.mark.asyncio
async def test_title_service_falls_back_to_rule_title_when_generator_fails() -> None:
    service = SessionTitleService(generator=_FailingGenerator())

    result = await service.generate_title(
        first_user_query="我應該如何處理 RSU 歸屬和香港稅務?",
        assistant_response_excerpt="先估算歸屬月份、預扣稅和現金流壓力.",
    )

    assert result.status == "ready"
    assert result.source == "fallback"
    assert result.error == "title model unavailable"
    assert result.title
    assert len(result.title) <= 12
    assert not result.title.startswith(('"', "'", "#", "*", "「", "“"))
    assert result.title[-1] not in "?!.,;:"


@pytest.mark.asyncio
async def test_title_service_rejects_too_short_chinese_generator_title() -> None:
    service = SessionTitleService(generator=_Generator("稅."))

    result = await service.generate_title(
        first_user_query="退休稅務規劃怎麼做",
        assistant_response_excerpt="可以先估算退休收入和稅務居民身份.",
    )

    assert result.status == "ready"
    assert result.source == "fallback"
    assert 3 <= len(result.title) <= 12


def test_session_title_lookup_response_preserves_titles_and_adds_statuses() -> None:
    response = SessionTitleLookupResponse(
        titles={"session-1": "RSU plan"},
        statuses={
            "session-1": {
                "title_status": "ready",
                "title_source": "manual",
                "title_error": None,
                "title_updated_at": "2026-05-26T10:00:00Z",
            }
        },
    )

    assert response.model_dump() == {
        "titles": {"session-1": "RSU plan"},
        "statuses": {
            "session-1": {
                "title_status": "ready",
                "title_source": "manual",
                "title_error": None,
                "title_updated_at": "2026-05-26T10:00:00Z",
            }
        },
    }
    assert SessionTitleLookupResponse(titles={"old-session": "Legacy"}).statuses == {}


@pytest.mark.asyncio
async def test_memory_session_history_backend_marks_manual_patch_titles_ready() -> None:
    class Memory:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def upsert_session_title(
            self,
            session_id: str,
            title: str,
            *,
            user_id: str | None = None,
            title_status: str | None = None,
            title_source: str | None = None,
            title_error: str | None = None,
        ) -> None:
            self.calls.append(
                {
                    "session_id": session_id,
                    "title": title,
                    "user_id": user_id,
                    "title_status": title_status,
                    "title_source": title_source,
                    "title_error": title_error,
                }
            )

    memory = Memory()
    backend = MemorySessionHistoryBackend(memory)  # type: ignore[arg-type]

    await backend.set_session_title("session-1", "Manual title", user_id="user-1")

    assert memory.calls == [
        {
            "session_id": "session-1",
            "title": "Manual title",
            "user_id": "user-1",
            "title_status": "ready",
            "title_source": "manual",
            "title_error": None,
        }
    ]


def test_session_titles_route_returns_title_statuses_from_service() -> None:
    class Service:
        async def get_session_title_lookup(
            self,
            session_ids: list[str],
            *,
            user_id: str | None = None,
        ) -> tuple[dict[str, str], dict[str, dict[str, str | None]]]:
            assert session_ids == ["session-1", "session-2"]
            assert user_id == "dev-token"
            return (
                {"session-1": "Manual title"},
                {
                    "session-1": {
                        "title_status": "ready",
                        "title_source": "manual",
                        "title_error": None,
                        "title_updated_at": "2026-05-26T10:00:00Z",
                    },
                    "session-2": {
                        "title_status": "pending",
                        "title_source": "auto",
                        "title_error": None,
                        "title_updated_at": None,
                    },
                },
            )

    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    app.dependency_overrides[get_analysis_service] = lambda: Service()
    app.include_router(agents.router, prefix="/agents")

    response = TestClient(app).post(
        "/agents/session-titles",
        json={"session_ids": ["session-1", "session-2"]},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "titles": {"session-1": "Manual title"},
        "statuses": {
            "session-1": {
                "title_status": "ready",
                "title_source": "manual",
                "title_error": None,
                "title_updated_at": "2026-05-26T10:00:00Z",
            },
            "session-2": {
                "title_status": "pending",
                "title_source": "auto",
                "title_error": None,
                "title_updated_at": None,
            },
        },
    }


def test_sessions_route_serializes_session_summaries() -> None:
    class Service:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
        ) -> list[dict[str, Any]]:
            assert limit == 25
            assert user_id == "dev-token"
            return [
                {
                    "session_id": "session-1",
                    "title": "Manual title",
                    "title_status": "ready",
                    "title_source": "manual",
                    "title_error": None,
                    "title_updated_at": "2026-05-26T10:00:00Z",
                    "last_activity_at": "2026-06-06T13:19:56.268272+00:00",
                    "proposal_kinds": ["budget_plan"],
                    "needs_input": True,
                    "is_unread": True,
                }
            ]

    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    app.dependency_overrides[get_analysis_service] = lambda: Service()
    app.include_router(agents.router, prefix="/agents")

    response = TestClient(app).get(
        "/agents/sessions?limit=25",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert response.json() == [
        {
            "session_id": "session-1",
            "title": "Manual title",
            "title_status": "ready",
            "title_source": "manual",
            "title_error": None,
            "title_updated_at": "2026-05-26T10:00:00Z",
            "last_activity_at": "2026-06-06T13:19:56.268272+00:00",
            "proposal_kinds": ["budget_plan"],
            "needs_input": True,
            "source_kind": None,
            "automation_id": None,
            "automation_name": None,
            "automation_run_id": None,
            "automation_attempt_id": None,
            "is_processing": False,
            "automation_deleted": False,
            "is_unread": True,
            "is_pinned": False,
            "archived_at": None,
        }
    ]
    assert SessionSummary.model_validate(response.json()[0]).session_id == "session-1"


def test_session_read_state_route_advances_only_the_authenticated_owner() -> None:
    class ReadStates:
        async def mark_read(
            self,
            *,
            session_id: str,
            user_id: str,
            through_global_seq: int | None = None,
        ) -> SessionReadState:
            assert session_id == "session-1"
            assert user_id == "dev-token"
            assert through_global_seq == 12
            return SessionReadState(
                session_id=session_id,
                last_read_global_seq=12,
                latest_attention_global_seq=14,
            )

    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    app.dependency_overrides[get_session_read_state_service] = lambda: ReadStates()
    app.include_router(agents.router, prefix="/agents")

    response = TestClient(app).put(
        "/agents/sessions/session-1/read-state",
        headers={"Authorization": "Bearer dev-token"},
        json={"through_global_seq": 12},
    )

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "session-1",
        "last_read_global_seq": 12,
        "latest_attention_global_seq": 14,
        "is_unread": True,
    }


@pytest.mark.asyncio
async def test_analysis_session_summaries_merge_live_pending_proposals() -> None:
    class History:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
        ) -> list[dict[str, Any]]:
            assert limit == 25
            assert user_id == "user-1"
            return [
                {"session_id": "pending-session", "needs_input": False},
                {"session_id": "settled-session", "needs_input": False},
            ]

    class Proposals:
        async def get_pending_session_ids(
            self,
            session_ids: list[str],
            *,
            actor: str,
        ) -> set[str]:
            assert session_ids == ["pending-session", "settled-session"]
            assert actor == "user-1"
            return {"pending-session"}

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        proposal_service=Proposals(),
    )

    summaries = await service.get_session_summaries(limit=25, user_id="user-1")

    assert summaries[0]["needs_input"] is True
    assert summaries[1]["needs_input"] is False


@pytest.mark.asyncio
async def test_analysis_session_summaries_merge_durable_read_state() -> None:
    class History:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
        ) -> list[dict[str, Any]]:
            assert limit == 25
            assert user_id == "user-1"
            return [
                {"session_id": "unread-session"},
                {"session_id": "read-session"},
            ]

    class ReadStates:
        async def get_states(
            self,
            session_ids: list[str],
            *,
            user_id: str,
        ) -> dict[str, SessionReadState]:
            assert session_ids == ["unread-session", "read-session"]
            assert user_id == "user-1"
            return {
                "unread-session": SessionReadState(
                    session_id="unread-session",
                    last_read_global_seq=10,
                    latest_attention_global_seq=12,
                ),
                "read-session": SessionReadState(
                    session_id="read-session",
                    last_read_global_seq=20,
                    latest_attention_global_seq=20,
                ),
            }

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        session_read_service=ReadStates(),  # type: ignore[arg-type]
    )

    summaries = await service.get_session_summaries(limit=25, user_id="user-1")

    assert summaries[0]["is_unread"] is True
    assert summaries[1]["is_unread"] is False


@pytest.mark.asyncio
async def test_memory_service_creates_and_reads_title_metadata_columns() -> None:
    executed: list[str] = []
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetchval(self, _query: str, *_args: Any) -> bool:
            return False

        async def execute(self, query: str, *_args: Any) -> str:
            executed.append(query)
            return "OK"

        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return [
                {
                    "session_id": "session-1",
                    "title_status": "ready",
                    "title_source": "manual",
                    "title_error": None,
                    "title_updated_at": None,
                }
            ]

    memory = MemoryService(use_voyage_embeddings=False)

    await memory._create_table_if_needed(Connection())  # type: ignore[arg-type]
    schema_sql = "\n".join(executed)
    assert "ADD COLUMN IF NOT EXISTS title_status TEXT" in schema_sql
    assert "ADD COLUMN IF NOT EXISTS title_source TEXT" in schema_sql
    assert "ADD COLUMN IF NOT EXISTS title_error TEXT" in schema_sql
    assert "ADD COLUMN IF NOT EXISTS title_updated_at TIMESTAMPTZ" in schema_sql

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    statuses = await memory.get_session_title_statuses_for_ids(
        ["session-1"],
        user_id="user-1",
    )

    assert statuses == {
        "session-1": {
            "title_status": "ready",
            "title_source": "manual",
            "title_error": None,
            "title_updated_at": None,
        }
    }
    assert "COALESCE(title_status, 'ready')" in fetch_calls[0][0]
    assert "COALESCE(title_source, 'manual')" in fetch_calls[0][0]


@pytest.mark.asyncio
async def test_memory_service_title_writes_are_owner_guarded_and_can_insert() -> None:
    execute_calls: list[tuple[str, tuple[Any, ...]]] = []
    fetchrow_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def execute(self, query: str, *args: Any) -> str:
            execute_calls.append((query, args))
            return "INSERT 0 1"

        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            fetchrow_calls.append((query, args))
            return {"did_write": True}

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    await memory.upsert_session_title("session-1", "Manual", user_id="user-1")
    did_write = await memory.complete_session_title_generation(
        "legacy-session",
        title="Auto title",
        title_status="ready",
        title_source="auto",
        title_error=None,
        user_id="user-1",
    )

    assert did_write is True
    assert "user_id = EXCLUDED.user_id" in execute_calls[0][0]
    assert "WHERE rag_session_meta.user_id = EXCLUDED.user_id" in execute_calls[0][0]
    assert "INSERT INTO rag_session_meta" in fetchrow_calls[0][0]
    assert "ON CONFLICT (session_id) DO UPDATE SET" in fetchrow_calls[0][0]
    assert "user_id = EXCLUDED.user_id" in fetchrow_calls[0][0]
    assert "WHERE rag_session_meta.user_id = EXCLUDED.user_id" in (fetchrow_calls[0][0])
    assert (
        "COALESCE(rag_session_meta.title_source, '') <> 'manual'"
        in (fetchrow_calls[0][0])
    )


@pytest.mark.asyncio
async def test_memory_session_access_predicates_require_exact_owner() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return []

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    await memory.retrieve_session_history("legacy-session", user_id="user-1")
    await memory.get_session_summaries(user_id="user-1")

    sql = "\n".join(call[0] for call in fetch_calls)
    assert "COALESCE(c.user_id" not in sql
    assert "COALESCE(m.user_id" not in sql
    assert "COALESCE(user_id, $2) = $2" not in sql
    assert "c.user_id = $3" in sql
    assert "WHERE user_id = $2" in sql
    assert "m.user_id = $2" in sql


@pytest.mark.asyncio
async def test_session_summary_proposal_kinds_use_persistent_history() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return [
                {
                    "session_id": "old-proposal-session",
                    "last_activity_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                    "title": "Old proposal",
                    "title_status": "ready",
                    "title_source": "auto",
                    "title_error": None,
                    "title_updated_at": None,
                    "proposal_kinds": ["transaction_batch", "goal"],
                }
            ]

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    summaries = await memory.get_session_summaries(user_id="user-1")

    assert summaries[0]["proposal_kinds"] == ["goal", "transaction_batch"]
    sql = fetch_calls[0][0]
    proposal_sql = sql.split("proposal_kinds AS (", 1)[1].split(
        ")\n                SELECT",
        1,
    )[0]
    assert "FROM rag_conversations c" in proposal_sql
    assert "expires_at" not in proposal_sql
    assert "COALESCE(c.interaction_metadata->'proposal_groups'" in proposal_sql


@pytest.mark.asyncio
async def test_memory_service_lists_backfill_candidates_for_missing_titles() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return [
                {
                    "session_id": "session-1",
                    "first_user_query": "How should I plan RSU taxes?",
                    "assistant_response_excerpt": "Start with vesting and withholding.",
                }
            ]

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    candidates = await memory.list_session_title_backfill_candidates(
        limit=25,
        user_id="user-1",
    )

    assert candidates == [
        {
            "session_id": "session-1",
            "first_user_query": "How should I plan RSU taxes?",
            "assistant_response_excerpt": "Start with vesting and withholding.",
        }
    ]
    assert fetch_calls[0][1] == (25, "user-1")
    assert "COALESCE(m.title_source, '') <> 'manual'" in fetch_calls[0][0]
    assert "COALESCE(m.title, '') = ''" in fetch_calls[0][0]


@pytest.mark.asyncio
async def test_memory_prepares_title_before_first_turn_completes() -> None:
    fetchrow_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetchrow(self, query: str, *args: Any) -> dict[str, bool]:
            fetchrow_calls.append((query, args))
            return {"did_update": True}

    memory = MemoryService(use_voyage_embeddings=False)

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    prepared = await memory.prepare_session_title_generation(
        "session-1",
        user_id="user-1",
    )

    assert prepared is True
    assert fetchrow_calls[0][1] == ("session-1", "user-1")
    assert "(SELECT cnt FROM completed_turns) = 0" in fetchrow_calls[0][0]


def _completed_graph_result(
    request: GraphRunRequest,
    *,
    answer: str = "Model a monthly cash-flow buffer before paying the card.",
) -> GraphRunResult:
    document = AnswerDocument.create(
        document_id=f"doc-{request.run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=answer,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{request.run_id}",
        run_id=request.run_id,
        session_id=request.thread_id or request.run_id,
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    completed = RunCompletedEvent(
        run_id=request.run_id,
        sequence=0,
        output=RunOutput(
            document=document,
            attribution=attribution,
        ),
    )
    return GraphRunResult(
        request=request,
        provider=None,
        status=GraphRunStatus.COMPLETED,
        phase_history=(),
        events=(completed,),
        context={},
        output=completed.output,
        error=None,
    )


class _TitleService:
    def __init__(self, result: SessionTitleResult) -> None:
        self.result = result
        self.calls: list[dict[str, str]] = []

    async def generate_title(
        self,
        *,
        first_user_query: str,
        assistant_response_excerpt: str = "",
    ) -> SessionTitleResult:
        self.calls.append(
            {
                "first_user_query": first_user_query,
                "assistant_response_excerpt": assistant_response_excerpt,
            }
        )
        return self.result


class _RaisingTitleService:
    async def generate_title(
        self,
        *,
        first_user_query: str,  # noqa: ARG002
        assistant_response_excerpt: str = "",  # noqa: ARG002
    ) -> SessionTitleResult:
        raise RuntimeError("title task exploded")


@pytest.mark.asyncio
async def test_langgraph_starts_first_turn_title_before_answer_completes() -> None:
    runtime_started = asyncio.Event()
    release_runtime = asyncio.Event()

    class Runtime:
        async def stream(self, request: GraphRunRequest):
            runtime_started.set()
            await release_runtime.wait()
            result = _completed_graph_result(request)
            yield GraphStreamUpdate(events=result.events, result=result)

    class Memory:
        async def register_session(
            self,
            session_id: str,
            *,
            user_id: str | None = None,
            **_kwargs: Any,
        ) -> None:
            assert session_id == "session-1"
            assert user_id == "user-1"

        async def prepare_session_title_generation(
            self,
            session_id: str,
            *,
            user_id: str | None = None,
        ) -> bool:
            assert session_id == "session-1"
            assert user_id == "user-1"
            return True

        async def complete_session_title_generation(
            self,
            _session_id: str,
            **_kwargs: Any,
        ) -> bool:
            return True

        async def store_interaction(self, _interaction: Any) -> None:
            return None

    title_service = _TitleService(
        SessionTitleResult(title="Cash-flow buffer", status="ready", source="auto")
    )
    background_tasks: set[asyncio.Task[Any]] = set()
    svc = LangGraphChatService(
        runtime_service=Runtime(),  # type: ignore[arg-type]
        memory_service=Memory(),  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=background_tasks,
    )

    async def consume_stream() -> None:
        async for _event in svc.stream(
            query="Should I pay my card now or keep more cash?",
            session_id="session-1",
            provider="xai",
            provider_model="grok-test",
            actor="user-1",
            user_id="user-1",
        ):
            pass

    stream_task = asyncio.create_task(consume_stream())
    await runtime_started.wait()
    await asyncio.sleep(0)

    assert title_service.calls == [
        {
            "first_user_query": "Should I pay my card now or keep more cash?",
            "assistant_response_excerpt": "",
        }
    ]

    release_runtime.set()
    await stream_task
    await asyncio.gather(*list(background_tasks))


@pytest.mark.asyncio
async def test_langgraph_title_generation_writes_auto_title() -> None:
    class Memory:
        async def prepare_session_title_generation(
            self,
            session_id: str,
            *,
            user_id: str | None = None,
        ) -> bool:
            assert session_id == "session-1"
            assert user_id == "user-1"
            return True

        async def complete_session_title_generation(
            self,
            session_id: str,
            *,
            title: str,
            title_status: str,
            title_source: str,
            title_error: str | None,
            user_id: str | None = None,
        ) -> bool:
            self.completed = {
                "session_id": session_id,
                "title": title,
                "title_status": title_status,
                "title_source": title_source,
                "title_error": title_error,
                "user_id": user_id,
            }
            return True

    memory = Memory()
    title_service = _TitleService(
        SessionTitleResult(title="Cash-flow buffer", status="ready", source="auto")
    )
    background_tasks: set[asyncio.Task[Any]] = set()
    svc = LangGraphChatService(
        runtime_service=object(),
        memory_service=memory,  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=background_tasks,
    )

    await svc._maybe_schedule_session_title_generation(
        session_id="session-1",
        user_id="user-1",
        first_user_query="Should I pay my card now or keep more cash?",
        assistant_response_excerpt="",
    )
    await asyncio.gather(*list(background_tasks))

    assert title_service.calls == [
        {
            "first_user_query": "Should I pay my card now or keep more cash?",
            "assistant_response_excerpt": "",
        }
    ]
    assert memory.completed == {
        "session_id": "session-1",
        "title": "Cash-flow buffer",
        "title_status": "ready",
        "title_source": "auto",
        "title_error": None,
        "user_id": "user-1",
    }


@pytest.mark.asyncio
async def test_langgraph_title_generation_skips_manual_or_ready_title() -> None:
    class Memory:
        async def prepare_session_title_generation(
            self,
            session_id: str,
            *,
            user_id: str | None = None,
        ) -> bool:
            assert session_id == "session-1"
            assert user_id == "user-1"
            return False

    title_service = _TitleService(
        SessionTitleResult(title="Should not run", status="ready", source="auto")
    )
    svc = LangGraphChatService(
        runtime_service=object(),
        memory_service=Memory(),  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=set(),
    )

    await svc._maybe_schedule_session_title_generation(
        session_id="session-1",
        user_id="user-1",
        first_user_query="Manual title already exists",
        assistant_response_excerpt="",
    )

    assert title_service.calls == []


@pytest.mark.asyncio
async def test_langgraph_title_generation_failure_marks_pending_failed() -> None:
    class Memory:
        async def prepare_session_title_generation(
            self,
            session_id: str,
            *,
            user_id: str | None = None,
        ) -> bool:
            assert session_id == "session-1"
            assert user_id == "user-1"
            return True

        async def complete_session_title_generation(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> bool:
            raise AssertionError("completion should not run after title failure")

        async def fail_session_title_generation(
            self,
            session_id: str,
            *,
            title_error: str,
            user_id: str | None = None,
        ) -> bool:
            self.failed = {
                "session_id": session_id,
                "title_error": title_error,
                "user_id": user_id,
            }
            return True

    memory = Memory()
    background_tasks: set[asyncio.Task[Any]] = set()
    svc = LangGraphChatService(
        runtime_service=object(),
        memory_service=memory,  # type: ignore[arg-type]
        session_title_service=_RaisingTitleService(),  # type: ignore[arg-type]
        background_tasks=background_tasks,
    )

    await svc._maybe_schedule_session_title_generation(
        session_id="session-1",
        user_id="user-1",
        first_user_query="Will this title fail?",
        assistant_response_excerpt="",
    )
    await asyncio.gather(*list(background_tasks))

    assert memory.failed == {
        "session_id": "session-1",
        "title_error": "title task exploded",
        "user_id": "user-1",
    }


@pytest.mark.asyncio
async def test_backfill_session_titles_dry_run_reports_without_writes() -> None:
    class Memory:
        async def list_session_title_backfill_candidates(
            self,
            *,
            limit: int,
            user_id: str | None = None,
        ) -> list[dict[str, str]]:
            assert limit == 10
            assert user_id == "user-1"
            return [
                {
                    "session_id": "session-1",
                    "first_user_query": "How should I plan RSU taxes?",
                    "assistant_response_excerpt": "Start with vesting and withholding.",
                }
            ]

        async def complete_session_title_generation(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> bool:
            raise AssertionError("dry-run must not write titles")

    title_service = _TitleService(
        SessionTitleResult(title="RSU tax plan", status="ready", source="auto")
    )

    result = await backfill_session_titles(
        memory=Memory(),
        title_service=title_service,  # type: ignore[arg-type]
        apply=False,
        limit=10,
        actor="user-1",
    )

    assert result.candidates == 1
    assert result.generated == 1
    assert result.written == 0


@pytest.mark.asyncio
async def test_backfill_session_titles_apply_writes_candidates() -> None:
    class Memory:
        def __init__(self) -> None:
            self.writes: list[dict[str, str | None]] = []

        async def list_session_title_backfill_candidates(
            self,
            *,
            limit: int,
            user_id: str | None = None,
        ) -> list[dict[str, str]]:
            assert limit == 10
            assert user_id == "user-1"
            return [
                {
                    "session_id": "session-1",
                    "first_user_query": "How should I plan RSU taxes?",
                    "assistant_response_excerpt": "Start with vesting and withholding.",
                }
            ]

        async def complete_session_title_generation(
            self,
            session_id: str,
            *,
            title: str,
            title_status: str,
            title_source: str,
            title_error: str | None,
            user_id: str | None = None,
        ) -> bool:
            self.writes.append(
                {
                    "session_id": session_id,
                    "title": title,
                    "title_status": title_status,
                    "title_source": title_source,
                    "title_error": title_error,
                    "user_id": user_id,
                }
            )
            return True

    memory = Memory()
    title_service = _TitleService(
        SessionTitleResult(title="RSU tax plan", status="ready", source="auto")
    )

    result = await backfill_session_titles(
        memory=memory,
        title_service=title_service,  # type: ignore[arg-type]
        apply=True,
        limit=10,
        actor="user-1",
    )

    assert result.candidates == 1
    assert result.generated == 1
    assert result.written == 1
    assert memory.writes == [
        {
            "session_id": "session-1",
            "title": "RSU tax plan",
            "title_status": "ready",
            "title_source": "auto",
            "title_error": None,
            "user_id": "user-1",
        }
    ]
