from __future__ import annotations

import copy
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from vestry.attribution.references import (
    model_evidence_cell,
)
from vestry.orchestrator.tool_contract import ReferencePreviewProjector, ToolDef
from vestry.orchestrator.tool_runtime_state import ToolResultRef, ToolRuntimeState

# Character heuristic, not an exact provider token count. Full typed payloads
# remain in the artifact; producer-owned never_persist projections opt out.
DEFAULT_MODEL_TOOL_RESULT_CHARS = 40_000

ToolResultFetchView = Literal["preview", "full"]


def project_tool_event_output(output, tool_def, *, has_canonical_output):
    """Project activity/replay once; source snapshots retain canonical proof data."""
    projector = tool_def.results.event_projector if tool_def else None
    if has_canonical_output and projector:
        return projector(output)
    if isinstance(output, Mapping):
        return {key: value for key, value in output.items() if key != "evidence"}
    return output


_SAFE_PATH_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")
_REFERENCE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class JsonPathSelectionError(KeyError):
    def __init__(self, message: str, *, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.details = details


def _serialize_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


def _safe_path_segment(value: str) -> str:
    normalized = _SAFE_PATH_SEGMENT_RE.sub("_", value.strip())
    return normalized or "sessionless"


class UnknownToolResultReference(KeyError):
    """No persisted tool result can be loaded for this reference."""


def _validate_reference_id(reference_id: str) -> str:
    normalized = reference_id.strip()
    if not normalized or _REFERENCE_ID_RE.fullmatch(normalized) is None:
        raise ValueError("reference_id contains unsupported path characters")
    return normalized


def _collect_preview_metrics(
    value: Any,
    *,
    prefix: str = "",
    limit: int = 5,
    sink: dict[str, Any] | None = None,
) -> dict[str, Any]:
    metrics = sink if sink is not None else {}
    if len(metrics) >= limit:
        return metrics
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "summary":
                continue
            path = f"{prefix}.{key}" if prefix else key
            if isinstance(item, bool | int | float | str):
                metrics[path] = item
            elif isinstance(item, dict):
                _collect_preview_metrics(
                    item,
                    prefix=path,
                    limit=limit,
                    sink=metrics,
                )
            elif isinstance(item, list):
                metrics[f"{path}.length"] = len(item)
            if len(metrics) >= limit:
                break
    return metrics


def build_tool_result_preview(output: Any, *, summary: str) -> dict[str, Any]:
    preview: dict[str, Any] = {"summary": summary}
    key_metrics = _collect_preview_metrics(output)
    if key_metrics:
        preview["key_metrics"] = key_metrics
    return preview


def _select_json_path(value: Any, path: str) -> Any:
    selected = value
    segments = path.split(".")
    for index_in_path, segment in enumerate(segments):
        container_path = ".".join(segments[:index_in_path]) or "$"
        if segment == "":
            raise JsonPathSelectionError(
                "select_path contains an empty segment",
                details={
                    "reason": "empty_segment",
                    "selected_path": path,
                    "container_path": container_path,
                },
            )
        if isinstance(selected, dict):
            if segment not in selected:
                raise JsonPathSelectionError(
                    f"Missing object path segment {segment!r}",
                    details={
                        "reason": "missing_object_segment",
                        "selected_path": path,
                        "container_path": container_path,
                        "segment": segment,
                        "available_keys": list(selected)[:50],
                    },
                )
            selected = selected[segment]
            continue
        if isinstance(selected, list):
            try:
                index = int(segment)
            except ValueError as exc:
                raise JsonPathSelectionError(
                    f"List path segment {segment!r} is not an integer index",
                    details={
                        "reason": "non_integer_list_index",
                        "selected_path": path,
                        "container_path": container_path,
                        "segment": segment,
                        "available_length": len(selected),
                        "valid_index_range": (
                            f"0-{len(selected) - 1}" if selected else "empty"
                        ),
                    },
                ) from exc
            if index < 0 or index >= len(selected):
                raise JsonPathSelectionError(
                    f"List index {index} is out of range for segment {segment!r}",
                    details={
                        "reason": "list_index_out_of_range",
                        "selected_path": path,
                        "container_path": container_path,
                        "segment": segment,
                        "requested_index": index,
                        "available_length": len(selected),
                        "valid_index_range": (
                            f"0-{len(selected) - 1}" if selected else "empty"
                        ),
                    },
                )
            selected = selected[index]
            continue
        raise JsonPathSelectionError(
            f"Cannot descend into non-container value at segment {segment!r}",
            details={
                "reason": "non_container_segment",
                "selected_path": path,
                "container_path": container_path,
                "segment": segment,
                "value_type": type(selected).__name__,
            },
        )
    return selected


@dataclass(frozen=True, slots=True)
class PreparedToolResult:
    event_output: Any
    model_output: Any
    original_char_count: int
    model_char_count: int
    serialized_model_output: str
    reference: ToolResultRef | None = None


class FileToolResultStore:
    def __init__(
        self,
        *,
        base_dir: Path | str | None = None,
        max_fetch_chars: int | None = DEFAULT_MODEL_TOOL_RESULT_CHARS,
    ) -> None:
        self._base_dir = (
            Path(base_dir) if base_dir is not None else Path("data/tool_results")
        )
        self._max_fetch_chars = max_fetch_chars

    def persist(
        self,
        *,
        session_id: str,
        call_id: str,
        tool_name: str,
        output: Any,
        summary: str,
        reference_kind: Literal["json_ref", "text_ref"],
        fetch_tool_name: str | None,
        reference_id: str | None = None,
        serialized_output: str | None = None,
        preview_projector: ReferencePreviewProjector | None = None,
        payload_budget: int | None = None,
    ) -> ToolResultRef:
        if serialized_output is None:
            serialized_output = _serialize_json(output)
        created_at = datetime.now(UTC).isoformat()
        resolved_reference_id = _validate_reference_id(
            reference_id or f"tr_{uuid.uuid4().hex[:12]}"
        )
        session_dir = self._base_dir / _safe_path_segment(session_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        path = session_dir / f"{resolved_reference_id}.json"
        reference = ToolResultRef(
            reference_id=resolved_reference_id,
            session_id=session_id,
            tool_name=tool_name,
            call_id=call_id,
            size_bytes=len(serialized_output.encode("utf-8")),
            created_at=created_at,
            summary=summary,
            preview={},
            reference_kind=reference_kind,
            fetch_tool_name=fetch_tool_name,
        )
        if preview_projector is None:
            preview = build_tool_result_preview(output, summary=summary)
        else:
            # Only the preview is variable. Account for the exact outer JSON.
            budget = None
            if payload_budget is not None:
                overhead = len(_serialize_json(reference.to_payload())) - len("{}")
                budget = max(0, payload_budget - overhead)
            preview = preview_projector(output, budget)
        reference = replace(reference, preview=preview)
        path.write_text(
            '{"reference":'
            + _serialize_json(reference.to_dict())
            + ',"output":'
            + serialized_output
            + "}",
            encoding="utf-8",
        )
        return reference

    def fetch(
        self,
        *,
        session_id: str,
        reference_id: str,
        view: ToolResultFetchView | None = None,
        select_path: str | list[str] | None = None,
        offset: int | None = None,
    ) -> dict[str, Any]:
        reference, output = self._load_reference_payload(
            session_id=session_id,
            reference_id=_validate_reference_id(reference_id),
        )

        if view is None:
            selected = select_path is not None or offset is not None
            view = "full" if selected else "preview"
        if view == "preview":
            if offset is not None or select_path is not None:
                raise ValueError("select_path and offset apply to the full view")
            value = reference.preview
        elif view == "full":
            value = output
            if select_path is not None:
                try:
                    if isinstance(select_path, str):
                        value = _select_json_path(output, select_path)
                    elif (
                        isinstance(select_path, list)
                        and select_path
                        and all(isinstance(path, str) for path in select_path)
                    ):
                        value = {
                            path: _select_json_path(output, path)
                            for path in dict.fromkeys(select_path)
                        }
                    else:
                        raise ValueError(
                            "select_path requires a path or a nonempty list of paths"
                        )
                except JsonPathSelectionError as exc:
                    return {
                        "kind": "tool_result_fetch_path_unavailable",
                        "reference_id": reference.reference_id,
                        "tool_name": reference.tool_name,
                        "view": view,
                        "selected_path": select_path,
                        "summary": (
                            "Selected path is unavailable; inspect preview/full "
                            "or use a valid path from path_error."
                        ),
                        "path_error": exc.details,
                        "preview": copy.deepcopy(reference.preview),
                    }
            serialized = _serialize_json(value)
            length = len(serialized)
            if offset is not None or (
                self._max_fetch_chars is not None and length > self._max_fetch_chars
            ):
                start = 0 if offset is None else offset
                if type(start) is not int or not 0 <= start < length:
                    raise ValueError(
                        f"offset must be a character index from 0 to {length - 1}"
                    )
                stop = min(length, start + (self._max_fetch_chars or length))
                return {
                    "kind": "tool_result_json_page",
                    "reference_id": reference_id,
                    "tool_name": reference.tool_name,
                    "selected_path": select_path,
                    "offset": start,
                    "json_text": serialized[start:stop],
                    "next_offset": stop if stop < length else None,
                }
        else:
            raise ValueError("view must be preview or full")

        payload: dict[str, Any] = {
            "kind": "tool_result_fetch_result",
            "reference_id": reference.reference_id,
            "tool_name": reference.tool_name,
            "view": view,
            "value": value,
        }
        if select_path is not None and view == "full":
            payload["selected_path"] = select_path
        return payload

    def _load_reference_payload(
        self,
        *,
        session_id: str,
        reference_id: str,
    ) -> tuple[ToolResultRef, Any]:
        path = self._base_dir / _safe_path_segment(session_id) / f"{reference_id}.json"
        if not path.exists():
            for candidate in self._base_dir.glob(f"*/{reference_id}.json"):
                if candidate.is_file():
                    raise PermissionError(
                        "Tool result reference belongs to a different session"
                    )
            raise UnknownToolResultReference(
                f"Unknown tool result reference {reference_id!r}"
            )

        payload = json.loads(path.read_text(encoding="utf-8"))
        reference = ToolResultRef.from_dict(dict(payload["reference"]))
        if reference.session_id != session_id:
            raise PermissionError(
                "Tool result reference belongs to a different session"
            )
        return reference, payload.get("output")


def _project_model_evidence(
    output: Any,
) -> Any:
    if isinstance(output, list):
        return [_project_model_evidence(item) for item in output]
    if not isinstance(output, dict):
        return output
    output = {key: _project_model_evidence(value) for key, value in output.items()}
    evidence = output.get("evidence")
    if not isinstance(evidence, list):
        return output
    cells: list[Any] = []
    for entry in evidence:
        if not isinstance(entry, dict):
            cells.append(entry)
            continue
        item = entry.get("item")
        if not isinstance(item, dict):
            cells.append(dict(entry))
            continue
        reference = str(entry.get("model_ref") or "").strip()
        if not reference:
            cells.append(dict(entry))
            continue
        quantity = item.get("quantity") or {}
        metadata = item.get("metadata") or {}
        cell: dict[str, Any] = model_evidence_cell(reference, item)
        cell.update(
            kind=item.get("kind"),
            field=item.get("locator"),
        )
        for name in ("aggregation", "scenario_id"):
            if quantity.get(name) is not None:
                cell[name] = quantity[name]
        for name in ("source", "source_authority"):
            if item.get(name) is not None:
                cell[name] = item[name]
        if metadata.get("url"):
            cell["url"] = metadata["url"]
        if item.get("source") == "web":
            published_at = metadata.get("published_at") or metadata.get("page_age")
            if published_at:
                cell["published_at"] = published_at
            if metadata.get("truncated"):
                cell["truncated"] = True
        scope = output.get("query_scope")
        if isinstance(scope, dict):
            for name in ("ledger_id", "entity_scope"):
                if name in cell and cell[name] == scope.get(name):
                    cell.pop(name)
        cells.append(cell)
    return {**output, "evidence": cells}


def project_model_output(
    output: Any,
    model_view: str,
) -> Any:
    """Restrict what the model sees. event_output stays full upstream."""
    if not isinstance(output, dict):
        return output
    if model_view == "interaction_ref":
        projected = {key: output[key] for key in ("summary",) if key in output}
        group = output.get("proposal_group")
        if isinstance(group, dict):
            projected["proposal_state"] = {
                key: group[key]
                for key in ("group_id", "status", "version", "automatic_approval_error")
                if key in group
            }
            if group.get("status") == "pending":
                projected["proposal_state"]["next_action"] = "await_card_approval"
            item_statuses = {
                item["status"]
                for item in (group.get("items") or ())
                if isinstance(item, dict) and isinstance(item.get("status"), str)
            }
            if len(item_statuses) > 1:
                projected["proposal_state"]["item_statuses"] = sorted(item_statuses)
        if output.get("evidence"):
            projected["evidence"] = output["evidence"]
        return _project_model_evidence(projected)
    if model_view != "evidence_only":
        return _project_model_evidence(output)
    if output.get("error") is True:
        summary = next(
            (
                value.strip()
                for value in (
                    output.get("summary_text"),
                    output.get("summary"),
                    output.get("error_message"),
                )
                if isinstance(value, str) and value.strip()
            ),
            "The tool failed without a usable result.",
        )
        projected_error = {
            "status": "failed",
            "error": True,
            "summary_text": summary,
            "availability": output.get("availability") or "unavailable",
        }
        for key in (
            "tool_name",
            "error_type",
            "error_code",
            "error_stage",
            "response_action",
            "retryable",
        ):
            if key in output:
                projected_error[key] = output[key]
        for key in ("conflict", "recovery"):
            value = output.get(key)
            if isinstance(value, dict):
                projected_error[key] = value
        return projected_error
    projected: dict[str, Any] = {}
    tool_name = output.get("tool_name")
    if tool_name is not None:
        projected["tool_name"] = tool_name
    summary_text = output.get("summary_text")
    projected["summary_text"] = (
        summary_text if isinstance(summary_text, str) and summary_text.strip() else ""
    )
    availability = output.get("availability")
    if availability is not None:
        projected["availability"] = availability
    # Observation metadata must survive both live projection and history replay.
    for key in ("query_scope", "retrieved_at", "source_issues", "truncated"):
        if key in output:
            projected[key] = output[key]
    claim_constraints = output.get("claim_constraints")
    if isinstance(claim_constraints, list) and all(
        isinstance(item, str) and item.strip() for item in claim_constraints
    ):
        projected["claim_constraints"] = claim_constraints
    if isinstance(output.get("evidence"), list):
        projected["evidence"] = output["evidence"]
    return _project_model_evidence(projected)


def project_tool_model_output(output: Any, tool_def: ToolDef | None) -> Any:
    """Apply a tool-owned bounded projection before generic model views."""

    if isinstance(output, dict) and output.get("kind") == "tool_deferred":
        # Scheduler control results describe non-execution, so projecting them
        # as a successful proposal/reference would corrupt the next frontier.
        return output
    if (
        isinstance(output, dict)
        and output.get("kind") == "tool_error"
        and output.get("error") is True
    ):
        # Scheduler-authored failures are already bounded control envelopes.
        # An evidence projection destroys repair locations and conflates invalid
        # input with unavailable data. Keep the authoritative error intact.
        return output
    results = tool_def.results if tool_def is not None else None
    has_projector = results is not None and results.model_projector is not None
    # Completed typed failures retain their domain payload and use their own
    # projector. Unstructured legacy failures still use the generic error view.
    if (
        isinstance(output, dict)
        and output.get("error") is True
        and (output.get("error_type") is not None or not has_projector)
    ):
        return project_model_output(output, "evidence_only")
    if has_projector:
        return results.model_projector(output)
    return project_model_output(
        output,
        results.model_view if results is not None else "full",
    )


def prepare_tool_result(
    *,
    call_id: str,
    tool_name: str,
    output: Any,
    tool_def: ToolDef | None,
    tool_result_store: FileToolResultStore | None,
    tool_runtime_state: ToolRuntimeState | None,
    session_id: str | None,
    current_turn_chars: int = 0,
    aggregate_budget_chars: int | None = None,
    summary: str,
    model_projection: tuple[Any, str] | None = None,
    original_char_count: int | None = None,
) -> PreparedToolResult:
    results = tool_def.results if tool_def is not None else None
    existing = (
        tool_runtime_state.replacement_for_call(call_id)
        if tool_runtime_state is not None
        else None
    )
    if existing is not None:
        if (
            existing.persisted
            and existing.reference_id is not None
            and tool_runtime_state is not None
        ):
            reference = tool_runtime_state.reference_for_id(existing.reference_id)
            if reference is not None:
                payload = reference.to_payload()
                serialized_payload = _serialize_json(payload)
                return PreparedToolResult(
                    event_output=payload,
                    model_output=payload,
                    original_char_count=existing.original_char_count,
                    model_char_count=len(serialized_payload),
                    serialized_model_output=serialized_payload,
                    reference=reference,
                )
        if model_projection is None:
            model_output = project_tool_model_output(output, tool_def)
            serialized_output = _serialize_json(model_output)
        else:
            model_output, serialized_output = model_projection
        return PreparedToolResult(
            event_output=output,
            model_output=model_output,
            original_char_count=existing.original_char_count,
            model_char_count=len(serialized_output),
            serialized_model_output=serialized_output,
        )

    if original_char_count is None:
        original_char_count = len(_serialize_json(output))
    never_persist = results.never_persist if results is not None else False
    persist_above_chars = results.persist_above_chars if results is not None else None
    fetch_tool_name = (
        results.fetch_tool_name if results is not None else "tool_result_fetch"
    )
    reference_kind = results.reference_kind if results is not None else "json_ref"
    if model_projection is None:
        model_facing = project_tool_model_output(output, tool_def)
        serialized_model = _serialize_json(model_facing)
    else:
        model_facing, serialized_model = model_projection
    model_size = len(serialized_model)

    should_persist = False
    replacement_reason: str | None = None
    if not never_persist and tool_result_store is not None:
        if persist_above_chars is not None and model_size > persist_above_chars:
            should_persist = True
            replacement_reason = "persist_above_chars"
        elif (
            aggregate_budget_chars is not None
            and current_turn_chars + model_size > aggregate_budget_chars
        ):
            should_persist = True
            replacement_reason = "aggregate_budget"

    if should_persist and tool_result_store is not None:
        reference = tool_result_store.persist(
            session_id=session_id or "sessionless",
            call_id=call_id,
            tool_name=tool_name,
            output=model_facing,
            summary=summary,
            reference_kind=reference_kind,
            fetch_tool_name=fetch_tool_name,
            serialized_output=serialized_model,
            preview_projector=(
                results.preview_projector
                if results
                and not (isinstance(model_facing, dict) and model_facing.get("error"))
                else None
            ),
            payload_budget=(
                max(0, aggregate_budget_chars - current_turn_chars)
                if aggregate_budget_chars is not None
                else None
            ),
        )
        payload = reference.to_payload()
        serialized_payload = _serialize_json(payload)
        model_char_count = len(serialized_payload)
        if tool_runtime_state is not None and replacement_reason is not None:
            tool_runtime_state.record_reference(
                call_id=call_id,
                tool_name=tool_name,
                original_char_count=original_char_count,
                model_char_count=model_char_count,
                reference=reference,
                replacement_reason=replacement_reason,
            )
        return PreparedToolResult(
            event_output=output,
            model_output=payload,
            original_char_count=original_char_count,
            model_char_count=model_char_count,
            serialized_model_output=serialized_payload,
            reference=reference,
        )

    if tool_runtime_state is not None:
        tool_runtime_state.record_passthrough(
            call_id=call_id,
            tool_name=tool_name,
            original_char_count=original_char_count,
            model_char_count=model_size,
        )
    return PreparedToolResult(
        event_output=output,
        model_output=model_facing,
        original_char_count=original_char_count,
        model_char_count=model_size,
        serialized_model_output=serialized_model,
    )


__all__ = [
    "FileToolResultStore",
    "PreparedToolResult",
    "ToolResultFetchView",
    "build_tool_result_preview",
    "prepare_tool_result",
    "project_model_output",
    "project_tool_model_output",
]
