from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services.analysis import _normalize_session_history_item
from vestry.infrastructure.rag.memory import apply_interaction_feedback_score
from vestry.infrastructure.rag.models import Interaction
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_memory_service, get_rag_store
from vestry.presentation.routers import agents


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    return app


def test_feedback_score_boosts_upvotes_and_penalizes_downvotes() -> None:
    assert apply_interaction_feedback_score(0.72, 1) == 0.8
    assert apply_interaction_feedback_score(0.72, -1) == 0.52
    assert apply_interaction_feedback_score(0.98, 1) == 1.0
    assert apply_interaction_feedback_score(0.05, -1) == 0.0
    assert apply_interaction_feedback_score(0.72, None) == 0.72


def test_session_history_item_exposes_feedback_vote() -> None:
    item = _normalize_session_history_item(
        {
            "id": "run-1",
            "query": "How is my runway?",
            "response_summary": "Runway looks healthy.",
            "feedback_vote": 1,
            "created_at": "2026-04-29T10:00:00+00:00",
        }
    )

    assert item["feedback_vote"] == 1


def test_session_history_restores_answer_from_markdown_when_parts_empty() -> None:
    """Persisted interactions may carry `parts: []`; replay must merge markdown fallback."""
    item = _normalize_session_history_item(
        {
            "id": "run-empty-parts",
            "query": "What about runway?",
            "parts": [],
            "markdown": "Runway estimate is **about 14 months** with {{FACT:q_001}} citations.",
            "facts": [{"id": "q_001", "label": "Runway Mo", "kind": "metric", "fact_scope": "user_financial"}],
            "created_at": "2026-04-29T11:00:00+00:00",
        }
    )

    assert item["parts"]
    assert item["parts"][0].get("type") == "text"
    assert "14 months" in (item["parts"][0].get("text") or "")
    assert item.get("markdown")
    assert "14 months" in str(item["markdown"])


def test_agents_feedback_route_records_vote_and_writes_validated_success_case() -> None:
    class _MemoryService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def set_interaction_feedback(
            self,
            *,
            session_id: str,
            interaction_id: str,
            actor: str,
            vote: int | None,
            user_id: str | None = None,
        ) -> Interaction:
            self.calls.append(
                {
                    "session_id": session_id,
                    "interaction_id": interaction_id,
                    "actor": actor,
                    "vote": vote,
                    "user_id": user_id,
                }
            )
            return Interaction(
                interaction_id=interaction_id,
                session_id=session_id,
                query="How is my runway?",
                response_summary="Runway looks healthy.",
                markdown="Runway looks healthy.",
                tools_used=["quant_deepscan"],
                created_at=datetime.now(timezone.utc),
                feedback_vote=vote,
            )

    class _RagStore:
        def __init__(self) -> None:
            self.validated: list[tuple[Interaction, str]] = []

        async def upsert_validated_success_case(
            self,
            interaction: Interaction,
            *,
            user_id: str,
        ) -> None:
            self.validated.append((interaction, user_id))

    memory = _MemoryService()
    rag = _RagStore()
    app = _agents_app()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="bearer",
    )
    app.dependency_overrides[get_memory_service] = lambda: memory
    app.dependency_overrides[get_rag_store] = lambda: rag
    client = TestClient(app)

    response = client.put(
        "/agents/sessions/sess-1/interactions/run-1/feedback",
        json={"vote": 1},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert memory.calls == [
        {
            "session_id": "sess-1",
            "interaction_id": "run-1",
            "actor": "dev-token",
            "vote": 1,
            "user_id": "dev-token",
        }
    ]
    assert [
        (interaction.interaction_id, user_id)
        for interaction, user_id in rag.validated
    ] == [("run-1", "dev-token")]
    assert response.json() == {
        "interaction_id": "run-1",
        "session_id": "sess-1",
        "feedback_vote": 1,
    }
