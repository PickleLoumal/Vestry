from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from vestry.mission.contracts import (
    CreateFinancialMission,
    FinancialMission,
    FinancialMissionEdge,
    FinancialMissionNode,
    FinancialMissionNodeDefinition,
    FinancialMissionNodeEffectiveState,
    FinancialMissionNodeProgressUpdate,
    FinancialMissionNodeStatus,
    FinancialMissionOutcomeEvaluationPlan,
    FinancialMissionResource,
    FinancialMissionResourceKind,
    FinancialMissionSnapshot,
    FinancialMissionStatus,
    ReplaceFinancialMissionGraph,
    RequiredDeliverableClause,
    RequiredEvidenceClause,
    RequiredMetricClause,
    UpdateFinancialMissionProgress,
    canonical_payload_sha256,
    derive_node_effective_states,
    financial_mission_id_for_command,
    node_execution_is_current,
    validate_financial_mission_acceptance_bindings,
)
from vestry.mission.postgres import PostgresFinancialMissionStore
from vestry.mission.schema import FINANCIAL_MISSION_SCHEMA_SQL


def test_graph_contract_rejects_cycles() -> None:
    nodes = tuple(
        FinancialMissionNodeDefinition(
            node_key=key,
            kind="compute",
            executor="vestry",
            title=key,
            instruction=f"Compute {key}.",
        )
        for key in ("a", "b")
    )
    with pytest.raises(ValidationError, match="acyclic"):
        ReplaceFinancialMissionGraph.model_validate(
            {
                "nodes": [item.model_dump(mode="json") for item in nodes],
                "edges": [
                    {
                        "prerequisite_node_key": "a",
                        "dependent_node_key": "b",
                    },
                    {
                        "prerequisite_node_key": "b",
                        "dependent_node_key": "a",
                    },
                ],
            }
        )


def test_acceptance_clauses_have_one_declared_graph_producer() -> None:
    clauses = (
        RequiredEvidenceClause(
            clause_id="category-comparison-evidence",
            evidence_key="category-comparison",
        ),
        RequiredDeliverableClause(
            clause_id="ranked-leak-report",
            deliverable_key="ranked-leak-report",
        ),
    )
    graph = ReplaceFinancialMissionGraph(
        nodes=(
            FinancialMissionNodeDefinition(
                node_key="compute",
                kind="compute",
                executor="vestry",
                title="Compute",
                instruction="Compare categories.",
                spec={"produces_evidence_keys": ["category-comparison"]},
            ),
            FinancialMissionNodeDefinition(
                node_key="publish",
                kind="publish",
                executor="vestry",
                title="Publish",
                instruction="Rank the leak.",
                spec={"produces_deliverable_keys": ["ranked-leak-report"]},
            ),
        )
    )

    validate_financial_mission_acceptance_bindings(clauses, graph.nodes)
    missing_output = graph.model_copy(
        update={
            "nodes": (
                graph.nodes[0].model_copy(update={"spec": {}}),
                graph.nodes[1],
            )
        }
    )
    with pytest.raises(ValueError, match="exactly one node"):
        validate_financial_mission_acceptance_bindings(
            clauses,
            missing_output.nodes,
        )


def test_create_identity_includes_the_origin_session() -> None:
    first = financial_mission_id_for_command(
        user_id="user-1",
        origin_session_id="session-a",
        command_id="create-1",
    )
    assert first == financial_mission_id_for_command(
        user_id="user-1",
        origin_session_id="session-a",
        command_id="create-1",
    )
    assert first != financial_mission_id_for_command(
        user_id="user-1",
        origin_session_id="session-b",
        command_id="create-1",
    )


def test_node_resource_satisfies_acceptance_only_when_producer_is_current() -> None:
    now = datetime(2026, 8, 28, tzinfo=UTC)
    mission_id = uuid4()
    node_id = uuid4()
    current_fingerprint = canonical_payload_sha256({"input": 1})
    mission = FinancialMission(
        id=mission_id,
        user_id="user-1",
        ledger_id=uuid4(),
        origin_session_id="session-a",
        objective="Compare choices.",
        acceptance_clauses=(
            RequiredMetricClause(clause_id="metric", metric_key="npv"),
        ),
        outcome_evaluation_plan=FinancialMissionOutcomeEvaluationPlan(
            clause_ids=("metric",)
        ),
        status=FinancialMissionStatus.ACTIVE,
        active_ledger_revision=1,
        token_budget=None,
        tokens_used=0,
        deadline_at=None,
        version=3,
        completed_at=None,
        created_at=now,
        updated_at=now,
    )
    node = FinancialMissionNode(
        id=node_id,
        mission_id=mission_id,
        user_id="user-1",
        node_key="compute",
        kind="compute",
        executor="vestry",
        title="Compute",
        instruction="Compute NPV.",
        spec={"produces_metric_keys": ["npv"]},
        status=FinancialMissionNodeStatus.SUCCEEDED,
        position=0,
        input_fingerprint=current_fingerprint,
        executed_input_fingerprint=current_fingerprint,
        executed_ledger_revision=1,
        output_fingerprint=canonical_payload_sha256({"output": 1}),
        last_error=None,
        created_at=now,
        updated_at=now,
    )
    resource = FinancialMissionResource(
        id=uuid4(),
        mission_id=mission_id,
        user_id="user-1",
        node_id=node_id,
        kind=FinancialMissionResourceKind.FINDING,
        resource_key="metric:npv:base",
        payload={"metric_key": "npv", "scenario_id": None},
        content_hash=canonical_payload_sha256({"npv": 10}),
        created_version=3,
        updated_version=3,
        created_at=now,
        updated_at=now,
    )
    snapshot = FinancialMissionSnapshot(
        mission=mission,
        nodes=(node,),
        resources=(resource,),
    )
    assert PostgresFinancialMissionStore._evaluate_acceptance(snapshot).satisfied

    other_node = node.model_copy(
        update={"id": uuid4(), "node_key": "other", "spec": {}}
    )
    wrong_producer = snapshot.model_copy(
        update={
            "nodes": (node, other_node),
            "resources": (resource.model_copy(update={"node_id": other_node.id}),),
        }
    )
    assert not PostgresFinancialMissionStore._evaluate_acceptance(
        wrong_producer
    ).satisfied

    for stale_node in (
        node.model_copy(update={"status": FinancialMissionNodeStatus.RUNNING}),
        node.model_copy(
            update={"input_fingerprint": canonical_payload_sha256({"input": 2})}
        ),
    ):
        stale = snapshot.model_copy(update={"nodes": (stale_node,)})
        assert not PostgresFinancialMissionStore._evaluate_acceptance(stale).satisfied


def test_mission_scoped_resource_cannot_satisfy_node_bound_acceptance() -> None:
    now = datetime(2026, 8, 28, tzinfo=UTC)
    mission_id = uuid4()
    mission = FinancialMission(
        id=mission_id,
        user_id="user-1",
        ledger_id=uuid4(),
        origin_session_id="session-a",
        objective="Compare choices.",
        acceptance_clauses=(
            RequiredMetricClause(clause_id="metric", metric_key="npv"),
        ),
        outcome_evaluation_plan=FinancialMissionOutcomeEvaluationPlan(
            clause_ids=("metric",)
        ),
        status=FinancialMissionStatus.ACTIVE,
        active_ledger_revision=1,
        token_budget=None,
        tokens_used=0,
        deadline_at=None,
        version=3,
        completed_at=None,
        created_at=now,
        updated_at=now,
    )
    node = FinancialMissionNode(
        id=uuid4(),
        mission_id=mission_id,
        user_id="user-1",
        node_key="compute",
        kind="compute",
        executor="vestry",
        title="Compute",
        instruction="Compute NPV.",
        spec={"produces_metric_keys": ["npv"]},
        status=FinancialMissionNodeStatus.SUCCEEDED,
        position=0,
        input_fingerprint=canonical_payload_sha256({"input": 1}),
        executed_input_fingerprint=canonical_payload_sha256({"input": 1}),
        executed_ledger_revision=1,
        output_fingerprint=canonical_payload_sha256({"output": 1}),
        last_error=None,
        created_at=now,
        updated_at=now,
    )
    resource = FinancialMissionResource(
        id=uuid4(),
        mission_id=mission_id,
        user_id="user-1",
        node_id=None,
        kind=FinancialMissionResourceKind.FINDING,
        resource_key="metric:npv:base",
        payload={"metric_key": "npv", "scenario_id": None},
        content_hash=canonical_payload_sha256({"npv": 10}),
        created_version=3,
        updated_version=3,
        created_at=now,
        updated_at=now,
    )
    snapshot = FinancialMissionSnapshot(
        mission=mission,
        nodes=(node,),
        resources=(resource,),
    )
    assert not PostgresFinancialMissionStore._evaluate_acceptance(snapshot).satisfied

    scoped = snapshot.model_copy(
        update={
            "resources": (
                resource.model_copy(
                    update={
                        "payload": {
                            "scope": "mission",
                            "metric_key": "npv",
                            "scenario_id": None,
                        }
                    }
                ),
            )
        }
    )
    assert not PostgresFinancialMissionStore._evaluate_acceptance(scoped).satisfied


def test_progress_contract_allows_one_atomic_node_handoff() -> None:
    progress = UpdateFinancialMissionProgress(
        expected_version=3,
        command_id="progress-1",
        updates=(
            FinancialMissionNodeProgressUpdate(
                node_key="classify",
                status=FinancialMissionNodeStatus.SUCCEEDED,
            ),
            FinancialMissionNodeProgressUpdate(
                node_key="rank",
                status=FinancialMissionNodeStatus.RUNNING,
            ),
        ),
    )
    assert tuple(item.status for item in progress.updates) == (
        FinancialMissionNodeStatus.SUCCEEDED,
        FinancialMissionNodeStatus.RUNNING,
    )

    with pytest.raises(ValidationError, match="at most one running node"):
        UpdateFinancialMissionProgress(
            expected_version=3,
            command_id="progress-2",
            updates=(
                FinancialMissionNodeProgressUpdate(
                    node_key="classify",
                    status=FinancialMissionNodeStatus.RUNNING,
                ),
                FinancialMissionNodeProgressUpdate(
                    node_key="rank",
                    status=FinancialMissionNodeStatus.RUNNING,
                ),
            ),
        )


def test_local_and_cloud_schema_expose_the_five_table_contract() -> None:
    migration = Path(
        "supabase/migrations/20260828000100_financial_mission_runtime.sql"
    ).read_text()
    tables = (
        "financial_missions",
        "financial_mission_nodes",
        "financial_mission_edges",
        "financial_mission_resources",
        "financial_mission_events",
    )
    for table in tables:
        assert f"memory.{table}" in FINANCIAL_MISSION_SCHEMA_SQL
        assert f"memory.{table}" in migration
    assert FINANCIAL_MISSION_SCHEMA_SQL.count("CREATE TABLE IF NOT EXISTS") == 5
    assert migration.count("CREATE TABLE IF NOT EXISTS") == 5
    assert (
        "CREATE TABLE IF NOT EXISTS memory.financial_mission_attempts"
        not in FINANCIAL_MISSION_SCHEMA_SQL
    )
    assert (
        "CREATE TABLE IF NOT EXISTS memory.financial_mission_attempts" not in migration
    )
    for sql in (FINANCIAL_MISSION_SCHEMA_SQL, migration):
        assert "DROP TABLE memory.financial_mission_attempts CASCADE" in sql
        assert "DROP COLUMN IF EXISTS attempt_count" in sql
        assert "DROP COLUMN IF EXISTS attempt_id" in sql
        assert "DROP COLUMN IF EXISTS max_parallelism" in sql
        assert "DROP COLUMN IF EXISTS next_evaluation_at" in sql
        assert (
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "idx_financial_mission_nodes_one_running" in sql
        )
        assert "WHERE status = 'running'" in sql
    # The frozen Ledger copy is gone: both schemas must drop its columns and
    # the triplet constraint that only made sense while it existed.
    for sql in (FINANCIAL_MISSION_SCHEMA_SQL, migration):
        assert "ADD COLUMN IF NOT EXISTS active_ledger_revision" in sql
        assert "DROP CONSTRAINT IF EXISTS financial_missions_snapshot_triplet" in sql
        assert "DROP COLUMN IF EXISTS active_snapshot_id" in sql
        assert "DROP COLUMN IF EXISTS snapshot_sync_pending" in sql
        assert "'capture_snapshot', 'research'" not in sql
    assert "WHERE kind = 'capture_snapshot'" not in FINANCIAL_MISSION_SCHEMA_SQL
    kind_migration = (
        Path(__file__).parents[1]
        / "supabase/migrations/20260929010000_financial_mission_step_labels.sql"
    ).read_text()
    for sql in (FINANCIAL_MISSION_SCHEMA_SQL, kind_migration):
        assert "DROP CONSTRAINT IF EXISTS financial_mission_nodes_kind_allowed" in sql
    # Freshness is a node-level execution fact, not a rewritten fingerprint,
    # so both schemas carry the column and backfill succeeded rows.
    for sql in (FINANCIAL_MISSION_SCHEMA_SQL, migration):
        assert "ADD COLUMN IF NOT EXISTS executed_ledger_revision" in sql
        assert "financial_mission_nodes_executed_revision_non_negative" in sql, (
            "the executed revision needs its own non-negative guard"
        )
        assert "SET executed_ledger_revision = mission.active_ledger_revision" in sql
    assert (
        "status IN ('active', 'blocked', 'completed', 'failed', 'cancelled')"
        in migration
    )
    assert "DROP POLICY IF EXISTS financial_missions_owner_all" in migration
    runtime_grant_tail = (
        "memory.financial_mission_resources\n            TO vestry_memory"
    )
    assert runtime_grant_tail in migration
    assert "ENABLE ROW LEVEL SECURITY" in FINANCIAL_MISSION_SCHEMA_SQL
    assert "ENABLE ROW LEVEL SECURITY" in migration


def test_pinned_ledger_revision_is_optional_and_never_negative() -> None:
    unpinned = CreateFinancialMission(
        user_id="user-1",
        ledger_id=uuid4(),
        objective="Compare choices.",
    )
    assert unpinned.active_ledger_revision is None

    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        CreateFinancialMission(
            user_id="user-1",
            ledger_id=uuid4(),
            objective="Compare choices.",
            active_ledger_revision=-1,
        )


def _succeeded_node(
    *,
    node_key: str = "compute",
    executed_ledger_revision: int | None = 4,
    node_id: object | None = None,
) -> FinancialMissionNode:
    now = datetime(2026, 8, 28, tzinfo=UTC)
    fingerprint = canonical_payload_sha256({"node": node_key})
    return FinancialMissionNode(
        id=node_id or uuid4(),
        mission_id=uuid4(),
        user_id="user-1",
        node_key=node_key,
        kind="compute",
        executor="vestry",
        title=node_key,
        instruction=f"Compute {node_key}.",
        spec={},
        status=FinancialMissionNodeStatus.SUCCEEDED,
        position=0,
        input_fingerprint=fingerprint,
        executed_input_fingerprint=fingerprint,
        executed_ledger_revision=executed_ledger_revision,
        output_fingerprint=canonical_payload_sha256({"output": node_key}),
        last_error=None,
        created_at=now,
        updated_at=now,
    )


def test_node_identity_is_independent_of_the_pinned_ledger_revision() -> None:
    definitions = {
        key: FinancialMissionNodeDefinition(
            node_key=key,
            kind="compute",
            executor="vestry",
            title=key,
            instruction=f"Compute {key}.",
        )
        for key in ("read", "compare")
    }
    edge_pairs = {("read", "compare")}
    mission = FinancialMission(
        id=uuid4(),
        user_id="user-1",
        ledger_id=uuid4(),
        origin_session_id="session-a",
        objective="Compare choices.",
        acceptance_clauses=(),
        outcome_evaluation_plan=FinancialMissionOutcomeEvaluationPlan(),
        status=FinancialMissionStatus.ACTIVE,
        active_ledger_revision=1,
        token_budget=None,
        tokens_used=0,
        deadline_at=None,
        version=1,
        completed_at=None,
        created_at=datetime(2026, 8, 28, tzinfo=UTC),
        updated_at=datetime(2026, 8, 28, tzinfo=UTC),
    )
    derive = PostgresFinancialMissionStore._derive_graph_fingerprints
    at_revision_one = derive(
        mission=mission,
        definitions=definitions,
        edge_pairs=edge_pairs,
        existing={},
    )
    at_revision_nine = derive(
        mission=mission.model_copy(update={"active_ledger_revision": 9}),
        definitions=definitions,
        edge_pairs=edge_pairs,
        existing={},
    )
    assert at_revision_one == at_revision_nine, (
        "a Ledger write must not restate node identity; otherwise every "
        "succeeded step is rewritten as never-run"
    )


def test_execution_currency_compares_revisions_without_erasing_the_run() -> None:
    node = _succeeded_node(executed_ledger_revision=4)

    assert node_execution_is_current(node, ledger_revision=4)
    assert node_execution_is_current(node, ledger_revision=3)
    assert not node_execution_is_current(node, ledger_revision=5)
    # An unpinned Mission has no Ledger position to fall behind.
    assert node_execution_is_current(node, ledger_revision=None)
    # A step that never ran against a revision cannot claim currency.
    assert not node_execution_is_current(
        node.model_copy(update={"executed_ledger_revision": None}),
        ledger_revision=5,
    )
    # Semantic identity still governs on its own.
    assert not node_execution_is_current(
        node.model_copy(
            update={"input_fingerprint": canonical_payload_sha256({"node": "other"})}
        ),
        ledger_revision=4,
    )


def test_a_ledger_write_marks_succeeded_steps_stale_not_pending() -> None:
    first = _succeeded_node(node_key="read", executed_ledger_revision=4)
    second = _succeeded_node(node_key="compare", executed_ledger_revision=4)
    edges = (
        FinancialMissionEdge(
            mission_id=first.mission_id,
            user_id="user-1",
            prerequisite_node_id=first.id,
            dependent_node_id=second.id,
            created_at=first.created_at,
        ),
    )
    nodes = (first, second)

    fresh = derive_node_effective_states(nodes, edges, ledger_revision=4)
    assert set(fresh.values()) == {FinancialMissionNodeEffectiveState.SUCCEEDED}

    stale = derive_node_effective_states(nodes, edges, ledger_revision=7)
    assert set(stale.values()) == {FinancialMissionNodeEffectiveState.STALE}
    for node in nodes:
        assert node.executed_input_fingerprint == node.input_fingerprint, (
            "staleness must not erase the record that the step ran"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("chat_completed", "forced_status", "expected_status"),
    [
        (False, None, "active"),
        (True, None, "completed"),
        (False, FinancialMissionStatus.FAILED, "failed"),
        (False, FinancialMissionStatus.BLOCKED, "blocked"),
    ],
)
async def test_step_completion_waits_for_the_verified_chat_terminal(
    chat_completed: bool,
    forced_status: FinancialMissionStatus | None,
    expected_status: str,
) -> None:
    """A completed checklist cannot prevent a later verifier failure/interruption."""
    from unittest.mock import AsyncMock

    from tests.test_financial_mission_turn_finalizer import _snapshot

    snapshot = _snapshot(
        mission_id=uuid4(), status=FinancialMissionStatus.ACTIVE, version=2
    )
    node = _succeeded_node(executed_ledger_revision=1).model_copy(
        update={"mission_id": snapshot.mission.id}
    )
    snapshot = snapshot.model_copy(update={"nodes": (node,)})
    store = PostgresFinancialMissionStore(memory=object())
    store._required_snapshot_on_connection = AsyncMock(return_value=snapshot)
    conn = AsyncMock()
    conn.fetchrow.return_value = snapshot.mission.model_dump(mode="json")

    await store._settle_mission_on_connection(
        conn,
        mission=snapshot.mission,
        new_version=3,
        tokens_used=0,
        now=snapshot.mission.updated_at,
        chat_completed=chat_completed,
        forced_status=forced_status,
    )
    assert conn.fetchrow.call_args.args[3] == expected_status
