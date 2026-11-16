"""Run upstream json-render composition, evaluated by Vestry's native Jev client."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.canonical_json import canonical_json_bytes
from vestry.genui.contracts import MIME, ChartDataset, GenUiDocument, UiSpec
from vestry.genui.datasets import chart_candidates
from vestry.infrastructure.clients.typesafe import ChoiceQuestion, TypeSafeClient
from vestry.runtime.contracts import ArtifactPayload, InlineArtifactContent
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.resolver import resolve
from vestry.runtime.native import bundled_node_bin


def _recipes(
    datasets: dict[str, ChartDataset], snapshot: AttributionRunSnapshot
) -> list[dict[str, Any]]:
    recipes = [
        {
            "id": "stack",
            "description": ("Vertical single-column layout"),
            "maxUses": 32,
            "element": {"type": "Stack", "props": {}},
        },
        *(
            {
                "id": f"grid{columns}",
                "description": f"{columns} columns side by side",
                "maxUses": 32,
                "element": {"type": "Grid", "props": {"columns": columns}},
            }
            for columns in (2, 3)
        ),
    ]
    evidence = {item.evidence_id: item for item in snapshot.evidence}
    for key, dataset in datasets.items():
        items = [evidence[p.evidence_id] for p in dataset.points]
        # Mutually exclusive representations of the same source records (e.g.
        # amount/share) use upstream's resource contract, not post-hoc deduping.
        records = sorted(
            (
                str(
                    item.metadata.get("scope_fingerprint")
                    or (item.origin_run_id + ":" + item.origin_call_id)
                ),
                str(
                    item.metadata.get("source_record_key")
                    or item.metadata.get("category_id")
                    or item.metadata.get("category_path")
                    or item.quantity.entity_scope
                ),
            )
            for item in items
        )
        resource = hashlib.sha256(
            canonical_json_bytes([dataset.axis, records])
        ).hexdigest()
        recipes.append(
            {
                "id": key,
                "root": False,
                "resource": resource,
                "description": (
                    f"{'LineChart' if dataset.axis == 'time' else 'PieChart'}: "
                    f"{dataset.title}; {dataset.unit}; "
                )
                + json.dumps(
                    [{"label": p.label, "value": p.value} for p in dataset.points],
                    ensure_ascii=False,
                ),
                "element": {
                    "type": "LineChart" if dataset.axis == "time" else "PieChart",
                    "props": {"datasetId": key},
                },
            }
        )
    return recipes


def _describe_view(spec: UiSpec, recipes: list[dict[str, Any]]) -> dict[str, Any]:
    """Expose the existing hierarchy with the same catalog meanings as new charts."""
    descriptions = {
        canonical_json_bytes(recipe["element"]): recipe["description"]
        for recipe in recipes
    }

    def visit(key: str) -> dict[str, Any]:
        element = spec.elements[key]
        return {
            "type": element.type,
            "content": descriptions[
                canonical_json_bytes({"type": element.type, "props": element.props})
            ],
            "children": [visit(child) for child in element.children],
        }

    return visit(spec.root)


async def compose_events(
    options: dict[str, Any], *, client: TypeSafeClient | None = None
) -> AsyncIterator[dict[str, Any]]:
    """Newline IPC transports upstream questions; Python owns credentials/cancel."""
    module = Path(__file__).resolve()
    worker = module.with_name("worker.cjs")
    if not worker.exists():
        worker = module.parents[2] / "frontend/scripts/genui-worker.mjs"
    node_bin = bundled_node_bin()
    node = str(node_bin / "node") if node_bin else shutil.which("node")
    if node is None:
        raise RuntimeError("GenUI requires Node.js")
    process = await asyncio.create_subprocess_exec(
        node,
        str(worker),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=8 * 1024 * 1024,
    )
    assert (
        process.stdin is not None
        and process.stdout is not None
        and process.stderr is not None
    )

    async def send(value: object) -> None:
        process.stdin.write(canonical_json_bytes(value) + b"\n")
        await process.stdin.drain()

    evaluator = client or TypeSafeClient(timeout=30)
    try:
        await send(options)
        while line := await process.stdout.readline():
            message = json.loads(line)
            if message["type"] == "evaluate":
                result = await evaluator.evaluate(
                    model=resolve(ModelSlot.GENUI).model,
                    state=message["state"],
                    questions={
                        k: ChoiceQuestion.model_validate(v)
                        for k, v in message["questions"].items()
                    },
                    scenario="genui",
                )
                await send(
                    {
                        "answers": {
                            k: {"choice": v.choice, "confidence": v.confidence}
                            for k, v in result.answers.items()
                        },
                        "usage": {"inputTokens": result.usage.input_tokens},
                    }
                )
            elif message["type"] == "event":
                yield message["event"]
            else:
                raise RuntimeError(
                    f"GenUI composition failed: {message.get('message')}"
                )
        if await process.wait():
            raise RuntimeError("GenUI worker exited before completion")
    finally:
        if process.returncode is None:
            process.kill()
        await process.wait()


def _artifact(
    document: GenUiDocument, snapshot: AttributionRunSnapshot
) -> ArtifactPayload:
    data = document.model_dump(mode="json")
    encoded = canonical_json_bytes(data)
    digest = hashlib.sha256(encoded).hexdigest()
    spans = {
        span
        for item in snapshot.evidence
        if item.evidence_id in document.evidence_ids
        for span in item.source_span_ids
    }
    sources = {
        span.source_id for span in snapshot.evidence_spans if span.span_id in spans
    }
    return ArtifactPayload(
        schema_version=2,
        artifact_id=f"artifact_{digest}",
        kind="chart",
        name="Charts",
        mime=MIME,
        sha256=digest,
        byte_length=len(encoded),
        content=InlineArtifactContent(data=data),
        source_ids=tuple(sorted(sources)),
        evidence_ids=tuple(sorted(document.evidence_ids)),
        derivation_ids=(),
    )


async def compose_answer(
    *,
    request: str,
    answer: str,
    as_of: str,
    snapshot: AttributionRunSnapshot,
    previous_artifact: ArtifactPayload | None = None,
) -> AsyncIterator[ArtifactPayload]:
    if not resolve(ModelSlot.GENUI).enabled:
        return
    previous = (
        GenUiDocument.model_validate(thaw_json_value(previous_artifact.content.data))
        if previous_artifact
        else None
    )
    # Reuse the canonical evidence corpus for additions/restores as well as
    # the exact bindings in the previous view. No second chart-history store.
    has_new_evidence = any(
        e.origin_run_id == snapshot.run_id for e in snapshot.evidence
    )
    datasets = chart_candidates(snapshot)
    if previous:
        datasets = {**previous.datasets, **datasets}
    if not datasets:
        return
    recipes = _recipes(datasets, snapshot)
    options: dict[str, Any] = {
        "prompt": request,
        # Select the desired complete view, then place the selected elements.
        # Greedy replace/move edits required Jev to plan through temporarily
        # incorrect trees and oscillated on nested layouts in the live ablation.
        # This is upstream's batch composer, not a second editing algorithm.
        "strategy": "batch",
        "context": {
            "as_of": as_of,
            **({"completed_answer": answer} if has_new_evidence else {}),
            **(
                {
                    "previous_view": _describe_view(previous.spec, recipes),
                    # Context reaches BOTH upstream membership and placement;
                    # instructions.next only reaches membership in batch mode.
                    "editing": (
                        "Apply only the requested changes; preserve the previous "
                        "order and layout of all other charts."
                    ),
                }
                if previous
                else {}
            ),
        },
        "candidates": recipes,
        "instructions": {
            "root": (
                "Use Stack as root when the view has full-width rows alongside "
                "a nested side-by-side group; Grid is root only when all charts "
                "occupy equal-width cells. Compose only requested charts. For a "
                "text-only request unrelated to charts choose unavailable. "
                "For removal of all charts choose an empty Stack."
            ),
            "next": (
                "Construct the complete updated view requested by the user. "
                "Preserve unmentioned charts and arrangement from "
                "context.previous_view if present. Additional information in "
                "completed_answer is explanatory context, NOT requests for "
                "additional charts. Include only the specific series and period "
                "requested. Prefer amounts over shares unless percentages "
                "requested. Stack children each occupy full width; Grid children "
                "each occupy one equal-width cell."
            ),
        },
    }
    if previous:
        options["initialState"] = previous.spec.state
    changed = False
    async for event in compose_events(options):
        if event["type"] == "step":
            changed = True
        elif event["stopReason"] == "unavailable" and not changed:
            return
        if not event.get("spec"):
            continue
        spec = UiSpec.model_validate(event["spec"])
        used = {
            e.props["datasetId"]
            for e in spec.elements.values()
            if e.type in {"LineChart", "PieChart"}
        }
        # A root-only step is construction progress, not a request to remove charts.
        if event["type"] == "step" and not used:
            continue
        document = GenUiDocument(
            view_id=previous.view_id if previous else f"view_{snapshot.run_id}",
            revision=previous.revision + 1 if previous else 1,
            previous_artifact_id=previous_artifact.artifact_id
            if previous_artifact
            else None,
            spec=spec,
            datasets={key: datasets[key] for key in used},
            status="composing"
            if event["type"] == "step"
            else "complete"
            if event["stopReason"] == "finish"
            else "incomplete",
        )
        yield _artifact(document, snapshot)
