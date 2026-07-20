from __future__ import annotations

import json
from collections.abc import Awaitable
from typing import Any, Protocol

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.langgraph.types import freeze_json_value, thaw_json_value
from vestry.orchestrator.tool_contract import ToolHandler


class RuntimeToolHandler(Protocol):
    """A tool handler bound to the provider's stable invocation identity."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
    ) -> Awaitable[dict[str, Any]]: ...


def build_runtime_tool_handlers(
    *,
    custom_tool_handlers: dict[str, ToolHandler],
    attribution_run: AttributionRun,
) -> dict[str, RuntimeToolHandler]:
    """Bind raw tool handlers to one run's canonical evidence ledger.

    The execution adapter must pass the provider ``call_id`` as a keyword.
    Stable call identity is required for retry-idempotent evidence IDs and is
    intentionally not inferred from tool arguments or completion order.
    """

    wrapped: dict[str, RuntimeToolHandler] = {}

    for tool_name, handler in custom_tool_handlers.items():

        async def _wrapped(
            arguments: dict[str, Any],
            *,
            call_id: str,
            _name: str = tool_name,
            _handler: ToolHandler = handler,
        ) -> dict[str, Any]:
            if not call_id.strip():
                raise ValueError("runtime tool handler requires a non-empty call_id")
            try:
                output = await _handler(arguments)
            except Exception as exc:
                summary = (
                    f"Tool '{_name}' failed: {exc.__class__.__name__}: {exc}"
                )
                error_output: dict[str, Any] = {
                    "error": True,
                    "error_type": exc.__class__.__name__,
                    "error_message": str(exc),
                    "summary": summary,
                }
                detail_builder = getattr(exc, "to_detail", None)
                if callable(detail_builder):
                    detail = detail_builder()
                    if isinstance(detail, dict):
                        error_output["error_detail"] = thaw_json_value(
                            freeze_json_value(detail)
                        )
                return error_output

            if not isinstance(output, dict):
                return {"value": output}

            if "facts" in output:
                raise ValueError(
                    f"Tool '{_name}' returned legacy 'facts'; emit typed 'evidence'"
                )

            raw_evidence = output.get("evidence")
            if raw_evidence is None:
                return output
            if not isinstance(raw_evidence, list):
                raise ValueError(f"Tool '{_name}' evidence must be a list")

            drafts = tuple(
                item
                if isinstance(item, EvidenceDraft)
                else EvidenceDraft.model_validate_json(
                    json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                )
                for item in raw_evidence
            )
            handles = attribution_run.ingest_tool_result(
                call_id=call_id,
                tool_name=_name,
                drafts=drafts,
            )
            snapshot = attribution_run.freeze()
            items_by_id = {item.evidence_id: item for item in snapshot.evidence}
            materialized = [
                MaterializedToolEvidence(
                    handle=handle,
                    item=items_by_id[handle.evidence_id],
                ).model_dump(mode="json")
                for handle in handles
            ]

            enriched = dict(output)
            enriched["evidence"] = materialized
            raw_artifacts = enriched.get("_artifacts")
            if isinstance(raw_artifacts, list):
                span_by_id = {span.span_id: span for span in snapshot.evidence_spans}
                current_source_ids = {
                    span_by_id[span_id].source_id
                    for handle in handles
                    for span_id in items_by_id[handle.evidence_id].source_span_ids
                }
                available_source_ids = {source.source_id for source in snapshot.sources}
                linked_artifacts: list[Any] = []
                for raw_artifact in raw_artifacts:
                    if not isinstance(raw_artifact, dict):
                        linked_artifacts.append(raw_artifact)
                        continue
                    supplied = raw_artifact.get("source_ids", [])
                    if not isinstance(supplied, list) or not all(
                        isinstance(item, str) for item in supplied
                    ):
                        raise ValueError("artifact source_ids must be a string list")
                    unknown = set(supplied) - available_source_ids
                    if unknown:
                        raise ValueError(
                            "artifact references unknown attribution sources: "
                            + ", ".join(sorted(unknown))
                        )
                    artifact = dict(raw_artifact)
                    artifact["source_ids"] = sorted(
                        {*supplied, *current_source_ids}
                    )
                    linked_artifacts.append(artifact)
                enriched["_artifacts"] = linked_artifacts
            return enriched

        wrapped[tool_name] = _wrapped

    return wrapped


__all__ = ["RuntimeToolHandler", "build_runtime_tool_handlers"]
