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
    ToolResultContent,
    observations_to_evidence,
)
from vestry.attribution.user_evidence import (
    user_quantity_evidence,
    user_query_source_payload,
)

CurrentTurnSourceSnapshotSink = Callable[
    [ToolResultSnapshot],
    Awaitable[ToolResultProofPersistenceResult],
]


@dataclass(frozen=True, slots=True)
class CurrentTurnEvidenceSource:
    """One non-tool source with a payload that resolves every evidence locator."""

    call_id: str
    arguments: Mapping[str, Any]
    content: ToolResultContent
    drafts: tuple[EvidenceDraft, ...]


def current_turn_evidence_sources(
    *,
    query: str,
    reporting_currency: str | None,
    ledger_id: str | None,
    automation_trigger_evidence: tuple[EvidenceObservation, ...],
) -> tuple[CurrentTurnEvidenceSource, ...]:
    """Bind user and Automation sources to their payloads."""

    sources: list[CurrentTurnEvidenceSource] = []
    user_drafts = user_quantity_evidence(
        query,
        reporting_currency=reporting_currency,
        reporting_ledger_id=ledger_id,
    )
    if user_drafts:
        user_payload = user_query_source_payload(
            query, content_hash=user_drafts[0].metadata["source_content_hash"]
        )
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
                arguments={"source_revision": user_drafts[0].source_revision},
                content=ToolResultContent.capture("user_input", user_payload),
                drafts=tuple(scoped_user_drafts),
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
        content = ToolResultContent.capture("automation_trigger", payload)
        source_revision = f"sha256:{content.payload_hash}"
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
                arguments={"source_revision": source_revision},
                content=content,
                drafts=observations_to_evidence(
                    source_observations,
                    source_revision=source_revision,
                ),
            )
        )
    return tuple(_bind_source_payload(source) for source in sources)


def native_search_evidence_sources(
    rollout_items: tuple[dict[str, Any], ...], *, run_id: str
) -> tuple[CurrentTurnEvidenceSource, ...]:
    """Bind URLs from committed provider output to their original run and search."""
    searches = {}
    responses = set()
    reported_urls = set()
    for item in rollout_items:
        if (
            item.get("run_id") == run_id
            and item.get("type") == "web_search_call"
            and item["status"] == "completed"
        ):
            action = item["action"]
            searches[item["item_id"]] = (item.get("response_id"), action)
            if item.get("response_id"):
                responses.add(item["response_id"])
            reported_urls.update(
                (item.get("response_id"), source["url"])
                for source in action.get("sources", ())
            )

    if not searches:
        return ()

    # Some providers attach citations to the answer instead of the search action.
    for item in rollout_items:
        response_id = item.get("response_id")
        if (
            item.get("run_id") != run_id
            or item.get("type") != "message"
            or item.get("role") != "assistant"
            or response_id not in responses
        ):
            continue
        annotated = []
        for part in (item.get("provider_item") or {}).get("content", ()):
            if part.get("type") != "output_text":
                continue
            for annotation in part.get("annotations", ()):
                url = annotation.get("url")
                if (
                    annotation.get("type") == "url_citation"
                    and isinstance(url, str)
                    and url.startswith(("https://", "http://"))
                    and (response_id, url) not in reported_urls
                ):
                    annotated.append(
                        {"url": url, "title": annotation.get("title") or url}
                    )
                    reported_urls.add((response_id, url))
        if annotated:
            searches[f"citations:{response_id}:{item['item_id']}"] = (
                response_id,
                {"sources": annotated},
            )

    evidence = []
    for call_id, (response_id, action) in searches.items():
        content = ToolResultContent.capture("web_search", action)
        observations = []
        for index, source in enumerate(action.get("sources", ())):
            field = next(
                (name for name in ("snippet", "title") if source.get(name)), "url"
            )
            observations.append(
                EvidenceObservation(
                    source="web",
                    kind="observation",
                    label=source.get("title") or source["url"],
                    display_value=source[field],
                    url=source["url"],
                    locator=f"/sources/{index}/{field}",
                    scope=action.get("query"),
                    metadata={
                        "trust": "external_untrusted",
                        "source_title": source.get("title") or source["url"],
                        **{
                            key: source[key]
                            for key in ("source", "published_at")
                            if source.get(key)
                        },
                    },
                )
            )
        if observations:
            evidence.append(
                _bind_source_payload(
                    CurrentTurnEvidenceSource(
                        call_id=call_id,
                        arguments={"response_id": response_id},
                        content=content,
                        drafts=observations_to_evidence(
                            observations, source_revision=content.source_revision
                        ),
                    )
                )
            )
    return tuple(evidence)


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
        ToolResultSnapshot.from_content(
            interaction_id=attribution_run.run_id,
            user_id=user_id,
            session_id=attribution_run.session_id,
            run_id=attribution_run.run_id,
            call_id=source.call_id,
            arguments=source.arguments,
            content=source.content,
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
                tool_name=source.content.tool_name,
                drafts=source.drafts,
            )
    return tuple(persistence_results)


def _bind_source_payload(
    source: CurrentTurnEvidenceSource,
) -> CurrentTurnEvidenceSource:
    for draft in source.drafts:
        resolve_source_locator(source.content.payload, draft.locator)
    return CurrentTurnEvidenceSource(
        call_id=source.call_id,
        arguments=source.arguments,
        content=source.content,
        drafts=tuple(
            draft.model_copy(
                update={
                    "metadata": {
                        **draft.metadata,
                        "source_content_hash": source.content.payload_hash,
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
