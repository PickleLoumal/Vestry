from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.backfill_session_titles import backfill_session_titles
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.support.responses import assistant_message_events
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.session_history import (
    RuntimeSessionHistoryBackend,
    SessionHistoryUnavailable,
)
from vestry.application.services.session_read_state import SessionReadState
from vestry.application.services.session_titles import (
    ProviderSessionTitleGenerator,
    SessionTitleResult,
    SessionTitleService,
)
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.presentation.dependencies import (
    CurrentUser,
    get_analysis_service,
    get_current_user,
    get_session_read_state_store,
)
from vestry.presentation.routers import agents
from vestry.presentation.schemas.agents import SessionTitleLookupResponse
from vestry.runtime import (
    AnswerDocumentEvent,
    WorkActivityEvent,
)
from vestry.runtime.contracts import RunCompletedEvent, RunOutput
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    TurnOutcome,
    TurnRequest,
    TurnRoute,
    TurnStatus,
)
from vestry.runtime.turn_coordinator import TurnCoordinator


@pytest.fixture(autouse=True)
def _isolate_runtime_identity_lookups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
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


class _ReadStates:
    async def get_states(
        self,
        session_ids: list[str],
        *,
        user_id: str,
    ) -> dict[str, SessionReadState]:
        del session_ids, user_id
        return {}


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


@pytest.mark.asyncio
async def test_qwen_session_title_uses_streaming_with_saved_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    class Client:
        enabled = True

        async def create(self, **kwargs: Any):
            requests.append(kwargs)

            async def events():
                for event in assistant_message_events("财务", "焦虑支持"):
                    yield event
                yield ResponseCompleted(response_id="title", usage={})

            return events()

    monkeypatch.setattr(
        "vestry.runtime.model_routing.resolve",
        lambda slot: SimpleNamespace(
            slot=slot,
            provider="qwen",
            model="Qwen3.6-27B",
            mode="qwen3.6-27b",
        ),
    )
    client = Client()
    generator = ProviderSessionTitleGenerator(
        provider_resolver=lambda **_kwargs: SimpleNamespace(
            client=client,
            model="Qwen3.6-27B",
        )
    )

    title = await generator.generate_session_title(
        first_user_query="我最近有点财务焦虑",
        assistant_response_excerpt="",
    )

    assert title == "财务焦虑支持"
    assert requests[0]["stream"] is True
    assert "max_output_tokens" not in requests[0]
    assert requests[0]["extra_body"]["provider_options"]["thinking"] is False
    assert requests[0]["model"] == "Qwen3.6-27B"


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
    backend = RuntimeSessionHistoryBackend(memory)  # type: ignore[arg-type]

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


@pytest.mark.asyncio
async def test_session_summary_failure_raises_canonical_history_error() -> None:
    memory = SimpleNamespace(
        get_session_summaries=AsyncMock(
            side_effect=RuntimeError("missing summary table")
        ),
    )

    with pytest.raises(SessionHistoryUnavailable):
        await RuntimeSessionHistoryBackend(memory).get_session_summaries(  # type: ignore[arg-type]
            user_id="user-1"
        )
    memory.get_session_summaries.assert_awaited_once_with(
        limit=100,
        user_id="user-1",
        archived=False,
    )


@pytest.mark.asyncio
async def test_archived_session_summary_failure_is_not_reported_as_empty() -> None:
    class Memory:
        async def get_session_summaries(self, **_kwargs: Any) -> list[dict[str, Any]]:
            raise RuntimeError("summary schema unavailable")

    with pytest.raises(SessionHistoryUnavailable):
        await RuntimeSessionHistoryBackend(Memory()).get_session_summaries(  # type: ignore[arg-type]
            user_id="user-1",
            archived=True,
        )


@pytest.mark.asyncio
async def test_posthoc_sidecar_failure_fails_turn_history() -> None:
    interaction = Interaction(
        interaction_id="turn-1",
        session_id="session-1",
        query="failed turn",
        response_summary="",
        interaction_kind="chat_turn",
        success=False,
    )

    class Memory:
        async def retrieve_turn_sidecars(
            self,
            interaction_ids: list[str],
            *,
            user_id: str | None,
        ) -> list[dict[str, Any]]:
            assert interaction_ids == ["turn-1"]
            assert user_id == "user-1"
            return [
                {
                    "id": interaction.interaction_id,
                    "session_id": interaction.session_id,
                    "feedback_vote": None,
                    "proposal_groups": [],
                }
            ]

        async def get_posthoc_verifications(self, **_kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("posthoc store unavailable")

    with pytest.raises(SessionHistoryUnavailable, match="turn sidecars unavailable"):
        await RuntimeSessionHistoryBackend(Memory()).get_turn_sidecars(  # type: ignore[arg-type]
            ["turn-1"],
            user_id="user-1",
        )


@pytest.mark.asyncio
async def test_turn_sidecars_still_require_current_proposal_state() -> None:
    class Memory:
        async def retrieve_turn_sidecars(self, _ids, *, user_id):
            assert user_id == "user-1"
            return [
                {
                    "id": "turn-1",
                    "session_id": "source-thread",
                    "feedback_vote": 1,
                    "proposal_groups": [{"group_id": "group-1", "status": "pending"}],
                }
            ]

        async def get_posthoc_verifications(self, **kwargs):
            assert kwargs["session_id"] is None
            assert kwargs["interaction_ids"] == ["turn-1"]
            return {}

    proposal = SimpleNamespace(
        get_group_documents=AsyncMock(
            side_effect=RuntimeError("proposal store unavailable")
        )
    )
    service = AnalysisService(RuntimeSessionHistoryBackend(Memory()), proposal)
    with pytest.raises(RuntimeError, match="proposal store unavailable"):
        await service.get_turn_sidecars(["turn-1"], user_id="user-1")
    proposal.get_group_documents.assert_awaited_once_with(["group-1"], actor="user-1")


@pytest.mark.asyncio
async def test_session_metadata_requires_authoritative_store() -> None:
    backend = RuntimeSessionHistoryBackend(None)

    with pytest.raises(SessionHistoryUnavailable):
        await backend.set_session_title("session-1", "Title", user_id="user-1")
    with pytest.raises(SessionHistoryUnavailable):
        await backend.update_session_organization(
            "session-1",
            user_id="user-1",
            is_pinned=True,
        )
    with pytest.raises(SessionHistoryUnavailable):
        await backend.get_session_title_lookup(["session-1"], user_id="user-1")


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


def test_sessions_route_reports_store_failure_as_unavailable() -> None:
    class Service:
        async def get_session_summaries(self, **_kwargs: Any) -> list[dict[str, Any]]:
            raise SessionHistoryUnavailable("session store unavailable")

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

    response = TestClient(app).get("/agents/sessions")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "session_history_unavailable"


def test_session_read_state_route_advances_only_the_authenticated_owner() -> None:
    class ReadStates:
        async def mark_read(
            self,
            *,
            session_id: str,
            user_id: str,
            through_global_seq: int,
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
    app.dependency_overrides[get_session_read_state_store] = lambda: ReadStates()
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

    missing_cursor = TestClient(app).put(
        "/agents/sessions/session-1/read-state",
        headers={"Authorization": "Bearer dev-token"},
        json={},
    )
    assert missing_cursor.status_code == 422


def test_authoritative_session_sidecar_routes_report_unavailable() -> None:
    class Service:
        async def set_session_title(self, *_args: Any, **_kwargs: Any) -> None:
            raise SessionHistoryUnavailable("title unavailable")

        async def update_session_organization(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> None:
            raise SessionHistoryUnavailable("organization unavailable")

        async def get_session_title_lookup(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> None:
            raise SessionHistoryUnavailable("title lookup unavailable")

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
    client = TestClient(app)

    responses = (
        client.patch("/agents/sessions/session-1", json={"title": "Title"}),
        client.put(
            "/agents/sessions/session-1/organization",
            json={"is_pinned": True},
        ),
        client.post(
            "/agents/session-titles",
            json={"session_ids": ["session-1"]},
        ),
    )

    assert [response.status_code for response in responses] == [503, 503, 503]


def test_session_read_state_route_reports_authoritative_failure() -> None:
    class ReadStates:
        async def mark_read(self, **_kwargs: Any) -> None:
            raise SessionHistoryUnavailable("read state unavailable")

    app = FastAPI()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    app.dependency_overrides[get_session_read_state_store] = lambda: ReadStates()
    app.include_router(agents.router, prefix="/agents")

    response = TestClient(app).put(
        "/agents/sessions/session-1/read-state",
        json={"through_global_seq": 12},
    )

    assert response.status_code == 503


@pytest.mark.asyncio
async def test_analysis_session_summaries_merge_live_pending_proposals() -> None:
    class History:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
            archived: bool = False,
        ) -> list[dict[str, Any]]:
            assert limit == 25
            assert user_id == "user-1"
            assert archived is False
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
        session_read_store=_ReadStates(),  # type: ignore[arg-type]
    )

    summaries = await service.get_session_summaries(limit=25, user_id="user-1")

    assert summaries[0]["needs_input"] is True
    assert summaries[1]["needs_input"] is False


@pytest.mark.asyncio
async def test_analysis_session_summaries_propagate_proposal_lookup_failure() -> None:
    class History:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
            archived: bool = False,
        ) -> list[dict[str, Any]]:
            del limit, user_id, archived
            return [{"session_id": "session-1"}]

    class Proposals:
        async def get_pending_session_ids(
            self,
            session_ids: list[str],
            *,
            actor: str,
        ) -> set[str]:
            del session_ids, actor
            raise RuntimeError("proposal store unavailable")

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        proposal_service=Proposals(),  # type: ignore[arg-type]
        session_read_store=_ReadStates(),  # type: ignore[arg-type]
    )

    with pytest.raises(RuntimeError, match="proposal store unavailable"):
        await service.get_session_summaries(user_id="user-1")


@pytest.mark.asyncio
async def test_session_history_propagates_proposal_hydration_failure() -> None:
    class History:
        async def get_session_history(
            self,
            **_kwargs: Any,
        ) -> list[dict[str, Any]]:
            return [
                {
                    "id": "interaction-1",
                    "interaction_kind": "tool_permission",
                    "interaction_metadata": {
                        "proposal_groups": [{"group_id": "group-1"}]
                    },
                }
            ]

    class Proposals:
        async def get_group_documents(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("proposal hydration unavailable")

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        proposal_service=Proposals(),  # type: ignore[arg-type]
    )

    with pytest.raises(RuntimeError, match="proposal hydration unavailable"):
        await service.get_session_history("session-1", user_id="user-1")


@pytest.mark.asyncio
async def test_analysis_session_summaries_require_read_state_owner() -> None:
    class History:
        async def get_session_summaries(
            self,
            **_kwargs: Any,
        ) -> list[dict[str, Any]]:
            return [{"session_id": "session-1"}]

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        proposal_service=SimpleNamespace(),  # type: ignore[arg-type]
    )

    with pytest.raises(SessionHistoryUnavailable, match="read state unavailable"):
        await service.get_session_summaries(user_id="user-1")


@pytest.mark.asyncio
async def test_analysis_session_summaries_merge_durable_read_state() -> None:
    class History:
        async def get_session_summaries(
            self,
            limit: int = 100,
            *,
            user_id: str | None = None,
            archived: bool = False,
        ) -> list[dict[str, Any]]:
            assert limit == 25
            assert user_id == "user-1"
            assert archived is False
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

    class Proposals:
        async def get_pending_session_ids(
            self,
            session_ids: list[str],
            *,
            actor: str,
        ) -> set[str]:
            assert session_ids == ["unread-session", "read-session"]
            assert actor == "user-1"
            return set()

    service = AnalysisService(
        history_service=History(),  # type: ignore[arg-type]
        proposal_service=Proposals(),  # type: ignore[arg-type]
        session_read_store=ReadStates(),  # type: ignore[arg-type]
    )

    summaries = await service.get_session_summaries(limit=25, user_id="user-1")

    assert summaries[0]["is_unread"] is True
    assert summaries[1]["is_unread"] is False


@pytest.mark.asyncio
async def test_memory_service_creates_and_reads_title_metadata_columns() -> None:
    executed: list[str] = []
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        @asynccontextmanager
        async def transaction(self) -> Any:
            yield self

        async def fetchval(self, query: str, *_args: Any) -> bool | str:
            if "current_schema()" in query:
                return "public"
            return False

        async def execute(self, query: str, *_args: Any) -> str:
            executed.append(query)
            return "OK"

        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            if "COALESCE(title_status" not in query:
                return []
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

    memory = RuntimeStore()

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
async def test_memory_service_title_writes_are_owner_guarded_and_cannot_resurrect() -> (
    None
):
    execute_calls: list[tuple[str, tuple[Any, ...]]] = []
    fetchrow_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def execute(self, query: str, *args: Any) -> str:
            execute_calls.append((query, args))
            return "INSERT 0 1"

        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            fetchrow_calls.append((query, args))
            return {"did_write": True}

    memory = RuntimeStore()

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
    assert "UPDATE rag_session_meta" in fetchrow_calls[0][0]
    assert "INSERT INTO rag_session_meta" not in fetchrow_calls[0][0]
    assert "WHERE session_id = $1" in fetchrow_calls[0][0]
    assert "AND user_id = $2" in fetchrow_calls[0][0]
    assert "COALESCE(title_source, '') <> 'manual'" in (fetchrow_calls[0][0])


@pytest.mark.asyncio
async def test_memory_session_access_predicates_require_exact_owner() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return []

    memory = RuntimeStore()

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
async def test_automation_processing_uses_exact_attempt_terminal_state() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return []

    memory = RuntimeStore()

    @asynccontextmanager
    async def connection() -> Any:
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    await memory.get_session_summaries(user_id="user-1")

    sql = fetch_calls[0][0]
    processing_sql = sql.split("END AS is_processing", 1)[0]
    assert "memory.automation_run_attempts attempt" in processing_sql
    assert "attempt.id = CASE" in processing_sql
    assert "THEN m.automation_attempt_id::uuid" in processing_sql
    assert "attempt.status IN ('running', 'needs_approval')" in processing_sql
    assert "memory.automation_runs run" not in processing_sql
    assert "'queued'" not in processing_sql


@pytest.mark.asyncio
async def test_session_summary_proposal_kinds_use_persistent_history() -> None:
    fetch_calls: list[tuple[str, tuple[Any, ...]]] = []

    class Connection:
        async def fetch(self, query: str, *args: Any) -> list[dict[str, Any]]:
            fetch_calls.append((query, args))
            return [
                {
                    "session_id": "old-proposal-session",
                    "last_activity_at": datetime(2026, 5, 1, tzinfo=UTC),
                    "title": "Old proposal",
                    "title_status": "ready",
                    "title_source": "auto",
                    "title_error": None,
                    "title_updated_at": None,
                    "proposal_kinds": ["transaction_batch", "goal"],
                }
            ]

    memory = RuntimeStore()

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

    memory = RuntimeStore()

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


def _complete_turn(
    request: TurnRequest,
    *,
    emitter: RunEventEmitter,
    route: TurnRoute = TurnRoute.AGENTIC,
    answer: str = "Model a monthly cash-flow buffer before paying the card.",
) -> TurnOutcome:
    emitter.emit(
        WorkActivityEvent,
        node="admission",
        item_id=f"{request.run_id}:matching-capabilities",
        activity_key="matching_capabilities",
        status="completed",
        metadata={"route": route.value},
    )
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
        session_id=request.session_id or request.run_id,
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
    final_identity = {
        "response_id": None,
        "item_id": f"{request.run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    emitter.emit(
        AnswerDocumentEvent,
        node="finalize",
        document=document,
        attribution=attribution,
        final_response_identity=final_identity,
    )
    output = RunOutput(document=document, attribution=attribution)
    emitter.emit(
        RunCompletedEvent,
        node="turn",
        output=output,
        final_response_identity=final_identity,
    )
    return TurnOutcome(
        request=request,
        provider=None,
        status=TurnStatus.COMPLETED,
        events=emitter.events,
        output=output,
        final_response_identity=final_identity,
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
async def test_turn_coordinator_starts_title_beside_answer_before_persistence() -> None:
    lifecycle: list[str] = []
    title_started = asyncio.Event()
    answer_started = asyncio.Event()
    release_title = asyncio.Event()
    release_answer = asyncio.Event()

    class Loop:
        def has_shadow_evaluation(self, _outcome: TurnOutcome) -> bool:
            return False

        async def execute(
            self,
            request: TurnRequest,
            *,
            emitter: RunEventEmitter,
            emit_started: bool,
            pending_input_source: str | None = None,
        ) -> TurnOutcome:
            assert emit_started is False
            assert pending_input_source is None
            lifecycle.append("answer")
            answer_started.set()
            await release_answer.wait()
            return _complete_turn(request, emitter=emitter)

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
            lifecycle.append("prepare")
            return True

        async def complete_session_title_generation(
            self,
            _session_id: str,
            **_kwargs: Any,
        ) -> bool:
            lifecycle.append("complete")
            return True

        async def store_interaction_history(self, _interaction: Any) -> None:
            lifecycle.append("persist")
            return None

    class TitleService:
        def __init__(self) -> None:
            self.calls: list[dict[str, str]] = []

        async def generate_title(
            self,
            *,
            first_user_query: str,
            assistant_response_excerpt: str,
        ) -> SessionTitleResult:
            lifecycle.append("title")
            self.calls.append(
                {
                    "first_user_query": first_user_query,
                    "assistant_response_excerpt": assistant_response_excerpt,
                }
            )
            title_started.set()
            await release_title.wait()
            return SessionTitleResult(
                title="Cash-flow buffer",
                status="ready",
                source="auto",
            )

    title_service = TitleService()
    background_tasks: set[asyncio.Task[Any]] = set()
    coordinator = TurnCoordinator(
        loop=Loop(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=Memory(),  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=background_tasks,
    )

    async def consume_stream() -> None:
        async for _event in coordinator.stream(
            query="Should I pay my card now or keep more cash?",
            session_id="session-1",
            provider="glm",
            provider_model="glm-5.2",
            actor="user-1",
            user_id="user-1",
        ):
            pass

    stream_task = asyncio.create_task(consume_stream())
    await asyncio.wait_for(
        asyncio.gather(title_started.wait(), answer_started.wait()),
        timeout=1,
    )

    assert title_service.calls == [
        {
            "first_user_query": "Should I pay my card now or keep more cash?",
            "assistant_response_excerpt": "",
        }
    ]
    assert lifecycle[0] == "prepare"
    assert {"answer", "title"}.issubset(lifecycle)
    assert "persist" not in lifecycle
    assert background_tasks

    release_answer.set()
    await asyncio.wait_for(stream_task, timeout=1)
    assert "persist" in lifecycle

    release_title.set()
    await asyncio.gather(*list(background_tasks))
    assert lifecycle[-1] == "complete"


@pytest.mark.asyncio
async def test_direct_turn_generates_title_alongside_native_memory_startup() -> None:
    class Loop:
        def has_shadow_evaluation(self, _outcome: TurnOutcome) -> bool:
            return False

        async def execute(
            self,
            request: TurnRequest,
            *,
            emitter: RunEventEmitter,
            emit_started: bool,
            pending_input_source: str | None = None,
        ) -> TurnOutcome:
            assert emit_started is False
            assert pending_input_source is None
            return _complete_turn(
                request,
                emitter=emitter,
                route=TurnRoute.DIRECT,
                answer="Hello!",
            )

    class Memory:
        def __init__(self) -> None:
            self.persisted = 0
            self.title_reservations = 0

        async def register_session(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def prepare_session_title_generation(
            self,
            *_args: Any,
            **_kwargs: Any,
        ) -> bool:
            self.title_reservations += 1
            return True

        async def complete_session_title_generation(
            self,
            _session_id: str,
            **kwargs: Any,
        ) -> bool:
            self.completed_title = kwargs["title"]
            return True

        async def store_interaction_history(self, _interaction: Any) -> None:
            self.persisted += 1

    class Memories:
        def __init__(self) -> None:
            self.calls = 0

        def start(self, *_args: Any, **_kwargs: Any) -> None:
            self.calls += 1

    memory = Memory()
    memories = Memories()
    title_service = _TitleService(
        SessionTitleResult(title="Friendly greeting", status="ready", source="auto")
    )
    coordinator = TurnCoordinator(
        loop=Loop(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        memories=memories,  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=(background_tasks := set()),
    )

    events = [
        event
        async for event in coordinator.stream(
            query="hello",
            session_id="session-direct",
            provider="glm",
            provider_model="glm-5.2",
            actor="user-1",
            user_id="user-1",
        )
    ]
    if background_tasks:
        await asyncio.gather(*list(background_tasks))

    assert events[-1].event == "run_completed"
    assert memory.persisted == 1
    assert memory.title_reservations == 1
    assert title_service.calls == [
        {
            "first_user_query": "hello",
            "assistant_response_excerpt": "",
        }
    ]
    assert memory.completed_title == "Friendly greeting"
    assert memories.calls == 1


@pytest.mark.asyncio
async def test_turn_coordinator_title_generation_writes_auto_title() -> None:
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
    coordinator = TurnCoordinator(
        loop=object(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=background_tasks,
    )

    await coordinator._run_session_title_generation(
        run_id="run-1",
        session_id="session-1",
        user_id="user-1",
        first_user_query="Should I pay my card now or keep more cash?",
        assistant_response_excerpt="",
    )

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
async def test_turn_coordinator_title_reservation_skips_manual_or_ready_title() -> None:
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
    coordinator = TurnCoordinator(
        loop=object(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=Memory(),  # type: ignore[arg-type]
        session_title_service=title_service,  # type: ignore[arg-type]
        background_tasks=set(),
    )

    prepared = await coordinator._prepare_session_title_generation(
        session_id="session-1",
        user_id="user-1",
        first_user_query="Manual title already exists",
    )

    assert prepared is False
    assert title_service.calls == []


@pytest.mark.asyncio
async def test_turn_coordinator_title_failure_marks_pending_failed() -> None:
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
    coordinator = TurnCoordinator(
        loop=object(),  # type: ignore[arg-type]
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memory_service=memory,  # type: ignore[arg-type]
        session_title_service=_RaisingTitleService(),  # type: ignore[arg-type]
        background_tasks=set(),
    )

    with pytest.raises(RuntimeError, match="title task exploded"):
        await coordinator._run_session_title_generation(
            run_id="run-1",
            session_id="session-1",
            user_id="user-1",
            first_user_query="Will this title fail?",
            assistant_response_excerpt="",
        )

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
