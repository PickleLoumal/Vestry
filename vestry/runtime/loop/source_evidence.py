"""Durable generation sources for non-tool evidence in the current turn."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_locator import resolve_source_locator
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultSnapshot,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
    source_revision_for_tool_result,
    tool_result_payload_hash,
)
from vestry.attribution.user_evidence import (
    text_quantity_evidence,
    text_quantity_source_payload,
    user_quantity_evidence,
    user_query_source_payload,
)
from vestry.runtime.retrieval.types import RetrievalState

CurrentTurnSourceSnapshotSink = Callable[
    [ToolResultSnapshot],
    Awaitable[ToolResultProofPersistenceResult],
]


@dataclass(frozen=True, slots=True)
class CurrentTurnEvidenceSource:
    """One non-tool source with a payload that resolves every evidence locator."""

    call_id: str
    tool_name: str
    arguments: Mapping[str, Any]
    payload: Mapping[str, Any]
    drafts: tuple[EvidenceDraft, ...]


def current_turn_evidence_sources(
    *,
    query: str,
    reporting_currency: str | None,
    ledger_id: str | None,
    retrieval_state: RetrievalState | None,
    automation_trigger_evidence: tuple[EvidenceObservation, ...],
) -> tuple[CurrentTurnEvidenceSource, ...]:
    """Build user, Dream-profile, and Automation sources through one contract."""

    sources: list[CurrentTurnEvidenceSource] = []
    user_drafts = user_quantity_evidence(
        query,
        reporting_currency=reporting_currency,
        reporting_ledger_id=ledger_id,
    )
    if user_drafts:
        user_payload = user_query_source_payload(query)
        scope_records: dict[str, dict[str, object]] = {}
        scoped_user_drafts: list[EvidenceDraft] = []
        for draft in user_drafts:
            scope_payload = draft.metadata.get("scope_payload")
            scope_fingerprint = draft.metadata.get("scope_fingerprint")
            if not isinstance(scope_payload, Mapping) or not isinstance(
                scope_fingerprint, str
            ):
                scoped_user_drafts.append(draft)
                continue
            slice_key = draft.locator.rsplit("/", maxsplit=1)[-1]
            scope_records[slice_key] = {
                "scope_payload": dict(scope_payload),
                "scope_fingerprint": scope_fingerprint,
            }
            scoped_user_drafts.append(
                draft.model_copy(
                    update={
                        "metadata": {
                            **draft.metadata,
                            "source_scope_locator": f"/user-query/scopes/{slice_key}",
                        }
                    }
                )
            )
        if scope_records:
            query_container = dict(user_payload["user-query"])
            query_container["scopes"] = scope_records
            user_payload["user-query"] = query_container
        sources.append(
            CurrentTurnEvidenceSource(
                call_id="user-query",
                tool_name="user_input",
                arguments={"source_revision": user_drafts[0].source_revision},
                payload=user_payload,
                drafts=tuple(scoped_user_drafts),
            )
        )

    if retrieval_state is not None:
        for item in retrieval_state.selected_context.items:
            if item.source != "memory" or item.item_kind != "dream_financial_profile":
                continue
            content = item.content or item.snippet or ""
            if not content.strip():
                continue
            locator_prefix = f"/retrieval/{item.provenance_id}/bytes"
            drafts = text_quantity_evidence(
                content,
                input_kind="dream_financial_profile",
                source_title=item.title,
                locator_prefix=locator_prefix,
            )
            if not drafts:
                continue
            sources.append(
                CurrentTurnEvidenceSource(
                    call_id=item.provenance_id,
                    tool_name="dream_profile_context",
                    arguments={
                        "provenance_id": item.provenance_id,
                        "source_revision": drafts[0].source_revision,
                    },
                    payload=text_quantity_source_payload(
                        content,
                        kind="dream_financial_profile",
                        container_path=("retrieval", item.provenance_id),
                        container_metadata={"title": item.title},
                    ),
                    drafts=drafts,
                )
            )

    if automation_trigger_evidence:
        payload = {
            "schema_version": 1,
            "kind": "automation_trigger",
            "observations": [
                observation.model_dump(mode="json")
                for observation in automation_trigger_evidence
            ],
        }
        source_revision = source_revision_for_tool_result(
            tool_name="automation_trigger",
            payload=payload,
        )
        source_observations = tuple(
            observation.model_copy(
                update={
                    "locator": _automation_observation_locator(observation, index),
                    "metadata": {
                        **dict(observation.metadata or {}),
                        "upstream_locator": observation.locator,
                        **(
                            {
                                "source_scope_locator": (
                                    f"/observations/{index}/metadata"
                                )
                            }
                            if isinstance(
                                (observation.metadata or {}).get("scope_payload"),
                                Mapping,
                            )
                            else {}
                        ),
                    },
                }
            )
            for index, observation in enumerate(automation_trigger_evidence)
        )
        sources.append(
            CurrentTurnEvidenceSource(
                call_id="automation-trigger",
                tool_name="automation_trigger",
                arguments={"source_revision": source_revision},
                payload=payload,
                drafts=observations_to_evidence(
                    source_observations,
                    source_revision=source_revision,
                ),
            )
        )
    return tuple(_bind_source_payload(source) for source in sources)


async def persist_and_ingest_current_turn_evidence(
    *,
    attribution_run: AttributionRun,
    user_id: str,
    ledger_id: str | None,
    sources: tuple[CurrentTurnEvidenceSource, ...],
    snapshot_sink: CurrentTurnSourceSnapshotSink,
) -> tuple[ToolResultProofPersistenceResult, ...]:
    """Persist every source proof, then materialize all current-turn evidence."""

    snapshots = tuple(
        ToolResultSnapshot.capture(
            interaction_id=attribution_run.run_id,
            user_id=user_id,
            session_id=attribution_run.session_id,
            run_id=attribution_run.run_id,
            call_id=source.call_id,
            tool_name=source.tool_name,
            arguments=source.arguments,
            payload=source.payload,
            ledger_id=ledger_id,
        )
        for source in sources
    )
    persistence_results = await asyncio.gather(
        *(snapshot_sink(snapshot) for snapshot in snapshots)
    )
    with attribution_run.transaction():
        for source in sources:
            attribution_run.ingest_tool_result(
                call_id=source.call_id,
                tool_name=source.tool_name,
                drafts=source.drafts,
            )
    return tuple(persistence_results)


def _bind_source_payload(
    source: CurrentTurnEvidenceSource,
) -> CurrentTurnEvidenceSource:
    for draft in source.drafts:
        resolve_source_locator(source.payload, draft.locator)
    payload_hash = tool_result_payload_hash(
        tool_name=source.tool_name,
        payload=source.payload,
    )
    return CurrentTurnEvidenceSource(
        call_id=source.call_id,
        tool_name=source.tool_name,
        arguments=source.arguments,
        payload=source.payload,
        drafts=tuple(
            draft.model_copy(
                update={
                    "metadata": {
                        **draft.metadata,
                        "source_content_hash": payload_hash,
                        "source_canonicalization_version": "tool-result-json-v1",
                    }
                }
            )
            for draft in source.drafts
        ),
    )


def _automation_observation_locator(
    observation: EvidenceObservation,
    index: int,
) -> str:
    if observation.numeric_value is not None:
        field = "numeric_value"
    elif observation.literal is not None:
        field = "literal/lexical_value"
    else:
        field = "display_value"
    return f"/observations/{index}/{field}"


__all__ = [
    "CurrentTurnEvidenceSource",
    "current_turn_evidence_sources",
    "persist_and_ingest_current_turn_evidence",
]
