from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol
from uuid import UUID

from pydantic import ValidationError
from pydantic_core import to_jsonable_python

from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.formula_constants import normalize_typed_formula_constant
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultSnapshot,
)
from vestry.attribution.tool_evidence import (
    MaterializedToolEvidence,
    source_revision_for_tool_result,
)
from vestry.logging import get_logger
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolHandler,
    ToolInputContractError,
    ToolOutputContractError,
    render_json_path,
)
from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
from vestry.orchestrator.tool_scheduler import get_active_tool_provider_turn
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableToolExecutionAttempt,
    stable_payload_sha256,
)
from vestry.runtime.json_types import freeze_json_value, thaw_json_value

logger = get_logger(__name__)


class RuntimeToolHandler(Protocol):
    """A tool handler bound to the provider's stable invocation identity."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
    ) -> Awaitable[dict[str, Any]]: ...


class _InternalRuntimeToolHandler(Protocol):
    """Re-entrant handler contract used by read singleflight leaders."""

    def __call__(
        self,
        arguments: dict[str, Any],
        *,
        call_id: str,
        _singleflight: bool = True,
        _provider_turn: int | None = None,
        _read_only: bool | None = None,
        _attempt: DurableToolExecutionAttempt | None = None,
    ) -> Awaitable[dict[str, Any]]: ...


ToolResultSnapshotSink = Callable[
    [ToolResultSnapshot],
    Awaitable[ToolResultProofPersistenceResult],
]


@dataclass(slots=True)
class _ReadFlight:
    task: asyncio.Task[dict[str, Any]]
    leader_attempt_id: UUID | None = None
    waiters: int = 0


def _observe_flight_completion(task: asyncio.Task[dict[str, Any]]) -> None:
    if not task.cancelled():
        task.exception()


def _materialize_attributed_output(
    *,
    attribution_run: AttributionRun,
    call_id: str,
    tool_name: str,
    output: dict[str, Any],
    drafts: tuple[EvidenceDraft, ...],
) -> dict[str, Any]:
    """Materialize and validate one result in the run's sole transaction."""

    with attribution_run.transaction():
        handles = attribution_run.ingest_tool_result(
            call_id=call_id,
            tool_name=tool_name,
            drafts=drafts,
        )
        snapshot = attribution_run.freeze()
        items_by_id = {item.evidence_id: item for item in snapshot.evidence}
        references = EvidenceAuthoringResolver.from_snapshot(snapshot)
        materialized: list[dict[str, Any]] = []
        for handle in handles:
            model_visible = MaterializedToolEvidence(
                handle=handle,
                item=items_by_id[handle.evidence_id],
            ).model_dump(mode="json")
            model_reference = references.reference_for_evidence_id(handle.evidence_id)
            if model_reference is None:
                raise ValueError(
                    "Materialized evidence lacks a run-local model reference"
                )
            model_visible["model_ref"] = model_reference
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
                artifact["source_ids"] = sorted({*supplied, *current_source_ids})
                linked_artifacts.append(artifact)
            enriched["_artifacts"] = linked_artifacts

        return enriched


def _validation_error_path(
    location: tuple[Any, ...],
    *,
    arguments: dict[str, Any] | None,
) -> str:
    segments: list[Any] = []
    if arguments is None:
        return render_json_path(location)
    current: Any = arguments
    for index, segment in enumerate(location):
        is_last = index == len(location) - 1
        if (isinstance(current, dict) and segment in current) or (
            isinstance(current, (list, tuple))
            and isinstance(segment, int)
            and 0 <= segment < len(current)
        ):
            segments.append(segment)
            current = current[segment]
        elif is_last:
            # Missing fields are not present in the original arguments but
            # still own the final path segment.
            segments.append(segment)
        # Other segments are Pydantic model/union labels, not authored fields.
    return render_json_path(segments)


def _validation_issues(
    exc: ValidationError,
    *,
    arguments: dict[str, Any] | None,
) -> list[dict[str, str]]:
    return [
        {
            "path": _validation_error_path(
                tuple(issue.get("loc") or ()),
                arguments=arguments,
            ),
            "code": str(issue.get("type") or "validation_error"),
        }
        for issue in exc.errors(
            include_url=False,
            include_context=False,
            include_input=False,
        )[:8]
    ]


def _tool_failure_output(
    tool_name: str,
    exc: Exception,
    *,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(exc, ToolOutputContractError):
        logger.warning(
            "tool_output_contract_validation_failed",
            tool_name=tool_name,
            error_stage=exc.stage,
            cause_type=exc.cause_type,
        )
        return {
            "error": True,
            "error_type": "tool_output_contract_validation",
            "error_code": "tool_output_contract_invalid",
            "error_stage": exc.stage,
            "error_message": "Tool output did not satisfy its contract.",
            "retryable": False,
            "summary": (
                f"Tool '{tool_name}' produced invalid structured output. "
                "Do not retry with different arguments; continue with other "
                "available evidence and report this tool as unavailable."
            ),
        }
    if isinstance(exc, ToolInputContractError):
        if not isinstance(exc.cause, ValidationError):
            raise TypeError("ToolInputContractError requires a ValidationError cause")
        issues = _validation_issues(exc.cause, arguments=arguments)
        first_issue = issues[0]
        logger.warning(
            "tool_contract_validation_failed",
            tool_name=tool_name,
            error_count=exc.cause.error_count(),
            validation_path=first_issue["path"],
            validation_keyword=first_issue["code"],
        )
        return {
            "error": True,
            "error_type": "tool_contract_validation",
            "error_message": f"{first_issue['path']}: {first_issue['code']}",
            "validation_path": first_issue["path"],
            "validation_keyword": first_issue["code"],
            "validation_issues": issues,
            "summary": (
                f"Tool '{tool_name}' rejected invalid structured data at "
                f"{first_issue['path']} ({first_issue['code']}). Revise that "
                "field using the declared schema."
            ),
        }
    if isinstance(exc, ValidationError):
        issues = _validation_issues(exc, arguments=None)
        logger.warning(
            "tool_handler_contract_validation_failed",
            tool_name=tool_name,
            error_count=exc.error_count(),
            validation_issues=issues,
        )
        return {
            "error": True,
            "error_type": "tool_execution_contract_validation",
            "error_code": "tool_internal_contract_invalid",
            "error_stage": "handler_execution",
            "error_message": "Tool execution produced invalid internal data.",
            "retryable": False,
            "summary": (
                f"Tool '{tool_name}' encountered an internal contract failure. "
                "Do not retry with different arguments; report this tool as "
                "temporarily unavailable."
            ),
        }
    output: dict[str, Any] = {
        "error": True,
        "error_type": exc.__class__.__name__,
        "error_message": str(exc),
        "summary": (f"Tool '{tool_name}' failed: {exc.__class__.__name__}: {exc}"),
    }
    detail_builder = getattr(exc, "to_detail", None)
    if callable(detail_builder):
        detail = detail_builder()
        if isinstance(detail, dict):
            output["error_detail"] = thaw_json_value(freeze_json_value(detail))
    return output


def _formula_arguments_with_quantity_context(
    arguments: dict[str, Any],
    *,
    attribution_run: AttributionRun,
) -> dict[str, Any]:
    extra_context = arguments.get("extra_context")
    if not isinstance(extra_context, dict) or not extra_context:
        return arguments
    quantity_context: dict[str, dict[str, Any]] = {}
    scope_context: dict[str, dict[str, Any]] = {}
    input_errors: dict[str, str] = {}
    translated_extra_context: dict[str, Any] = {}
    references = EvidenceAuthoringResolver.from_snapshot(
        attribution_run.freeze()
    )
    for name, raw in extra_context.items():
        if not isinstance(raw, dict):
            input_errors[str(name)] = f"Formula input {name!r} must be an object"
            translated_extra_context[str(name)] = raw
            continue
        reference = raw.get("evidence_ref")
        if isinstance(reference, str) and reference.strip():
            normalized_reference = reference.strip()
            evidence = references.evidence_for_reference(normalized_reference)
            handle = references.handle_for_reference(normalized_reference)
            if evidence is None:
                input_errors[str(name)] = (
                    f"Formula input {name!r} references an unknown evidence ref"
                )
                translated_extra_context[str(name)] = {"value": raw.get("value")}
                continue
            if handle is None or evidence.quantity is None:
                input_errors[str(name)] = (
                    f"Formula input {name!r} has no canonical quantity identity"
                )
                translated_extra_context[str(name)] = {"value": raw.get("value")}
                continue
            try:
                supplied = Decimal(str(raw.get("value")))
            except (InvalidOperation, TypeError, ValueError):
                input_errors[str(name)] = (
                    f"Formula input {name!r} is not an exact decimal"
                )
                translated_extra_context[str(name)] = {"value": raw.get("value")}
                continue
            if supplied != evidence.quantity.decimal_value:
                input_errors[str(name)] = (
                    f"Formula input {name!r} value differs from its evidence ref"
                )
                translated_extra_context[str(name)] = {"value": raw.get("value")}
                continue
            quantity_context[str(name)] = evidence.quantity.model_dump(mode="python")
            translated_extra_context[str(name)] = {
                "value": raw.get("value"),
                "evidence_alias": handle.alias,
            }
            scope_payload = evidence.metadata.get("scope_payload")
            scope_fingerprint = str(
                evidence.metadata.get("scope_fingerprint") or ""
            ).strip()
            if isinstance(scope_payload, dict) and scope_fingerprint:
                scope_context[str(name)] = {
                    "scope_status": "scoped",
                    **scope_payload,
                    "scope_fingerprint": scope_fingerprint,
                }
            else:
                scope_context[str(name)] = {"scope_status": "unscoped"}
            continue
        try:
            _, quantity = normalize_typed_formula_constant(str(name), raw)
        except ValueError as exc:
            input_errors[str(name)] = str(exc)
            translated_extra_context[str(name)] = raw
            continue
        quantity_context[str(name)] = quantity.model_dump(mode="python")
        translated_extra_context[str(name)] = raw
    return {
        **arguments,
        "extra_context": translated_extra_context,
        "_quantity_context": quantity_context,
        "_scope_context": scope_context,
        "_input_errors": input_errors,
    }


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

    The execution adapter must pass the provider ``call_id`` as a keyword for
    its event envelope.  When the durable journal recognizes a semantic retry,
    evidence and persistence stay bound to the journal's canonical call ID.
    """

    wrapped: dict[str, RuntimeToolHandler] = {}
    internal_wrapped: dict[str, _InternalRuntimeToolHandler] = {}
    read_flights: dict[tuple[int, str, str], _ReadFlight] = {}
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
            _singleflight: bool = True,
            _provider_turn: int | None = None,
            _read_only: bool | None = None,
            _attempt: DurableToolExecutionAttempt | None = None,
        ) -> dict[str, Any]:
            if not call_id.strip():
                raise ValueError("runtime tool handler requires a non-empty call_id")
            tool_def = defs_by_name.get(_name)
            if _read_only is None:
                try:
                    read_only = bool(
                        tool_def is not None
                        and tool_def.semantics.is_read_only(dict(arguments))
                    )
                except Exception:
                    read_only = False
            else:
                read_only = _read_only
            provider_turn = (
                get_active_tool_provider_turn()
                if _provider_turn is None
                else _provider_turn
            )
            journal_enabled = bool(
                intent_store is not None
                and intent_user_id
                and intent_session_id
                and intent_run_id
                and intent_lease_id
            )
            attempt = _attempt
            if journal_enabled and attempt is None:
                assert intent_store is not None
                attempt = DurableToolExecutionAttempt.create(
                    provider_call_id=call_id,
                    provider_turn=provider_turn,
                    tool_name=_name,
                    arguments=arguments,
                    read_only=read_only,
                )
                await intent_store.admit_tool_execution_attempt(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                )
            if read_only and _singleflight:
                # A provider retry may use a fresh call ID for the same read.
                # The run-owned task is the execution identity; every waiter
                # still returns through its own provider call/event envelope.
                semantic_key = (
                    provider_turn,
                    _name,
                    stable_payload_sha256(dict(arguments)),
                )
                flight = read_flights.get(semantic_key)
                if flight is None:
                    task = asyncio.create_task(
                        internal_wrapped[_name](
                            arguments,
                            call_id=call_id,
                            _singleflight=False,
                            _provider_turn=provider_turn,
                            _read_only=True,
                            _attempt=attempt,
                        ),
                        name=f"vestry-read:{_name}:{provider_turn}",
                    )
                    task.add_done_callback(_observe_flight_completion)
                    flight = _ReadFlight(
                        task=task,
                        leader_attempt_id=(
                            attempt.attempt_id if attempt is not None else None
                        ),
                    )
                    read_flights[semantic_key] = flight
                elif journal_enabled:
                    assert intent_store is not None
                    assert attempt is not None
                    await intent_store.record_tool_execution_stage(
                        user_id=intent_user_id or "",
                        session_id=intent_session_id or "",
                        run_id=intent_run_id or "",
                        lease_id=intent_lease_id or "",
                        attempt=attempt,
                        stage="deduplicated",
                        related_attempt_id=flight.leader_attempt_id,
                    )
                flight.waiters += 1
                try:
                    shared_output = await asyncio.shield(flight.task)
                finally:
                    flight.waiters -= 1
                    if flight.task.cancelled():
                        read_flights.pop(semantic_key, None)
                    elif flight.waiters == 0 and not flight.task.done():
                        flight.task.cancel()
                        read_flights.pop(semantic_key, None)
                cloned_output = thaw_json_value(freeze_json_value(shared_output))
                if not isinstance(cloned_output, dict):
                    raise TypeError("runtime tool output must be a JSON object")
                return cloned_output
            decision = None
            if journal_enabled:
                assert intent_store is not None
                assert attempt is not None
                decision = await intent_store.begin_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                )
            journal_call_id = (
                decision.journal_call_id if decision is not None else call_id
            )
            executed_now = False
            source_snapshot_arguments = arguments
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
                executed_now = True
                if journal_enabled:
                    assert intent_store is not None
                    assert attempt is not None
                    await intent_store.record_tool_execution_stage(
                        user_id=intent_user_id or "",
                        session_id=intent_session_id or "",
                        run_id=intent_run_id or "",
                        lease_id=intent_lease_id or "",
                        attempt=attempt,
                        stage="physical_started",
                        journal_call_id=journal_call_id,
                    )
                try:
                    handler_arguments = (
                        _formula_arguments_with_quantity_context(
                            arguments,
                            attribution_run=attribution_run,
                        )
                        if _name == "quant_eval_formula"
                        else arguments
                    )
                    if _name == "quant_eval_formula":
                        source_snapshot_arguments = {
                            **arguments,
                            "extra_context": handler_arguments.get(
                                "extra_context",
                                arguments.get("extra_context"),
                            ),
                        }
                    output = await _handler(handler_arguments)
                    output = to_jsonable_python(
                        output,
                        temporal_mode="iso8601",
                        timedelta_mode="iso8601",
                    )
                except asyncio.CancelledError:
                    if journal_enabled:
                        assert intent_store is not None
                        assert attempt is not None
                        await intent_store.record_tool_execution_stage(
                            user_id=intent_user_id or "",
                            session_id=intent_session_id or "",
                            run_id=intent_run_id or "",
                            lease_id=intent_lease_id or "",
                            attempt=attempt,
                            stage="physical_cancelled",
                            journal_call_id=journal_call_id,
                            outcome="cancelled",
                        )
                    raise
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        exc,
                        arguments=arguments,
                    )
                except BaseException as exc:
                    if journal_enabled:
                        assert intent_store is not None
                        assert attempt is not None
                        await intent_store.record_tool_execution_stage(
                            user_id=intent_user_id or "",
                            session_id=intent_session_id or "",
                            run_id=intent_run_id or "",
                            lease_id=intent_lease_id or "",
                            attempt=attempt,
                            stage="physical_failed",
                            journal_call_id=journal_call_id,
                            outcome=exc.__class__.__name__,
                        )
                    raise

            if (
                isinstance(output, dict)
                and output.get("error") is not True
                and tool_def is not None
                and tool_def.results.validate_output
            ):
                try:
                    validated_output = tool_def.results.validate_output(output)
                    if validated_output is not None:
                        if hasattr(validated_output, "model_dump"):
                            validated_output = validated_output.model_dump(mode="json")
                        if not isinstance(validated_output, dict):
                            raise TypeError(
                                "tool output validator must return an object"
                            )
                        output = validated_output
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="output_validation",
                            cause=exc,
                        ),
                    )

            if (
                isinstance(output, dict)
                and output.get("error") is not True
                and tool_def is not None
                and tool_def.evidence.extractors
            ):
                try:
                    output = attach_tool_evidence(_name, output, tool_def.evidence)
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="evidence_attachment",
                            cause=exc,
                        ),
                    )
            elif (
                isinstance(output, dict)
                and output.get("error") is not True
                and tool_def is not None
                and "evidence" in output
            ):
                output = _tool_failure_output(
                    _name,
                    ToolOutputContractError(
                        _name,
                        stage="evidence_validation",
                        cause=ValueError(
                            "producer-authored evidence requires a ToolDef extractor"
                        ),
                    ),
                )

            if not isinstance(output, dict):
                output = {"value": output}

            if "facts" in output and output.get("error") is not True:
                output = _tool_failure_output(
                    _name,
                    ToolOutputContractError(
                        _name,
                        stage="evidence_validation",
                        cause=ValueError(
                            "legacy 'facts' are not valid typed evidence"
                        ),
                    ),
                )

            raw_evidence = output.get("evidence")
            drafts: tuple[EvidenceDraft, ...] = ()
            if raw_evidence is not None and output.get("error") is not True:
                try:
                    if not isinstance(raw_evidence, list):
                        raise ValueError("evidence must be a list")
                    drafts = tuple(
                        item
                        if isinstance(item, EvidenceDraft)
                        else EvidenceDraft.model_validate_json(
                            json.dumps(
                                item,
                                ensure_ascii=False,
                                separators=(",", ":"),
                            )
                        )
                        for item in raw_evidence
                    )
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="evidence_validation",
                            cause=exc,
                        ),
                    )

            source_snapshot: ToolResultSnapshot | None = None
            if (
                output.get("error") is not True
                and raw_evidence is not None
                and snapshot_user_id
                and attribution_run.session_id
            ):
                try:
                    source_snapshot = ToolResultSnapshot.capture(
                        interaction_id=attribution_run.run_id,
                        user_id=snapshot_user_id,
                        session_id=attribution_run.session_id,
                        run_id=attribution_run.run_id,
                        call_id=journal_call_id,
                        tool_name=_name,
                        arguments=source_snapshot_arguments,
                        payload=output,
                        ledger_id=snapshot_ledger_id,
                    )
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="proof_capture",
                            cause=exc,
                        ),
                    )

            durable_output = output
            if output.get("error") is not True and raw_evidence is not None:
                try:
                    output = _materialize_attributed_output(
                        attribution_run=attribution_run,
                        call_id=journal_call_id,
                        tool_name=_name,
                        output=output,
                        drafts=drafts,
                    )
                except Exception as exc:
                    output = _tool_failure_output(
                        _name,
                        ToolOutputContractError(
                            _name,
                            stage="evidence_materialization",
                            cause=exc,
                        ),
                    )
                    durable_output = output

            if (
                output.get("error") is not True
                and source_snapshot is not None
                and source_snapshot_sink is not None
            ):
                try:
                    proof_result = await source_snapshot_sink(source_snapshot)
                    if not isinstance(
                        proof_result,
                        ToolResultProofPersistenceResult,
                    ):
                        raise TypeError(
                            "tool result snapshot sink returned an invalid result"
                        )
                    if proof_result.status == "missing":
                        logger.warning(
                            "tool_result_proof_missing",
                            run_id=source_snapshot.run_id,
                            call_id=source_snapshot.call_id,
                            tool_name=source_snapshot.tool_name,
                            attempts=proof_result.attempts,
                            error_type=proof_result.last_error_type,
                        )
                except Exception as exc:
                    logger.warning(
                        "tool_result_snapshot_persistence_state",
                        proof_status="missing",
                        run_id=source_snapshot.run_id,
                        call_id=source_snapshot.call_id,
                        tool_name=source_snapshot.tool_name,
                        error_type=type(exc).__name__,
                    )

            # Durable success belongs after canonical output validation,
            # evidence materialization, artifact binding, and the bounded proof
            # persistence attempt. Store raw drafts so replay can rematerialize
            # run-local handles deterministically.
            if journal_enabled and executed_now:
                assert intent_store is not None
                assert attempt is not None
                source_revision = (
                    source_revision_for_tool_result(
                        tool_name=_name,
                        payload=durable_output,
                    )
                    if durable_output.get("error") is not True
                    else None
                )
                await intent_store.complete_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    attempt=attempt,
                    journal_call_id=journal_call_id,
                    output=durable_output,
                    source_revision=source_revision,
                    outcome=(
                        "error"
                        if durable_output.get("error") is True
                        else "success"
                    ),
                )

            return output

        internal_wrapped[tool_name] = _wrapped
        wrapped[tool_name] = _wrapped

    return wrapped


__all__ = [
    "RuntimeToolHandler",
    "ToolResultSnapshotSink",
    "build_runtime_tool_handlers",
]
