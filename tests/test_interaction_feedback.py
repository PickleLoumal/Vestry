from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services.analysis import _normalize_session_history_item
from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
)
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_runtime_store
from vestry.presentation.routers import agents


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    return app


def _attributed_answer() -> tuple[AnswerDocument, AttributionGraphSnapshot]:
    document = AnswerDocument.create(
        document_id="doc-feedback",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="Runway looks healthy.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-feedback",
        run_id="run-feedback",
        session_id="sess-1",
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
    return document, attribution




def test_session_history_item_exposes_feedback_vote() -> None:
    document, attribution = _attributed_answer()
    item = _normalize_session_history_item(
        {
            "id": "run-1",
            "query": "How is my runway?",
            "response_summary": "Runway looks healthy.",
            "document": document,
            "attribution": attribution,
            "feedback_vote": 1,
            "created_at": "2026-04-29T10:00:00+00:00",
        }
    )

    assert item["feedback_vote"] == 1


def test_agents_feedback_route_records_vote() -> None:
    class _RuntimeStore:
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
            document, attribution = _attributed_answer()
            return Interaction(
                interaction_id=interaction_id,
                session_id=session_id,
                query="How is my runway?",
                response_summary="Runway looks healthy.",
                document=document,
                attribution=attribution,
                tools_used=["financial_health"],
                created_at=datetime.now(timezone.utc),
                feedback_vote=vote,
            )


    memory = _RuntimeStore()
    app = _agents_app()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="dev-token",  # type: ignore[arg-type]
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="bearer",
    )
    app.dependency_overrides[get_runtime_store] = lambda: memory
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
    assert response.json() == {
        "interaction_id": "run-1",
        "session_id": "sess-1",
        "feedback_vote": 1,
    }
