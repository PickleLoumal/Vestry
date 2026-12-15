"""Durable generation sources for non-tool evidence in the current turn."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote

from vestry.attribution.anchors import citation_anchor, result_anchor
from vestry.attribution.contracts import EvidenceDraft, EvidenceItem
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.references import (
    UNBOUND_REFERENCE_RE,
    model_evidence_cell,
    model_references_in,
)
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
from vestry.attribution.verification import (
    check_citation_draft,
    is_local_citation_defect,
)
from vestry.attribution.web_sources import WEB_REFERENCE_MARKER, WebSourceIndex
from vestry.runtime.loop.assistant_text import MarkdownFieldDecoder, decode_answer_json
from vestry.runtime.loop_state import CitationRevision, QuantityBinding
from vestry.vql.coordinates import result_reference
from vestry.vql.publication import publication_draft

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


async def capture_image_citation(
    view: Mapping[str, Any],
    *,
    run: AttributionRun,
    user_id: str,
    ledger_id: str | None,
    snapshot_sink: CurrentTurnSourceSnapshotSink,
    publish: Callable[[str, ToolResultProofPersistenceResult], None],
) -> str:
    """Cite the immutable, session-owned image resolved for this provider request."""
    source_id = view["sourceId"]
    digest = view["sha256"]
    identity = f"image:{run.session_id}:{source_id}:{digest}"
    evidence_id = run.evidence_id_for_source(identity)
    if evidence_id is None:
        file_id = source_id.removeprefix("attachment:")
        name = view.get("name") or f"Image.{view['mediaType'].split('/')[-1]}"
        file = {
            "id": file_id,
            "name": name,
            "sourceId": source_id,
            "sha256": digest,
            "byteLength": view["byteLength"],
            "mediaType": view["mediaType"],
            "relativePath": view.get("relativePath") or name,
            "contentHref": f"/agents/sessions/{quote(run.session_id, safe='')}/attachments/{quote(file_id, safe='')}/content",
        }
        source = _bind_source_payload(
            CurrentTurnEvidenceSource(
                call_id=f"image:{source_id}",
                arguments={"sourceId": source_id},
                content=ToolResultContent.capture("image_input", {"image": file}),
                drafts=(
                    EvidenceDraft(
                        source="document",
                        kind="observation",
                        label=name,
                        display_value=name,
                        source_revision=digest,
                        locator="/image/name",
                        metadata={
                            "source_identity": identity,
                            "source_title": name,
                            "image_attachment": file,
                        },
                    ),
                ),
            )
        )
        (proof,) = await persist_and_ingest_current_turn_evidence(
            attribution_run=run,
            user_id=user_id,
            ledger_id=ledger_id,
            sources=(source,),
            snapshot_sink=snapshot_sink,
        )
        publish(source.call_id, proof)
        evidence_id = run.evidence_id_for_source(identity)
    return citation_anchor((run.handle_for_id(evidence_id).model_reference,))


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


def _markdown_offsets(raw: str, markdown: str, positions: set[int]) -> dict[int, int]:
    if raw.strip() == markdown.strip():
        shift = len(raw) - len(raw.lstrip()) - (len(markdown) - len(markdown.lstrip()))
        return {p: p - shift for p in positions if 0 <= p - shift <= len(markdown)}
    # Structured provider output uses offsets in the JSON string, including escapes.
    try:
        parsed = decode_answer_json(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict) or parsed.get("markdown") != markdown:
        return {}
    decoder = MarkdownFieldDecoder()
    offsets: dict[int, int] = {}
    previous = decoded_length = 0
    for position in sorted(p for p in positions if 0 <= p <= len(raw)):
        decoded_length += len(decoder.push(raw[previous:position]))
        previous = position
        if (
            decoder.in_string
            and decoder.string_kind == "markdown"
            and not decoder.escape
            and decoder.unicode_digits is None
            and decoder.high_surrogate is None
            and not decoder.invalid
        ):
            offsets[position] = decoded_length
    return offsets


def bind_native_web_citations(
    markdown: str,
    *,
    identity: Mapping[str, Any],
    evidence: tuple[EvidenceItem, ...],
    run_id: str,
) -> str:
    """Use only the selected assistant item's annotations and its admitted sources."""
    message = identity.get("provider_item") or {}
    if not identity.get("response_id") or message.get("id") != identity.get("item_id"):
        return markdown
    parts = [p for p in message.get("content", ()) if p.get("type") == "output_text"]
    ranges = []
    offset = 0
    for part in parts:
        text = part.get("text", "")
        for annotation in part.get("annotations") or ():
            start, end = annotation.get("start_index"), annotation.get("end_index")
            if (
                annotation.get("type") == "url_citation"
                and type(start) is int
                and type(end) is int
                and 0 <= start < end <= len(text)
                and isinstance(annotation.get("url"), str)
            ):
                ranges.append((offset + start, offset + end, annotation["url"]))
        offset += len(text)
    if not ranges:
        return markdown
    current_web = tuple(
        item
        for item in evidence
        if item.origin_run_id == run_id and item.source == "web"
    )
    run_index = WebSourceIndex(current_web)
    response_index = WebSourceIndex(
        item
        for item in current_web
        if item.metadata.get("web_response_id") == identity["response_id"]
    )
    offsets = _markdown_offsets(
        "".join(p.get("text", "") for p in parts),
        markdown,
        {n for start, end, _ in ranges for n in (start, end)},
    )
    # Keep the claim text. Replace provider-generated citation glyphs at their
    # exact positions; several sources at one occurrence share one citation.
    edits: dict[int, tuple[int, list[str]]] = {}
    for start, end, url in ranges:
        # A continuation may cite a page from an earlier search in the same turn.
        # Prefer an unambiguous passage, then disambiguate using this response.
        ref = run_index.resolve(url) or response_index.resolve(url)
        if ref is None or start not in offsets or end not in offsets:
            continue
        left, right = offsets[start], offsets[end]
        selected = markdown[left:right]
        placeholder = WEB_REFERENCE_MARKER.fullmatch(selected) or re.fullmatch(
            r"\[\[?\d+\]?\]\(" + re.escape(url) + r"\)", selected
        )
        cut, refs = edits.setdefault(right, (left if placeholder else right, []))
        edits[right] = (min(cut, left if placeholder else right), refs)
        if ref not in refs:
            refs.append(ref)
    pieces = []
    cursor = 0
    for end, (start, refs) in sorted(edits.items()):
        pieces.extend(
            (markdown[cursor : max(cursor, start)], citation_anchor(tuple(refs)))
        )
        cursor = end
    return "".join((*pieces, markdown[cursor:]))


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
                        "web_response_id": response_id,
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


@dataclass(frozen=True, slots=True)
class DraftReview:
    markdown: str
    action: Literal["finalize", "continue", "revise", "select_result"] = "finalize"
    feedback: str = ""
    revision: CitationRevision | None = None


def _quantity_bindings(revision, items, run):
    """Offer a reference-only edit for an exact, unique label/value declaration.

    A bare number in explanatory prose does not identify a receipt. Neither does
    a partial field name, a rounded display collision, or a repeated observation.
    """
    candidates = {}
    for item in items:
        if (quantity := item.quantity) and not quantity.per_unit and item.label.strip():
            key = (
                item.label.strip(),
                quantity.decimal_value,
                normalize_visible_unit(quantity.canonical_unit),
            )
            candidates.setdefault(key, []).append(item)
    bindings = {}
    for name, claim in revision.claims.items():
        values = parse_visible_quantities(claim)
        if len(values) != 1:
            continue
        value = values[0]
        if claim[value.end :].strip() not in {"", "。", "."}:
            continue
        prefix = claim[: value.start].strip()
        # Only the complete field, with an optional assignment delimiter, is eligible.
        labels = {prefix}
        for delimiter in (":", "\uff1a", "=", "为", "為", " is"):
            if prefix.endswith(delimiter):
                labels.add(prefix[: -len(delimiter)].strip())
        matches = [
            item
            for label in labels
            for item in candidates.get(
                (label, value.decimal_value, normalize_visible_unit(value.unit)), ()
            )
        ]
        if len(matches) == 1:
            bindings[name] = QuantityBinding(
                reference=run.handle_for_id(matches[0].evidence_id).model_reference,
                start=value.start,
                end=value.end,
            )
    return bindings


@dataclass
class TurnEvidenceReview:
    """Admit native receipts before local tools and review the selected draft."""

    run: AttributionRun
    user_id: str | None
    ledger_id: str | None
    snapshot_sink: CurrentTurnSourceSnapshotSink
    start_checking: Callable[[], None] | None = None

    request_evidence_offset: int = 0

    def selected_answer(self, fields: tuple[str, ...]) -> str:
        """Check the explicit receipt against this request's immutable roots."""
        if not fields or len(set(fields)) != len(fields):
            return ""
        index = self.run.reference_index()
        calls = set()
        for ref in fields:
            root = index.result_roots.get(ref.partition("#")[0])
            manifest = root.metadata.get("vql_result") if root else None
            if (
                not manifest
                or root.origin_run_id != self.run.run_id
                or root.tool_name != "vql"
                or index.handle_by_evidence_id[root.evidence_id].ordinal
                <= self.request_evidence_offset
            ):
                return ""
            calls.add(root.origin_call_id)
        if len(calls) != 1:
            return ""
        markdown = publication_draft(fields, index)
        if not markdown:
            return ""
        if check_citation_draft(markdown, self.run.freeze())["status"] == "passed":
            return markdown
        return ""

    async def admit(self, items: tuple[dict[str, Any], ...]) -> None:
        sources = native_search_evidence_sources(items, run_id=self.run.run_id)
        if not sources:
            return
        known = {
            i.origin_call_id
            for i in self.run.evidence_since(0)
            if i.origin_run_id == self.run.run_id and i.source == "web"
        }
        fresh = tuple(s for s in sources if s.call_id not in known)
        if not fresh:
            return
        if not self.user_id:
            raise ValueError("Web evidence requires an authenticated proof owner")
        await persist_and_ingest_current_turn_evidence(
            attribution_run=self.run,
            user_id=self.user_id,
            ledger_id=self.ledger_id,
            sources=fresh,
            snapshot_sink=self.snapshot_sink,
        )

    async def review(
        self,
        draft: str,
        identity: Mapping[str, Any],
        *,
        allow_revision: bool,
        visible_evidence_ids: Collection[str] = (),
    ) -> DraftReview:
        visible = [
            item
            for item in self.run.evidence_since(0)
            if item.origin_run_id == self.run.run_id
            or item.evidence_id in visible_evidence_ids
        ]
        web = [item for item in visible if item.source == "web"]
        markdown = (
            bind_native_web_citations(
                draft, identity=identity, run_id=self.run.run_id, evidence=web
            )
            if web
            else draft
        )
        if not allow_revision:
            return DraftReview(markdown)
        cited_refs = model_references_in(markdown)
        if not (
            any(item.source != "user" for item in visible)
            or cited_refs
            or "|" in markdown
            or UNBOUND_REFERENCE_RE.search(markdown)
            or WEB_REFERENCE_MARKER.search(markdown)
        ):
            return DraftReview(markdown)
        # An unbound web draft can return to research with its tools. Resolve
        # that decision before entering the answer-only review phase.
        checking_started = False
        if (not web or cited_refs) and self.start_checking:
            self.start_checking()
            checking_started = True
        report = await asyncio.to_thread(
            check_citation_draft,
            markdown,
            self.run.freeze(),
        )
        for issue in report["issues"]:
            if issue["code"] == "LEDGER_TABLE_REQUIRES_RESULT":
                choices = [
                    {
                        "name": item.label,
                        "table_token": result_anchor(
                            result_reference(manifest["presentation_id"])
                        ),
                        "columns": manifest.get("default_columns")
                        or list(manifest["columns"]),
                        "availability": manifest.get("availability"),
                        "coverage": manifest.get("coverage"),
                    }
                    for item in reversed(visible)
                    if isinstance(manifest := item.metadata.get("vql_result"), dict)
                ]
                detail = issue["detail"]
                if choices:
                    detail += "\nAvailable tables: " + json.dumps(
                        choices[:8], ensure_ascii=False
                    )
                return DraftReview(markdown, "select_result", detail)
        defects = [
            issue for issue in report["issues"] if is_local_citation_defect(issue)
        ]
        grounded = report["checked_citation_groups"] or report["checked_values"]
        if (
            not defects
            and not grounded
            and "UNBOUND_WEB_RESEARCH" in report["issue_counts"]
        ):
            return DraftReview(
                markdown,
                "continue",
                "No claim is linked to the retrieved pages. Use relevant evidence or explain what remains unknown.",
            )
        if not checking_started and self.start_checking:
            self.start_checking()
        if not defects or not report["edit_ranges"]:
            return DraftReview(markdown)

        # Receipts from the latest action precede earlier lookups. Keep the
        # producer's field and call identity even when several values coincide.
        current = [
            item
            for item in reversed(visible)
            if item.source != "web" and "vql_result" not in item.metadata
        ]
        # Retain the existing draft's value bindings ahead of unrelated ledger
        # rows, even if a later tool queried a different account.
        affected_text = " ".join(issue["claim"] or issue["detail"] for issue in defects)
        amounts = {q.decimal_value for q in parse_visible_quantities(affected_text)}
        affected_casefolded = affected_text.casefold()
        current.sort(
            key=lambda item: (
                self.run.handle_for_id(item.evidence_id).model_reference
                not in cited_refs,
                not (
                    not item.quantity
                    and item.display_value
                    and item.display_value.casefold() in affected_casefolded
                ),
                not (item.quantity and item.quantity.decimal_value in amounts),
                item.origin_run_id != self.run.run_id,
            )
        )
        pages = sorted(
            (item for item in web if isinstance(item.metadata.get("url"), str)),
            key=lambda item: (
                item.metadata.get("url", "") not in affected_text,
                item.metadata.get("url", "") not in markdown,
                item.locator.endswith(("/url", "/title")),
                item.origin_run_id != self.run.run_id,
            ),
        )

        def bounded_cells(items, budget):
            cells = []
            for item in items:
                reference = self.run.handle_for_id(item.evidence_id).model_reference
                cell = model_evidence_cell(
                    reference,
                    item.model_dump(mode="json"),
                )
                cell.update(
                    tool=item.tool_name, field=item.locator, call=item.origin_call_id
                )
                # Keep the source selectable even when the excerpt exceeds the
                # repair budget. Exact typed value tokens stay intact.
                if "citation_marker" in cell and len(cell["value"]) > 1200:
                    cell["value"] = cell["value"][:1200]
                    cell["truncated"] = True
                size = len(json.dumps(cell, ensure_ascii=False))
                if size <= budget:
                    cells.append(cell)
                    budget -= size
                if budget < 64:
                    break
            return cells

        # A mixed-source answer needs space for both the ledger and web evidence.
        budget = 6000 if current and pages else 12000
        revision = CitationRevision(draft=markdown, ranges=report["edit_ranges"])
        bindings = _quantity_bindings(revision, current, self.run)
        revision = revision.model_copy(update={"bindings": bindings})
        feedback = {
            "claims": revision.claims,
            "binding_only": {key: slot.reference for key, slot in bindings.items()},
            "issues": defects,
            "evidence": bounded_cells(current, budget) + bounded_cells(pages, budget),
        }
        return DraftReview(
            markdown, "revise", json.dumps(feedback, ensure_ascii=False), revision
        )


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
