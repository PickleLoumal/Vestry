from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.attribution.evaluation import ShadowEvaluationResult
from vestry.attribution.observability import (
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
    aggregate_evaluation_observability,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_attribution_evaluation_store,
    get_current_user,
)
from vestry.presentation.routers.attribution_evaluations import router


def _record() -> AttributionEvaluationRecord:
    result = ShadowEvaluationResult(
        result_id="eval-1",
        graph_id="graph-1",
        graph_hash="a" * 64,
        run_id="run-1",
        session_id="session-1",
        document_id="document-1",
        document_revision=1,
        evaluator_version="eval-v1",
        input_digest="b" * 64,
        duration_ms=Decimal("12"),
        metrics=(),
        claims=(),
    )
    return AttributionEvaluationRecord.from_result(
        result,
        created_at=datetime(2026, 7, 20, tzinfo=UTC),
    )


class _Store:
    def __init__(self) -> None:
        self.record = _record()
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def get_for_run(self, **kwargs):
        self.calls.append(("get", kwargs))
        if kwargs["run_id"] == "missing":
            return None
        return self.record

    async def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return AttributionEvaluationPage(
            items=(self.record,),
            total=1,
            limit=kwargs["limit"],
            offset=kwargs["offset"],
        )

    async def aggregate(self, **kwargs):
        self.calls.append(("aggregate", kwargs))
        return aggregate_evaluation_observability((self.record,))


def _client(store: _Store | None) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000123"),
        username="test",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_attribution_evaluation_store] = lambda: store
    return TestClient(app)


def test_evaluation_routes_are_user_scoped_and_surface_unavailable_metrics() -> None:
    store = _Store()
    client = _client(store)

    detail = client.get("/agents/attribution/evaluations/runs/run-1")
    listing = client.get("/agents/attribution/evaluations?limit=10&offset=2")
    metrics = client.get("/agents/attribution/evaluations/metrics")

    assert detail.status_code == 200
    assert listing.status_code == 200
    assert metrics.status_code == 200
    actor = "00000000-0000-0000-0000-000000000123"
    assert all(call[1]["user_id"] == actor for call in store.calls)
    metric_index = {item["name"]: item for item in metrics.json()["metrics"]}
    assert metric_index["claim_coverage"]["availability"] == "unavailable"
    assert metric_index["claim_coverage"]["value"] is None


def test_evaluation_routes_fail_closed_for_missing_storage_and_unknown_runs() -> None:
    assert (
        _client(None).get("/agents/attribution/evaluations/runs/run-1").status_code
        == 503
    )
    assert (
        _client(_Store()).get("/agents/attribution/evaluations/runs/missing").status_code
        == 404
    )


def test_evaluation_metrics_reject_an_inverted_time_window() -> None:
    response = _client(_Store()).get(
        "/agents/attribution/evaluations/metrics",
        params={
            "since": "2026-07-21T00:00:00Z",
            "until": "2026-07-20T00:00:00Z",
        },
    )

    assert response.status_code == 422
