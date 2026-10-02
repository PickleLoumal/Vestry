"""Typed contracts for the durable Financial Mission control plane."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from vestry.runtime.json_types import normalize_json_input

SHA256_PATTERN = r"^sha256:[0-9a-f]{64}$"
FINANCIAL_MISSION_COMMAND_NAMESPACE = UUID("b64a1a4b-1ee7-5eca-bfe2-91e918803a6e")


class FinancialMissionError(RuntimeError):
    """Base error for durable Mission operations."""


class FinancialMissionNotFoundError(FinancialMissionError, LookupError):
    """The owner-scoped Mission or Node does not exist."""


class FinancialMissionConflictError(FinancialMissionError):
    """An expected version or idempotency identity conflicts."""

    def __init__(
        self,
        message: str,
        *,
        current_version: int | None = None,
        expected_version: int | None = None,
    ) -> None:
        super().__init__(message)
        self.current_version = current_version
        self.expected_version = expected_version


class FinancialMissionInvariantError(FinancialMissionError, ValueError):
    """A proposed Mission mutation violates the domain graph contract."""


class _Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )


class FinancialMissionStatus(StrEnum):
    ACTIVE = "active"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# Descriptive step labels do not select executors, permissions or state changes.
type FinancialMissionNodeKind = str


class FinancialMissionNodeStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FinancialMissionNodeEffectiveState(StrEnum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    STALE = "stale"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class FinancialMissionResourceKind(StrEnum):
    DECISION = "decision"
    FINDING = "finding"
    EVIDENCE_LINK = "evidence_link"
    ARTIFACT = "artifact"
    DELIVERABLE = "deliverable"


class FinancialMissionEventType(StrEnum):
    CREATED = "mission_created"
    DEFINITION_UPDATED = "mission_definition_updated"
    GRAPH_REPLACED = "mission_graph_replaced"
    PROGRESS_UPDATED = "mission_progress_updated"
    CHAT_TERMINAL_ARCHIVED = "mission_chat_terminal_archived"
    INVALIDATED = "mission_invalidated"
    RESUMED = "mission_resumed"
    CANCELLED = "mission_cancelled"
    COMPLETED = "mission_completed"


class FinancialMissionChatTerminalStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RequiredScenarioClause(_Contract):
    clause_id: str = Field(min_length=1, max_length=191)
    type: Literal["required_scenario"] = "required_scenario"
    scenario_id: str = Field(min_length=1, max_length=191)
    required_metrics: tuple[str, ...] = ()


class RequiredMetricClause(_Contract):
    clause_id: str = Field(min_length=1, max_length=191)
    type: Literal["required_metric"] = "required_metric"
    metric_key: str = Field(min_length=1, max_length=191)
    scenario_id: str | None = Field(default=None, min_length=1, max_length=191)


class RequiredEvidenceClause(_Contract):
    clause_id: str = Field(min_length=1, max_length=191)
    type: Literal["required_evidence"] = "required_evidence"
    evidence_key: str = Field(min_length=1, max_length=191)


class RequiredDeliverableClause(_Contract):
    clause_id: str = Field(min_length=1, max_length=191)
    type: Literal["required_deliverable"] = "required_deliverable"
    deliverable_key: str = Field(min_length=1, max_length=191)


FinancialMissionAcceptanceClause = Annotated[
    RequiredScenarioClause
    | RequiredMetricClause
    | RequiredEvidenceClause
    | RequiredDeliverableClause,
    Field(discriminator="type"),
]


class FinancialMissionOutcomeEvaluationPlan(_Contract):
    schema_version: Literal[1] = 1
    method: Literal["all_clauses"] = "all_clauses"
    clause_ids: tuple[str, ...] = ()


class FinancialMissionNodeDefinition(_Contract):
    node_key: str = Field(min_length=1, max_length=191)
    kind: FinancialMissionNodeKind = "research"
    executor: str = Field(default="vestry", min_length=1, max_length=191)
    title: str = Field(min_length=1, max_length=500)
    instruction: str = Field(
        default_factory=lambda data: data.get("title", ""),
        validate_default=True,
        min_length=1,
        max_length=12_000,
    )
    spec: dict[str, JsonValue] = Field(
        default_factory=dict,
        description=(
            "Node output contract. Acceptance clauses bind to one producer "
            "through matching produces_evidence_keys, produces_deliverable_keys, "
            "produces_metric_keys, and produces_scenario_ids."
        ),
    )


class FinancialMissionEdgeDefinition(_Contract):
    prerequisite_node_key: str = Field(min_length=1, max_length=191)
    dependent_node_key: str = Field(min_length=1, max_length=191)

    @model_validator(mode="after")
    def reject_self_edge(self) -> FinancialMissionEdgeDefinition:
        if self.prerequisite_node_key == self.dependent_node_key:
            raise ValueError("a mission node cannot depend on itself")
        return self


class CreateFinancialMission(_Contract):
    mission_id: UUID | None = None
    user_id: str = Field(min_length=1)
    ledger_id: UUID
    origin_session_id: str | None = Field(default=None, min_length=1)
    objective: str = Field(min_length=1, max_length=4_000)
    acceptance_clauses: tuple[FinancialMissionAcceptanceClause, ...] = ()
    outcome_evaluation_plan: FinancialMissionOutcomeEvaluationPlan = Field(
        default_factory=FinancialMissionOutcomeEvaluationPlan
    )
    active_ledger_revision: int | None = Field(default=None, ge=0)
    token_budget: int | None = Field(default=None, gt=0)
    deadline_at: datetime | None = None

    @model_validator(mode="after")
    def validate_evaluation_plan(self) -> CreateFinancialMission:
        clause_ids = [item.clause_id for item in self.acceptance_clauses]
        if len(clause_ids) != len(set(clause_ids)):
            raise ValueError("acceptance clause ids must be unique")
        configured_ids = self.outcome_evaluation_plan.clause_ids
        if configured_ids and set(configured_ids) != set(clause_ids):
            raise ValueError(
                "outcome evaluation plan must reference every acceptance clause"
            )
        return self


class UpdateFinancialMissionDefinition(_Contract):
    objective: str | None = Field(default=None, min_length=1, max_length=4_000)
    acceptance_clauses: tuple[FinancialMissionAcceptanceClause, ...] | None = None
    outcome_evaluation_plan: FinancialMissionOutcomeEvaluationPlan | None = None
    token_budget: int | None = Field(default=None, gt=0)
    clear_token_budget: bool = False
    deadline_at: datetime | None = None
    clear_deadline: bool = False


class ReplaceFinancialMissionGraph(_Contract):
    nodes: tuple[FinancialMissionNodeDefinition, ...]
    edges: tuple[FinancialMissionEdgeDefinition, ...] = ()

    @model_validator(mode="after")
    def validate_graph(self) -> ReplaceFinancialMissionGraph:
        keys = [item.node_key for item in self.nodes]
        if not keys:
            raise ValueError("a mission graph must contain at least one node")
        if len(keys) != len(set(keys)):
            raise ValueError("mission node keys must be unique")
        key_set = set(keys)
        pairs: set[tuple[str, str]] = set()
        for edge in self.edges:
            pair = (edge.prerequisite_node_key, edge.dependent_node_key)
            if pair in pairs:
                raise ValueError("mission graph edges must be unique")
            pairs.add(pair)
            if pair[0] not in key_set or pair[1] not in key_set:
                raise ValueError("mission graph edge references an unknown node")
        topological_node_keys(keys, pairs)
        return self


class FinancialMissionResourceInput(_Contract):
    kind: FinancialMissionResourceKind
    resource_key: str = Field(min_length=1, max_length=191)
    payload: dict[str, JsonValue]
    node_id: UUID | None = None
    content_hash: str | None = Field(default=None, pattern=SHA256_PATTERN)


class FinancialMissionNodeProgressUpdate(_Contract):
    """One same-Chat node transition committed to the durable Mission board."""

    node_key: str = Field(min_length=1, max_length=191)
    status: FinancialMissionNodeStatus
    resources: tuple[FinancialMissionResourceInput, ...] = ()
    error: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def validate_transition_payload(self) -> FinancialMissionNodeProgressUpdate:
        if self.status not in {
            FinancialMissionNodeStatus.RUNNING,
            FinancialMissionNodeStatus.SUCCEEDED,
            FinancialMissionNodeStatus.FAILED,
        }:
            raise ValueError(
                "Mission progress updates must be running, succeeded, or failed"
            )
        if self.status == FinancialMissionNodeStatus.RUNNING:
            if self.resources:
                raise ValueError("a running Mission node cannot publish resources")
            if self.error is not None:
                raise ValueError("a running Mission node cannot carry an error")
        elif self.status == FinancialMissionNodeStatus.SUCCEEDED:
            if self.error is not None:
                raise ValueError("a succeeded Mission node cannot carry an error")
        elif self.error is None:
            raise ValueError("a failed Mission node requires an error payload")
        return self


class UpdateFinancialMissionProgress(_Contract):
    """Optimistic, idempotent node progress from the original Chat run."""

    expected_version: int = Field(ge=1)
    command_id: str = Field(min_length=1, max_length=191)
    updates: tuple[FinancialMissionNodeProgressUpdate, ...] = Field(min_length=1)
    tokens_used: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_updates(self) -> UpdateFinancialMissionProgress:
        node_keys = [item.node_key for item in self.updates]
        if len(node_keys) != len(set(node_keys)):
            raise ValueError("Mission progress node keys must be unique")
        running_count = sum(
            item.status == FinancialMissionNodeStatus.RUNNING for item in self.updates
        )
        if running_count > 1:
            raise ValueError("a Financial Mission may have at most one running node")
        return self


class ArchiveFinancialMissionChatTerminal(_Contract):
    """Archive the original Chat terminal and its verified Mission resources."""

    command_id: str = Field(min_length=1, max_length=191)
    origin_session_id: str = Field(min_length=1)
    chat_run_id: str = Field(min_length=1)
    status: FinancialMissionChatTerminalStatus
    document_id: str | None = Field(default=None, min_length=1)
    graph_id: str | None = Field(default=None, min_length=1)
    artifact_ids: tuple[str, ...] = ()
    usage: dict[str, JsonValue] = Field(default_factory=dict)
    tokens_used: int = Field(default=0, ge=0)
    resources: tuple[FinancialMissionResourceInput, ...] = ()
    error: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def validate_terminal_payload(self) -> ArchiveFinancialMissionChatTerminal:
        if len(self.artifact_ids) != len(set(self.artifact_ids)):
            raise ValueError("artifact ids must be unique")
        resource_keys = [(item.kind, item.resource_key) for item in self.resources]
        if len(resource_keys) != len(set(resource_keys)):
            raise ValueError("Mission terminal resource keys must be unique")
        if self.status == FinancialMissionChatTerminalStatus.COMPLETED:
            if self.document_id is None or self.graph_id is None:
                raise ValueError(
                    "a completed Chat terminal requires document_id and graph_id"
                )
            if self.error is not None:
                raise ValueError("a completed Chat terminal cannot carry an error")
        else:
            if self.error is None:
                raise ValueError(
                    "a failed or cancelled Chat terminal requires an error"
                )
            if self.document_id is not None or self.graph_id is not None:
                raise ValueError(
                    "a failed or cancelled Chat terminal cannot publish a document"
                )
            if self.artifact_ids or self.resources:
                raise ValueError(
                    "a failed or cancelled Chat terminal cannot publish resources"
                )
        return self


class FinancialMission(_Contract):
    id: UUID
    user_id: str
    ledger_id: UUID
    origin_session_id: str | None
    objective: str
    acceptance_clauses: tuple[FinancialMissionAcceptanceClause, ...]
    outcome_evaluation_plan: FinancialMissionOutcomeEvaluationPlan
    status: FinancialMissionStatus
    active_ledger_revision: int | None
    token_budget: int | None
    tokens_used: int
    deadline_at: datetime | None
    version: int
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class FinancialMissionNode(_Contract):
    id: UUID
    mission_id: UUID
    user_id: str
    node_key: str
    kind: FinancialMissionNodeKind
    executor: str
    title: str
    instruction: str
    spec: dict[str, JsonValue]
    status: FinancialMissionNodeStatus
    position: int
    input_fingerprint: str
    executed_input_fingerprint: str | None
    executed_ledger_revision: int | None
    output_fingerprint: str | None
    last_error: dict[str, JsonValue] | None
    created_at: datetime
    updated_at: datetime


class FinancialMissionNodeProjection(FinancialMissionNode):
    effective_state: FinancialMissionNodeEffectiveState


class FinancialMissionEdge(_Contract):
    mission_id: UUID
    user_id: str
    prerequisite_node_id: UUID
    dependent_node_id: UUID
    created_at: datetime


class FinancialMissionResource(_Contract):
    id: UUID
    mission_id: UUID
    user_id: str
    node_id: UUID | None
    kind: FinancialMissionResourceKind
    resource_key: str
    payload: dict[str, JsonValue]
    content_hash: str
    created_version: int
    updated_version: int
    created_at: datetime
    updated_at: datetime


FinancialMissionNodeLike = FinancialMissionNodeDefinition | FinancialMissionNode


def _node_spec_keys(
    node: FinancialMissionNodeLike,
    key: str,
) -> tuple[str, ...]:
    raw = node.spec.get(key)
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise FinancialMissionInvariantError(
            f"Mission node {node.node_key!r} spec {key} must be an array"
        )
    values = tuple(str(item).strip() for item in raw)
    if any(not item for item in values) or len(values) != len(set(values)):
        raise FinancialMissionInvariantError(
            f"Mission node {node.node_key!r} spec {key} must contain unique "
            "non-empty strings"
        )
    return values


def validate_financial_mission_acceptance_bindings(
    clauses: tuple[FinancialMissionAcceptanceClause, ...]
    | list[FinancialMissionAcceptanceClause],
    nodes: tuple[FinancialMissionNodeLike, ...] | list[FinancialMissionNodeLike],
) -> dict[str, FinancialMissionNodeLike]:
    """Require one graph producer and a matching output key per acceptance clause."""

    producers: dict[str, FinancialMissionNodeLike] = {}
    for clause in clauses:
        bound_nodes: list[FinancialMissionNodeLike] = []
        for node in nodes:
            evidence_keys = _node_spec_keys(node, "produces_evidence_keys")
            deliverable_keys = _node_spec_keys(node, "produces_deliverable_keys")
            metric_keys = _node_spec_keys(node, "produces_metric_keys")
            scenario_ids = _node_spec_keys(node, "produces_scenario_ids")
            if clause.type == "required_evidence":
                declares_output = clause.evidence_key in evidence_keys
            elif clause.type == "required_deliverable":
                declares_output = clause.deliverable_key in deliverable_keys
            elif clause.type == "required_metric":
                declares_output = clause.metric_key in metric_keys and (
                    clause.scenario_id is None or clause.scenario_id in scenario_ids
                )
            else:
                declares_output = clause.scenario_id in scenario_ids and set(
                    clause.required_metrics
                ).issubset(metric_keys)
            if declares_output:
                bound_nodes.append(node)
        if len(bound_nodes) != 1:
            raise FinancialMissionInvariantError(
                f"Mission acceptance clause {clause.clause_id!r} must match "
                "exactly one node output contract"
            )
        producers[clause.clause_id] = bound_nodes[0]
    return producers


class FinancialMissionEvent(_Contract):
    global_seq: int
    mission_id: UUID
    user_id: str
    seq: int
    event_type: FinancialMissionEventType
    command_id: str
    command_hash: str
    payload: dict[str, JsonValue]
    created_at: datetime


class FinancialMissionSnapshot(_Contract):
    mission: FinancialMission
    nodes: tuple[FinancialMissionNode, ...] = ()
    edges: tuple[FinancialMissionEdge, ...] = ()
    resources: tuple[FinancialMissionResource, ...] = ()


class FinancialMissionProjection(_Contract):
    mission: FinancialMission
    nodes: tuple[FinancialMissionNodeProjection, ...] = ()
    edges: tuple[FinancialMissionEdge, ...] = ()
    resources: tuple[FinancialMissionResource, ...] = ()


class FinancialMissionCommit(_Contract):
    snapshot: FinancialMissionSnapshot
    event: FinancialMissionEvent
    already_applied: bool = False


class FinancialMissionAcceptanceEvaluation(_Contract):
    satisfied_clause_ids: tuple[str, ...]
    unsatisfied_clause_ids: tuple[str, ...]

    @property
    def satisfied(self) -> bool:
        return not self.unsatisfied_clause_ids


def canonical_payload_sha256(value: object) -> str:
    """Return one stable digest for a JSON-compatible command or resource."""

    normalized = normalize_json_input(value)
    encoded = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def command_payload_sha256(command: BaseModel | dict[str, object]) -> str:
    payload = (
        command.model_dump(mode="json") if isinstance(command, BaseModel) else command
    )
    return canonical_payload_sha256(payload)


def financial_mission_id_for_command(
    *,
    user_id: str,
    command_id: str,
    origin_session_id: str | None = None,
) -> UUID:
    """Derive the stable Mission id used at the idempotent create boundary."""

    normalized_user_id = user_id.strip()
    normalized_command_id = command_id.strip()
    if not normalized_user_id or not normalized_command_id:
        raise ValueError("user_id and command_id must be non-empty")
    return uuid5(
        FINANCIAL_MISSION_COMMAND_NAMESPACE,
        json.dumps(
            [normalized_user_id, origin_session_id, normalized_command_id],
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )


def topological_node_keys(
    node_keys: list[str] | tuple[str, ...],
    edges: set[tuple[str, str]] | tuple[tuple[str, str], ...],
) -> tuple[str, ...]:
    """Return a deterministic topological order or reject a cyclic graph."""

    order_index = {key: index for index, key in enumerate(node_keys)}
    incoming = dict.fromkeys(node_keys, 0)
    outgoing: dict[str, list[str]] = defaultdict(list)
    for prerequisite, dependent in edges:
        incoming[dependent] += 1
        outgoing[prerequisite].append(dependent)
    ready = deque(key for key in node_keys if incoming[key] == 0)
    result: list[str] = []
    while ready:
        key = ready.popleft()
        result.append(key)
        for dependent in sorted(outgoing[key], key=order_index.__getitem__):
            incoming[dependent] -= 1
            if incoming[dependent] == 0:
                ready.append(dependent)
    if len(result) != len(node_keys):
        raise ValueError("mission graph must be acyclic")
    return tuple(result)


def mission_semantic_fingerprint(mission: FinancialMission) -> str:
    return canonical_payload_sha256(
        {
            "objective": mission.objective,
            "acceptance_clauses": [
                item.model_dump(mode="json") for item in mission.acceptance_clauses
            ],
            "outcome_evaluation_plan": (
                mission.outcome_evaluation_plan.model_dump(mode="json")
            ),
        }
    )


def node_execution_is_current(
    node: FinancialMissionNode,
    *,
    ledger_revision: int | None,
) -> bool:
    """Report whether one succeeded node's recorded execution still holds.

    Two independent facts can retire an execution: the node's semantic identity
    changed (definition, mission objective, or an upstream proof), or the Ledger
    moved past the revision the node was computed against. Identity lives in
    ``input_fingerprint``; the Ledger position lives in
    ``executed_ledger_revision``. Keeping them separate is what lets a Ledger
    write mark work stale without erasing the fact that the work ran.
    """

    if node.executed_input_fingerprint != node.input_fingerprint:
        return False
    if ledger_revision is None:
        return True
    return (
        node.executed_ledger_revision is not None
        and node.executed_ledger_revision >= ledger_revision
    )


def derive_node_effective_states(
    nodes: tuple[FinancialMissionNode, ...] | list[FinancialMissionNode],
    edges: tuple[FinancialMissionEdge, ...] | list[FinancialMissionEdge],
    *,
    ledger_revision: int | None,
) -> dict[UUID, FinancialMissionNodeEffectiveState]:
    prerequisites: dict[UUID, list[UUID]] = defaultdict(list)
    for edge in edges:
        prerequisites[edge.dependent_node_id].append(edge.prerequisite_node_id)
    node_by_id = {node.id: node for node in nodes}
    states: dict[UUID, FinancialMissionNodeEffectiveState] = {}
    remaining = set(node_by_id)
    while remaining:
        progressed = False
        for node_id in tuple(remaining):
            node = node_by_id[node_id]
            dependency_ids = prerequisites.get(node_id, [])
            if any(item in remaining for item in dependency_ids):
                continue
            dependency_states = [states[item] for item in dependency_ids]
            if node.status == FinancialMissionNodeStatus.CANCELLED:
                state = FinancialMissionNodeEffectiveState.CANCELLED
            elif node.status == FinancialMissionNodeStatus.RUNNING:
                state = FinancialMissionNodeEffectiveState.RUNNING
            elif node.status == FinancialMissionNodeStatus.FAILED:
                state = FinancialMissionNodeEffectiveState.FAILED
            elif node.status == FinancialMissionNodeStatus.SUCCEEDED:
                state = (
                    FinancialMissionNodeEffectiveState.SUCCEEDED
                    if node_execution_is_current(node, ledger_revision=ledger_revision)
                    else FinancialMissionNodeEffectiveState.STALE
                )
            elif any(
                item
                in {
                    FinancialMissionNodeEffectiveState.FAILED,
                    FinancialMissionNodeEffectiveState.CANCELLED,
                    FinancialMissionNodeEffectiveState.BLOCKED,
                }
                for item in dependency_states
            ):
                state = FinancialMissionNodeEffectiveState.BLOCKED
            elif all(
                item == FinancialMissionNodeEffectiveState.SUCCEEDED
                for item in dependency_states
            ):
                state = FinancialMissionNodeEffectiveState.READY
            else:
                state = FinancialMissionNodeEffectiveState.PENDING
            states[node_id] = state
            remaining.remove(node_id)
            progressed = True
        if not progressed:
            raise ValueError("mission graph contains a cycle or dangling dependency")
    return states


def project_financial_mission(
    snapshot: FinancialMissionSnapshot,
) -> FinancialMissionProjection:
    states = derive_node_effective_states(
        snapshot.nodes,
        snapshot.edges,
        ledger_revision=snapshot.mission.active_ledger_revision,
    )
    return FinancialMissionProjection(
        mission=snapshot.mission,
        nodes=tuple(
            FinancialMissionNodeProjection(
                **node.model_dump(mode="python"),
                effective_state=states[node.id],
            )
            for node in snapshot.nodes
        ),
        edges=snapshot.edges,
        resources=snapshot.resources,
    )


__all__ = [name for name in globals() if name.startswith("FinancialMission")]
__all__ += [
    "ArchiveFinancialMissionChatTerminal",
    "CreateFinancialMission",
    "ReplaceFinancialMissionGraph",
    "RequiredDeliverableClause",
    "RequiredEvidenceClause",
    "RequiredMetricClause",
    "RequiredScenarioClause",
    "UpdateFinancialMissionDefinition",
    "UpdateFinancialMissionProgress",
    "canonical_payload_sha256",
    "command_payload_sha256",
    "derive_node_effective_states",
    "financial_mission_id_for_command",
    "mission_semantic_fingerprint",
    "node_execution_is_current",
    "project_financial_mission",
    "topological_node_keys",
    "validate_financial_mission_acceptance_bindings",
]
