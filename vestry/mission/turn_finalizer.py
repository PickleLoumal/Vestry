"""Finalize the accepted Financial Mission inside its owning Chat turn."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any
from uuid import UUID

from vestry.ledger.tenancy import ledger_owner_scope
from vestry.mission.contracts import (
    ArchiveFinancialMissionChatTerminal,
    FinancialMissionChatTerminalStatus,
    FinancialMissionConflictError,
    FinancialMissionInvariantError,
    FinancialMissionNodeStatus,
    FinancialMissionNotFoundError,
    FinancialMissionProjection,
    FinancialMissionResourceInput,
    FinancialMissionResourceKind,
    project_financial_mission,
)
from vestry.mission.service import FinancialMissionService
from vestry.runtime.contracts import (
    ProviderAttemptSummary,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunOutput,
    TokenUsage,
)

if TYPE_CHECKING:
    import asyncpg

    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import ChatTerminalCommitParticipant


def financial_mission_turn_command_id(chat_run_id: str) -> str:
    """Return the one idempotency identity owned by an original Chat run."""

    normalized = chat_run_id.strip()
    if not normalized:
        raise ValueError("chat_run_id must be non-empty")
    digest = hashlib.sha256(normalized.encode()).hexdigest()
    return f"financial-mission-turn-finalize:{digest}"


def _string_sequence(spec: Mapping[str, Any], key: str) -> tuple[str, ...]:
    raw = spec.get(key)
    if raw is None:
        return ()
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise FinancialMissionInvariantError(f"node spec {key} must be an array")
    values = tuple(str(item).strip() for item in raw)
    if any(not item for item in values) or len(values) != len(set(values)):
        raise FinancialMissionInvariantError(
            f"node spec {key} must contain unique non-empty strings"
        )
    return values


def _usage_payload(
    usage: TokenUsage | None,
    *,
    provider_model: str | None,
    provider_attempts: ProviderAttemptSummary,
    duration_ms: int | None = None,
) -> tuple[dict[str, Any], int]:
    token_usage = usage.model_dump(mode="json") if usage is not None else None
    tokens_used = usage.input_tokens + usage.output_tokens if usage is not None else 0
    return (
        {
            "token_usage": token_usage,
            "duration_ms": duration_ms,
            "provider_model": provider_model,
            "provider_attempts": provider_attempts.model_dump(mode="json"),
        },
        tokens_used,
    )


def _completed_resources(
    output: RunOutput,
    *,
    node_id: UUID | None,
    node_spec: Mapping[str, Any],
) -> tuple[FinancialMissionResourceInput, ...]:
    graph = output.attribution
    resources: dict[
        tuple[FinancialMissionResourceKind, str], FinancialMissionResourceInput
    ] = {}

    for evidence in graph.evidence:
        payload = {
            "graph_id": graph.graph_id,
            "evidence": evidence.model_dump(mode="json"),
            "declared_evidence_key": False,
        }
        resources[
            (FinancialMissionResourceKind.EVIDENCE_LINK, evidence.evidence_id)
        ] = FinancialMissionResourceInput(
            kind=FinancialMissionResourceKind.EVIDENCE_LINK,
            resource_key=evidence.evidence_id,
            payload=payload,
            node_id=node_id,
        )
        quantity = evidence.quantity
        if quantity is None or quantity.semantic_key is None:
            continue
        semantic_key = quantity.semantic_key
        scenario_id = semantic_key.scenario_id or quantity.scenario_id
        metric_key = semantic_key.metric_id
        resource_key = f"metric:{metric_key}:{scenario_id or 'base'}"
        resources[(FinancialMissionResourceKind.FINDING, resource_key)] = (
            FinancialMissionResourceInput(
                kind=FinancialMissionResourceKind.FINDING,
                resource_key=resource_key,
                payload={
                    "metric_key": metric_key,
                    "scenario_id": scenario_id,
                    "evidence_id": evidence.evidence_id,
                    "graph_id": graph.graph_id,
                    "quantity": quantity.model_dump(mode="json"),
                },
                node_id=node_id,
            )
        )

    declared_evidence = _string_sequence(node_spec, "produces_evidence_keys")
    locator_map = node_spec.get("evidence_key_locators", {})
    if not isinstance(locator_map, Mapping):
        raise FinancialMissionInvariantError(
            "node spec evidence_key_locators must be an object"
        )
    for resource_key in declared_evidence:
        configured = locator_map.get(resource_key, (resource_key,))
        if isinstance(configured, str):
            configured = (configured,)
        if not isinstance(configured, Sequence):
            raise FinancialMissionInvariantError(
                "each evidence_key_locators value must be an array"
            )
        locators = {str(item) for item in configured}
        matched = [
            item
            for item in graph.evidence
            if item.evidence_id in locators
            or item.locator in locators
            or item.metadata.get("resource_key") == resource_key
            or item.metadata.get("evidence_key") == resource_key
        ]
        if matched:
            resources[(FinancialMissionResourceKind.EVIDENCE_LINK, resource_key)] = (
                FinancialMissionResourceInput(
                    kind=FinancialMissionResourceKind.EVIDENCE_LINK,
                    resource_key=resource_key,
                    payload={
                        "graph_id": graph.graph_id,
                        "evidence_ids": [item.evidence_id for item in matched],
                        "locators": [item.locator for item in matched],
                        "declared_evidence_key": True,
                    },
                    node_id=node_id,
                )
            )

    artifact_ids = [item.artifact_id for item in output.artifacts]
    for artifact in output.artifacts:
        resources[(FinancialMissionResourceKind.ARTIFACT, artifact.artifact_id)] = (
            FinancialMissionResourceInput(
                kind=FinancialMissionResourceKind.ARTIFACT,
                resource_key=artifact.artifact_id,
                payload={
                    "artifact": artifact.model_dump(mode="json"),
                    "graph_id": graph.graph_id,
                },
                node_id=node_id,
            )
        )
    for resource_key in _string_sequence(
        node_spec,
        "produces_deliverable_keys",
    ):
        resources[(FinancialMissionResourceKind.DELIVERABLE, resource_key)] = (
            FinancialMissionResourceInput(
                kind=FinancialMissionResourceKind.DELIVERABLE,
                resource_key=resource_key,
                payload={
                    "document_id": output.document.document_id,
                    "document_digest": output.document.digest,
                    "graph_id": graph.graph_id,
                    "artifact_ids": artifact_ids,
                },
                node_id=node_id,
            )
        )
    return tuple(resources.values())


def _error_payload(error: RunError | Mapping[str, Any] | None) -> dict[str, Any] | None:
    if error is None:
        return None
    if isinstance(error, RunError):
        return error.model_dump(mode="json", exclude_none=True)
    return dict(error)


async def finalize_financial_mission_turn(
    service: FinancialMissionService,
    *,
    owner_user_id: str,
    mission_id: UUID,
    expected_version: int,
    origin_session_id: str,
    chat_run_id: str,
    status: FinancialMissionChatTerminalStatus,
    output: RunOutput | None = None,
    usage: TokenUsage | None = None,
    provider_model: str | None = None,
    provider_attempts: ProviderAttemptSummary | None = None,
    error: RunError | Mapping[str, Any] | None = None,
    connection: asyncpg.Connection | None = None,
) -> FinancialMissionProjection:
    """Archive one accepted Mission before the owning Chat turn terminates.

    The caller owns the live turn and awaits this function directly. There is
    no detached worker, post-commit projector, retry loop, or polling boundary.
    ``chat_run_id`` determines the command id, so replaying the same turn is an
    idempotent read of the already-applied Mission commit.
    """

    attempts = provider_attempts or ProviderAttemptSummary()
    with ledger_owner_scope(owner_user_id):
        projection = await service.get_mission(
            user_id=owner_user_id,
            mission_id=mission_id,
            connection=connection,
        )
        if projection is None:
            raise FinancialMissionNotFoundError(
                f"Financial Mission {mission_id} does not exist"
            )
        if projection.mission.user_id != owner_user_id:
            raise FinancialMissionConflictError(
                "accepted Mission does not belong to the current user"
            )
        if projection.mission.origin_session_id != origin_session_id:
            raise FinancialMissionConflictError(
                "accepted Mission does not belong to the current Chat session"
            )
        if projection.mission.version != expected_version:
            raise FinancialMissionConflictError(
                f"Mission version is {projection.mission.version}, "
                f"expected {expected_version}",
                current_version=projection.mission.version,
                expected_version=expected_version,
            )

        running_node = next(
            (
                node
                for node in projection.nodes
                if node.status == FinancialMissionNodeStatus.RUNNING
            ),
            None,
        )
        command_kwargs: dict[str, Any] = {
            "command_id": financial_mission_turn_command_id(chat_run_id),
            "origin_session_id": origin_session_id,
            "chat_run_id": chat_run_id,
            "status": status,
        }

        if status == FinancialMissionChatTerminalStatus.COMPLETED:
            if output is None:
                raise FinancialMissionInvariantError(
                    "a completed Mission turn requires the verified RunOutput"
                )
            if error is not None:
                raise FinancialMissionInvariantError(
                    "a completed Mission turn cannot carry an error"
                )
            usage_payload, tokens_used = _usage_payload(
                output.usage,
                provider_model=output.provider_model,
                provider_attempts=output.provider_attempts,
                duration_ms=output.duration_ms,
            )
            command = ArchiveFinancialMissionChatTerminal(
                **command_kwargs,
                document_id=output.document.document_id,
                graph_id=output.attribution.graph_id,
                artifact_ids=tuple(item.artifact_id for item in output.artifacts),
                usage=usage_payload,
                tokens_used=tokens_used,
                resources=_completed_resources(
                    output,
                    # The store binds resources under the Mission row lock.
                    node_id=None,
                    node_spec=running_node.spec if running_node is not None else {},
                ),
            )
        else:
            if output is not None:
                raise FinancialMissionInvariantError(
                    "a failed or cancelled Mission turn cannot publish RunOutput"
                )
            error_payload = _error_payload(error)
            if error_payload is None:
                raise FinancialMissionInvariantError(
                    "a failed or cancelled Mission turn requires an error"
                )
            usage_payload, tokens_used = _usage_payload(
                usage,
                provider_model=provider_model,
                provider_attempts=attempts,
            )
            command = ArchiveFinancialMissionChatTerminal(
                **command_kwargs,
                usage=usage_payload,
                tokens_used=tokens_used,
                error=error_payload,
            )

        commit = await service.archive_chat_terminal(
            user_id=owner_user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command=command,
            connection=connection,
        )
        return project_financial_mission(commit.snapshot)


def build_financial_mission_terminal_participant(
    *,
    service: FinancialMissionService,
    event_store: ChatRunEventStore,
) -> ChatTerminalCommitParticipant:
    """Join an accepted Mission to its owning Chat terminal transaction."""

    async def _participant(
        connection: asyncpg.Connection,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
    ) -> dict[str, Any] | None:
        update = await event_store.latest_financial_mission_update_on_connection(
            connection,
            run_id=turn_id,
            session_id=thread_id,
            user_id=user_id,
        )
        if update is None:
            return None
        raw_projection = update.event.get("mission")
        if not isinstance(raw_projection, Mapping):
            raise FinancialMissionInvariantError(
                "accepted Financial Mission event has no Mission projection"
            )
        accepted = FinancialMissionProjection.model_validate(raw_projection)

        if isinstance(terminal, RunCompletedEvent):
            final = await finalize_financial_mission_turn(
                service,
                owner_user_id=user_id,
                mission_id=accepted.mission.id,
                expected_version=accepted.mission.version,
                origin_session_id=thread_id,
                chat_run_id=turn_id,
                status=FinancialMissionChatTerminalStatus.COMPLETED,
                output=terminal.output,
                connection=connection,
            )
        elif isinstance(terminal, RunFailedEvent):
            final = await finalize_financial_mission_turn(
                service,
                owner_user_id=user_id,
                mission_id=accepted.mission.id,
                expected_version=accepted.mission.version,
                origin_session_id=thread_id,
                chat_run_id=turn_id,
                status=FinancialMissionChatTerminalStatus.FAILED,
                usage=terminal.usage,
                provider_model=terminal.provider_model,
                provider_attempts=terminal.provider_attempts,
                error=terminal.error,
                connection=connection,
            )
        else:
            final = await finalize_financial_mission_turn(
                service,
                owner_user_id=user_id,
                mission_id=accepted.mission.id,
                expected_version=accepted.mission.version,
                origin_session_id=thread_id,
                chat_run_id=turn_id,
                status=FinancialMissionChatTerminalStatus.CANCELLED,
                usage=terminal.usage,
                provider_model=terminal.provider_model,
                provider_attempts=terminal.provider_attempts,
                error=RunError(
                    code="RUN_INTERRUPTED",
                    message="Chat turn was interrupted",
                    details={"reason": terminal.reason},
                ),
                connection=connection,
            )
        return final.model_dump(mode="json")

    return _participant


__all__ = [
    "build_financial_mission_terminal_participant",
    "finalize_financial_mission_turn",
    "financial_mission_turn_command_id",
]
