from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from pydantic_core import to_jsonable_python

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.langgraph.types import freeze_json_value, thaw_json_value
from vestry.orchestrator.tool_contract import ToolDef, ToolHandler
from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
from vestry.orchestrator.tool_scheduler import get_active_tool_provider_turn
from vestry.runtime.durable_intent import DurableIntentCheckpointStore


class RuntimeToolHandler(Protocol):
    """A tool handler bound to the provider's stable invocation identity."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
    ) -> Awaitable[dict[str, Any]]: ...


ToolResultSnapshotSink = Callable[[ToolResultSnapshot], Awaitable[None]]


def _formula_arguments_with_quantity_context(
    arguments: dict[str, Any],
    *,
    attribution_run: AttributionRun,
) -> dict[str, Any]:
    extra_context = arguments.get("extra_context")
    if not isinstance(extra_context, dict) or not extra_context:
        return arguments
    quantity_context: dict[str, dict[str, Any]] = {}
    for name, raw in extra_context.items():
        if not isinstance(raw, dict):
            raise ValueError(f"Formula input {name!r} must be an object")
        alias = raw.get("evidence_alias")
        if not isinstance(alias, str) or not alias.strip():
            raise ValueError(f"Formula input {name!r} requires evidence_alias")
        evidence = attribution_run.evidence_for_alias(alias.strip())
        if evidence is None:
            raise ValueError(
                f"Formula input {name!r} references an unknown evidence alias"
            )
        if evidence.quantity is None:
            raise ValueError(
                f"Formula input {name!r} has no canonical quantity identity"
            )
        try:
            supplied = Decimal(str(raw.get("value")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"Formula input {name!r} is not an exact decimal") from exc
        if supplied != evidence.quantity.decimal_value:
            raise ValueError(
                f"Formula input {name!r} value differs from its evidence alias"
            )
        quantity_context[str(name)] = evidence.quantity.model_dump(mode="python")
    return {**arguments, "_quantity_context": quantity_context}


def build_runtime_tool_handlers(
    *,
    custom_tool_handlers: dict[str, ToolHandler],
    attribution_run: AttributionRun,
    tool_defs: tuple[ToolDef, ...] = (),
    intent_store: DurableIntentCheckpointStore | None = None,
    intent_user_id: str | None = None,
    intent_session_id: str | None = None,
    intent_run_id: str | None = None,
    intent_lease_id: str | None = None,
    source_snapshot_sink: ToolResultSnapshotSink | None = None,
    snapshot_user_id: str | None = None,
    snapshot_ledger_id: str | None = None,
) -> dict[str, RuntimeToolHandler]:
    """Bind raw tool handlers to one run's canonical evidence ledger.

    The execution adapter must pass the provider ``call_id`` as a keyword.
    Stable call identity is required for retry-idempotent evidence IDs and is
    intentionally not inferred from tool arguments or completion order.
    """

    wrapped: dict[str, RuntimeToolHandler] = {}
    defs_by_name = {
        name: tool_def
        for tool_def in tool_defs
        for name in (tool_def.name, *tool_def.semantics.aliases)
    }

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
            tool_def = defs_by_name.get(_name)
            try:
                read_only = bool(
                    tool_def is not None
                    and tool_def.semantics.is_read_only(dict(arguments))
                )
            except Exception:
                read_only = False
            journal_enabled = bool(
                intent_store is not None
                and intent_user_id
                and intent_session_id
                and intent_run_id
                and intent_lease_id
            )
            decision = None
            if journal_enabled:
                assert intent_store is not None
                decision = await intent_store.begin_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    call_id=call_id,
                    provider_turn=get_active_tool_provider_turn(),
                    tool_name=_name,
                    arguments=arguments,
                    read_only=read_only,
                )
            if decision is not None and decision.action == "uncertain":
                output: Any = {
                    "error": True,
                    "kind": "tool_execution_uncertain",
                    "error_code": "tool_side_effect_requires_reconciliation",
                    "tool_name": _name,
                    "summary": (
                        f"{_name} may have completed before a worker restart. "
                        "It was not executed again; verify the authoritative "
                        "ledger state before retrying."
                    ),
                }
            elif decision is not None and decision.action == "replay":
                output = decision.output
            else:
                try:
                    handler_arguments = (
                        _formula_arguments_with_quantity_context(
                            arguments,
                            attribution_run=attribution_run,
                        )
                        if _name == "quant_eval_formula"
                        else arguments
                    )
                    output = await _handler(handler_arguments)
                    output = to_jsonable_python(
                        output,
                        temporal_mode="iso8601",
                        timedelta_mode="iso8601",
                    )
                except Exception as exc:
                    summary = (
                        f"Tool '{_name}' failed: {exc.__class__.__name__}: {exc}"
                    )
                    output = {
                        "error": True,
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                        "summary": summary,
                    }
                    detail_builder = getattr(exc, "to_detail", None)
                    if callable(detail_builder):
                        detail = detail_builder()
                        if isinstance(detail, dict):
                            output["error_detail"] = thaw_json_value(
                                freeze_json_value(detail)
                            )
                if journal_enabled:
                    assert intent_store is not None
                    await intent_store.complete_tool_execution(
                        user_id=intent_user_id or "",
                        session_id=intent_session_id or "",
                        run_id=intent_run_id or "",
                        lease_id=intent_lease_id or "",
                        call_id=call_id,
                        output=output,
                    )

            if (
                isinstance(output, dict)
                and "evidence" not in output
                and output.get("error") is not True
                and tool_def is not None
                and tool_def.evidence.extractors
            ):
                output = attach_tool_evidence(_name, output, tool_def.evidence)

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
            if (
                source_snapshot_sink is not None
                and snapshot_user_id
                and attribution_run.session_id
            ):
                await source_snapshot_sink(
                    ToolResultSnapshot.capture(
                        interaction_id=attribution_run.run_id,
                        user_id=snapshot_user_id,
                        session_id=attribution_run.session_id,
                        run_id=attribution_run.run_id,
                        call_id=call_id,
                        tool_name=_name,
                        arguments=arguments,
                        payload=output,
                        ledger_id=snapshot_ledger_id,
                    )
                )
            snapshot = attribution_run.freeze()
            items_by_id = {item.evidence_id: item for item in snapshot.evidence}
            materialized: list[dict[str, Any]] = []
            for handle in handles:
                model_visible = MaterializedToolEvidence(
                    handle=handle,
                    item=items_by_id[handle.evidence_id],
                ).model_dump(mode="json")
                item_payload = model_visible.get("item")
                if isinstance(item_payload, dict):
                    raw_metadata = item_payload.get("metadata")
                    if isinstance(raw_metadata, dict):
                        item_payload["metadata"] = {
                            key: value
                            for key, value in raw_metadata.items()
                            if key
                            not in {
                                "source_content_hash",
                                "source_canonicalization_version",
                            }
                        }
                materialized.append(model_visible)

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


__all__ = [
    "RuntimeToolHandler",
    "ToolResultSnapshotSink",
    "build_runtime_tool_handlers",
]
