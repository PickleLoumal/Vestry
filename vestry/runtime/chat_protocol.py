"""Canonical Codex v2 chat records and wire projection.

This Module is the only Adapter from Vestry rollout events to the chat
protocol.  Runtime events remain useful for accounting and product sidecars,
but the main transcript is persisted and replayed exclusively through
``ChatProtocolRecord``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from pydantic import ValidationError

from vestry.attribution.history import (
    upgrade_persisted_answer_payload,
    upgrade_persisted_frontier_event,
)
from vestry.logging import get_logger
from vestry.runtime.chat_protocol_error import project_codex_turn_error
from vestry.runtime.chat_run_events import (
    ITEM_KIND_ATTRIBUTION_FRONTIER,
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ITEM_KIND_THREAD_ITEM,
    ChatRunEventRecord,
    is_invalid_event_value,
)
from vestry.runtime.chat_turn_control import (
    ChatProtocolRecord,
    ChatProtocolRecordWrite,
    ChatTurn,
    ChatTurnControl,
    ChatTurnControlError,
    ChatTurnStatus,
    ProtocolRecordKind,
)
from vestry.runtime.contracts import FinalResponseIdentity

_SIDECAR_METHODS = {
    "work_update": "vestry/work/update",
    "work_activity": "vestry/work/activity",
    "context_window_usage": "vestry/contextWindow/usageUpdated",
    "retrieval": "vestry/retrieval",
    "tool_permission_request": "vestry/toolPermission/requested",
    "tool_permission_resolved": "vestry/toolPermission/resolved",
    "tool_result": "vestry/tool/result",
    "evidence_frontier_updated": "vestry/evidence/frontierUpdated",
    "financial_mission_updated": "vestry/financialMission/updated",
    "verification": "vestry/verification/updated",
    "answer_document": "vestry/answer/document",
    "artifact": "vestry/artifact/created",
}

_ASSISTANT_MESSAGE_PHASES = {"commentary", "final_answer"}


def _required_assistant_phase(
    payload: dict[str, Any],
    *,
    event_name: str,
    item_id: str,
) -> str | None:
    phase = payload.get("phase")
    if (
        "phase" in payload
        and phase is None
        and (
            event_name in {"assistant_message_started", "assistant_message_delta"}
            or payload.get("status") == "retracted"
        )
    ):
        return None
    if phase not in _ASSISTANT_MESSAGE_PHASES:
        raise ChatTurnControlError(
            "INVALID_ASSISTANT_MESSAGE_PHASE",
            f"{event_name} requires phase commentary or final_answer",
            data={"itemId": item_id, "event": event_name},
        )
    return str(phase)


def _required_final_response_identity(
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        identity = FinalResponseIdentity.model_validate(
            payload.get("final_response_identity"),
            strict=True,
        )
    except ValidationError as exc:
        raise ChatTurnControlError(
            "INVALID_FINAL_RESPONSE_IDENTITY",
            f"{payload.get('event', 'answer_document')} requires "
            "a complete final response identity",
            data={"event": payload.get("event", "answer_document")},
        ) from exc
    return {
        key: value
        for key, value in identity.model_dump(mode="json").items()
        if key not in {"native_provider", "provider_item"}
    }


def _at_ms(record: ChatRunEventRecord) -> int:
    created_at = record.created_at or datetime.now(UTC)
    return int(created_at.timestamp() * 1000)


def reasoning_delta_channel(summary_index: int | None) -> tuple[str, dict[str, int]]:
    if summary_index is not None:
        return "item/reasoning/summaryTextDelta", {"summaryIndex": summary_index}
    return "item/reasoning/textDelta", {"contentIndex": 0}


def _record_write(
    record: ChatRunEventRecord,
    *,
    offset: int,
    record_kind: ProtocolRecordKind,
    payload: dict[str, Any],
    context_only: bool = False,
) -> ChatProtocolRecordWrite:
    return ChatProtocolRecordWrite(
        source_key=f"rollout:{record.run_id}:{record.item_kind}:{offset}",
        source_sequence=record.global_seq,
        record_kind=record_kind,
        payload=payload,
        context_only=context_only,
        created_at=record.created_at,
    )


def model_context_marker(record: ChatRunEventRecord) -> ChatProtocolRecordWrite:
    return _record_write(
        record,
        offset=0,
        record_kind="context_marker",
        payload={"markerKind": record.item_kind, "item": dict(record.event)},
        context_only=True,
    )


def _sidecar_write(
    record: ChatRunEventRecord,
    *,
    offset: int,
    method: str,
) -> ChatProtocolRecordWrite:
    # Public sidecars retain runtime fields and final identity coordinates.
    # Native provider history belongs to the durable model transcript only.
    params = {key: value for key, value in record.event.items() if key != "event"}
    if method == "vestry/answer/document":
        params["final_response_identity"] = _required_final_response_identity(
            record.event
        )
    return _record_write(
        record,
        offset=offset,
        record_kind="sidecar",
        payload={"method": method, "params": params},
    )


def _terminal_financial_mission_write(
    record: ChatRunEventRecord,
    *,
    offset: int,
) -> ChatProtocolRecordWrite | None:
    """Project the Mission state committed atomically with a Chat terminal."""

    projection = record.event.get("financial_mission")
    if not isinstance(projection, dict):
        return None
    return _record_write(
        record,
        offset=offset,
        record_kind="sidecar",
        payload={
            "method": "vestry/financialMission/updated",
            "params": {
                "run_id": record.run_id,
                "sequence": record.seq,
                "node": "mission",
                "mission": projection,
                "cause_call_id": None,
            },
        },
    )


def _project_work_item(item: dict[str, Any]) -> dict[str, Any]:
    if item.get("type") != "dynamicToolCall":
        return item
    display = item.get("display")
    if (
        isinstance(display, dict)
        and not display.get("group_title")
        and display.get("capability_kind")
    ):
        from vestry.orchestrator.tool_display import work_group_title

        title = work_group_title(display.get("group", ""), display["capability_kind"])
        item = {**item, "display": {**display, "group_title": title}}
    if (item.get("tool") == "vql_query" and item.get("status") == "failed"
            and (item.get("outcome") or {}).get("response_action") == "repair_call"
            and (item.get("display") or {}).get("hidden")):
        item = {**item, "display": {**item["display"], "hidden": False}}
    if item.get("tool") != "update_running_summary":
        return item
    from vestry.runtime.contracts import ToolActivityTitle

    arguments = item.get("arguments")
    labels = arguments.get("labels") if isinstance(arguments, dict) else None
    # Two legacy headings have defined roles. Three strings are ambiguous in
    # recorded sessions: retain the boundary and use the actual operation title.
    if isinstance(labels, list) and len(labels) == 2:
        arguments = {"running": labels[0]}
    try:
        title = ToolActivityTitle.model_validate(
            {
                "running": arguments.get("running")
                if isinstance(arguments, dict)
                else None
            }
        ).model_dump()
    except ValueError:
        title = {}
    return {**item, "arguments": title}


def _dynamic_tool_item(payload: dict[str, Any]) -> dict[str, Any] | None:
    call_id = payload.get("call_id")
    tool_name = payload.get("tool_name")
    if not isinstance(call_id, str) or not isinstance(tool_name, str):
        return None
    return {
        "type": "dynamicToolCall",
        "id": payload.get("item_id") or call_id,
        "callId": call_id,
        "namespace": None,
        "tool": tool_name,
        "arguments": payload.get("arguments") or {},
        "status": "inProgress",
        "contentItems": None,
        "success": None,
        "durationMs": None,
        "display": payload.get("display"),
        "executionGroup": payload.get("execution_group"),
    }


def _context_compaction_item(payload: dict[str, Any]) -> dict[str, Any] | None:
    item_id = payload.get("item_id")
    status = payload.get("status")
    if not isinstance(item_id, str) or status not in {
        "started",
        "completed",
        "failed",
    }:
        return None
    source = payload.get("source")
    return {
        "type": "contextCompaction",
        "id": item_id,
        "source": source if source in {"automatic", "manual"} else "automatic",
        "status": {
            "started": "inProgress",
            "completed": "completed",
            "failed": "failed",
        }[status],
        "durationMs": payload.get("duration_ms"),
    }


def _turn_wire_for_event(turn: ChatTurn, event: dict[str, Any]) -> dict[str, Any]:
    if event["event"] == "run_started":
        turn = replace(
            turn,
            status=ChatTurnStatus.IN_PROGRESS,
            error=None,
            completed_at=None,
            interrupt_requested=False,
        )
    wire = turn.wire(items=(), items_view="notLoaded")
    if event.get("analysis_outcomes") is not None:
        wire["analysisOutcomes"] = event["analysis_outcomes"]
    return wire


logger = get_logger(__name__)


class ProjectionRejection(ValueError):
    """A durable rollout source cannot be represented on the chat protocol."""

    code = "CHAT_PROTOCOL_PROJECTION_REJECTED"


def _rejects_source(exc: Exception) -> bool:
    return is_invalid_event_value(exc) or (
        isinstance(exc, ChatTurnControlError)
        and exc.code
        in {"INVALID_ASSISTANT_MESSAGE_PHASE", "INVALID_FINAL_RESPONSE_IDENTITY"}
    )


class ChatProtocolProjector:
    """Persist canonical records and render the identical live/replay wire."""

    def __init__(
        self, turn_control: ChatTurnControl, *, analysis_outcomes=None
    ) -> None:
        self._turn_control = turn_control
        self._analysis_outcomes = analysis_outcomes

    async def _project_or_record_rejection(
        self,
        record: ChatRunEventRecord,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[ChatProtocolRecord, ...]:
        try:
            return await self.project(record, user_id=user_id, thread_id=thread_id)
        except Exception as exc:
            if (
                record.user_id != user_id
                or record.session_id != thread_id
                or not _rejects_source(exc)
            ):
                raise
            message = f"Chat event {record.global_seq} could not be projected."
            logger.error(
                "chat_protocol_projection_rejected",
                run_id=record.run_id,
                global_seq=record.global_seq,
                exc_info=True,
            )
            writes = [
                _record_write(
                    record,
                    offset=0,
                    record_kind="error",
                    payload={
                        "error": project_codex_turn_error(
                            None, fallback_message=message
                        ),
                        "projectionRejected": True,
                        "willRetry": False,
                    },
                )
            ]
            if record.event.get("event") in {
                "run_failed",
                "run_completed",
                "run_interrupted",
            }:
                turn = await self._turn_control.get_turn(
                    user_id=user_id, thread_id=thread_id, turn_id=record.run_id
                )
                if turn is None:
                    raise ChatTurnControlError(
                        "TURN_NOT_FOUND", "terminal source has no owning turn"
                    ) from exc
                writes.append(
                    _record_write(
                        record,
                        offset=1,
                        record_kind="turn_completed",
                        payload={"turn": _turn_wire_for_event(turn, record.event)},
                    )
                )
            return await self._turn_control.append_protocol_records(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=record.run_id,
                records=tuple(writes),
            )

    async def check_resume(self, *, user_id: str, thread_id: str, run_id: str) -> None:
        errors = await self._turn_control.protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            turn_ids=(run_id,),
            record_kinds=("error",),
        )
        for error in errors:
            if error.payload.get("projectionRejected"):
                raise ProjectionRejection(error.payload["error"]["message"])

    async def project_batch(
        self,
        records: list[ChatRunEventRecord],
        *,
        user_id: str,
        thread_id: str,
    ) -> list[tuple[ChatRunEventRecord, tuple[ChatProtocolRecord, ...]]]:
        """Commit adjacent deltas together, keeping lifecycle reads ordered.

        Completion reads the preceding persisted deltas to assemble the item.
        Flush those deltas before projecting a completion or another structural
        event; don't change source identities, replay order or text boundaries.
        """
        projected = []
        for (_, is_delta), group in groupby(
            records,
            key=lambda record: (
                record.run_id,
                record.item_kind == ITEM_KIND_EMITTED_EVENT
                and record.event.get("event")
                in {"reasoning_delta", "assistant_message_delta"},
            ),
        ):
            batch = list(group)
            if is_delta and len(batch) > 1:
                try:
                    projected.extend(
                        await self._project_deltas(
                            batch, user_id=user_id, thread_id=thread_id
                        )
                    )
                    continue
                except Exception as exc:
                    if not _rejects_source(exc):
                        raise
                    # The atomic batch was rejected. Resolve each source independently.
            for record in batch:
                canonical = await self._project_or_record_rejection(
                    record, user_id=user_id, thread_id=thread_id
                )
                projected.append((record, canonical))
        return projected

    async def _project_deltas(
        self, group: list[ChatRunEventRecord], *, user_id: str, thread_id: str
    ) -> list[tuple[ChatRunEventRecord, tuple[ChatProtocolRecord, ...]]]:
        pending = [
            (
                record,
                await self._record_writes(record, user_id=user_id, thread_id=thread_id),
            )
            for record in group
        ]
        writes = tuple(write for _, items in pending for write in items)
        canonical = (
            await self._turn_control.append_protocol_records(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=pending[0][0].run_id,
                records=writes,
            )
            if writes
            else ()
        )
        by_source = {
            (item.source_key, item.source_sequence): item for item in canonical
        }
        return [
            (
                record,
                tuple(
                    by_source[(write.source_key, write.source_sequence)]
                    for write in items
                ),
            )
            for record, items in pending
        ]

    async def project(
        self,
        record: ChatRunEventRecord,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[ChatProtocolRecord, ...]:
        writes = await self._record_writes(
            record,
            user_id=user_id,
            thread_id=thread_id,
        )
        if not writes:
            return ()
        return await self._turn_control.append_protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            turn_id=record.run_id,
            records=writes,
        )

    async def _record_writes(
        self,
        record: ChatRunEventRecord,
        *,
        user_id: str,
        thread_id: str,
    ) -> tuple[ChatProtocolRecordWrite, ...]:
        at_ms = _at_ms(record)
        payload = record.event

        if record.item_kind in {
            ITEM_KIND_RESPONSE_ITEM,
            ITEM_KIND_CONTEXT_CHECKPOINT,
            ITEM_KIND_ATTRIBUTION_FRONTIER,
        }:
            return (model_context_marker(record),)

        if record.item_kind == ITEM_KIND_THREAD_ITEM:
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_started",
                    payload={"item": dict(payload), "atMs": at_ms},
                ),
                _record_write(
                    record,
                    offset=1,
                    record_kind="item_completed",
                    payload={"item": dict(payload), "atMs": at_ms},
                ),
            )
        if record.item_kind != ITEM_KIND_EMITTED_EVENT:
            return ()

        event_name = payload.get("event")
        if event_name == "stream_error":
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="error",
                    payload={
                        "error": project_codex_turn_error(
                            payload.get("error")
                            if isinstance(payload.get("error"), dict)
                            else None,
                            fallback_message=str(
                                payload.get("message") or "Chat turn failed"
                            ),
                        ),
                        "willRetry": True,
                    },
                ),
            )
        if event_name in {
            "run_started",
            "run_completed",
            "run_interrupted",
            "run_failed",
        }:
            turn = await self._turn_control.get_turn(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=record.run_id,
            )
            if turn is None:
                raise ChatTurnControlError(
                    "TURN_NOT_FOUND",
                    "persisted lifecycle event has no matching turn",
                    data={"turnId": record.run_id},
                )
            terminal = event_name != "run_started"
            writes: list[ChatProtocolRecordWrite] = []
            if (
                event_name == "run_failed"
                and (payload.get("error") or {}).get("code") != ProjectionRejection.code
            ):
                writes.append(
                    _record_write(
                        record,
                        offset=0,
                        record_kind="error",
                        payload={
                            "error": project_codex_turn_error(
                                payload.get("error")
                                if isinstance(payload.get("error"), dict)
                                else None,
                                fallback_message=str(
                                    payload.get("message") or "Chat turn failed"
                                ),
                            ),
                            "willRetry": False,
                        },
                    )
                )
            turn_wire = _turn_wire_for_event(turn, payload)
            writes.append(
                _record_write(
                    record,
                    offset=1 if event_name == "run_failed" else 0,
                    record_kind="turn_completed" if terminal else "turn_started",
                    payload={"turn": turn_wire},
                )
            )
            if terminal:
                writes.append(
                    _record_write(
                        record,
                        offset=2 if event_name == "run_failed" else 1,
                        record_kind="context_marker",
                        payload={
                            "markerKind": ITEM_KIND_EMITTED_EVENT,
                            "item": {
                                k: v
                                for k, v in payload.items()
                                if k != "analysis_outcomes"
                            },
                        },
                        context_only=True,
                    )
                )
            mission_write = _terminal_financial_mission_write(
                record,
                offset=(3 if event_name == "run_failed" else 2),
            )
            if mission_write is not None:
                writes.append(mission_write)
            return tuple(writes)

        if event_name == "reasoning_window_started":
            item_id = payload.get("window_id")
            if not isinstance(item_id, str):
                return ()
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_started",
                    payload={
                        "item": {
                            "type": "reasoning",
                            "id": item_id,
                            "summary": [],
                            "content": [],
                        },
                        "atMs": at_ms,
                    },
                ),
            )

        if event_name == "reasoning_delta":
            item_id = payload.get("window_id")
            delta = payload.get("delta")
            if not isinstance(item_id, str) or not isinstance(delta, str):
                return ()
            method, index = reasoning_delta_channel(payload.get("summary_index"))
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_delta",
                    payload={
                        "method": method,
                        "itemId": item_id,
                        **index,
                        "delta": delta,
                        **(
                            {"textOffset": payload["text_offset"]}
                            if payload.get("text_offset") is not None
                            else {}
                        ),
                    },
                ),
            )

        if event_name == "reasoning_window_completed":
            item_id = payload.get("window_id")
            if not isinstance(item_id, str):
                return ()
            retracted = payload.get("finish_reason") == "content_filter"
            text = "" if retracted else payload.get("text")
            if text is None:
                # Historical rollouts persisted deltas instead of completion
                # text. New resident streams supply the full item once here.
                text = await self._item_text(
                    user_id=user_id,
                    thread_id=thread_id,
                    turn_id=record.run_id,
                    item_id=item_id,
                    delta_method="item/reasoning/textDelta",
                )
            summary_parts = () if retracted else payload.get("summary_parts") or ()
            if payload.get("status") != "completed" and not retracted:
                # Preserve partial text without fabricating item completion.
                parts = [(None, text)] if text or not summary_parts else []
                parts.extend(summary_parts)
                writes = []
                for offset, (summary_index, delta) in enumerate(parts):
                    method, index = reasoning_delta_channel(summary_index)
                    writes.append(
                        _record_write(
                            record,
                            offset=offset,
                            record_kind="item_delta",
                            payload={
                                "method": method,
                                "itemId": item_id,
                                **index,
                                "delta": delta,
                                "textOffset": 0,
                            },
                        )
                    )
                return tuple(writes)
            summaries = dict(summary_parts)
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_completed",
                    payload={
                        "item": {
                            "type": "reasoning",
                            "id": item_id,
                            "summary": [
                                summaries.get(index, "")
                                for index in range(max(summaries, default=-1) + 1)
                            ],
                            **({"summaryRetracted": True} if retracted else {}),
                            "content": [text] if text else [],
                        },
                        "atMs": at_ms,
                    },
                ),
            )

        if event_name == "assistant_message_started":
            item_id = payload.get("item_id")
            if not isinstance(item_id, str):
                return ()
            phase = _required_assistant_phase(
                payload,
                event_name="assistant_message_started",
                item_id=item_id,
            )
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_started",
                    payload={
                        "item": {
                            "type": "agentMessage",
                            "id": item_id,
                            "text": "",
                            "phase": phase,
                            "memoryCitation": None,
                        },
                        "atMs": at_ms,
                    },
                ),
            )

        if event_name == "assistant_message_delta":
            item_id = payload.get("item_id")
            delta = payload.get("delta")
            if not isinstance(item_id, str) or not isinstance(delta, str):
                return ()
            _required_assistant_phase(
                payload,
                event_name="assistant_message_delta",
                item_id=item_id,
            )
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_delta",
                    payload={
                        "method": "item/agentMessage/delta",
                        "itemId": item_id,
                        "delta": delta,
                        **(
                            {"textOffset": payload["text_offset"]}
                            if payload.get("text_offset") is not None
                            else {}
                        ),
                    },
                ),
            )

        if event_name == "assistant_message":
            item_id = payload.get("item_id")
            text = payload.get("text")
            if not isinstance(item_id, str) or not isinstance(text, str):
                return ()
            phase = _required_assistant_phase(
                payload,
                event_name="assistant_message",
                item_id=item_id,
            )
            # Final started items reserve identity with empty text; the
            # collector keeps their draft private. Verified AnswerDocument
            # publication owns the authoritative final completion.
            status = payload.get("status", "completed")
            if status != "retracted" and phase != "commentary":
                return ()
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_completed",
                    payload={
                        "item": {
                            "type": "agentMessage",
                            "id": item_id,
                            "text": text,
                            "phase": phase,
                            "status": status,
                            "memoryCitation": payload.get("memory_citation"),
                        },
                        "atMs": at_ms,
                    },
                ),
            )

        if event_name == "tool_call":
            item = _dynamic_tool_item(payload)
            if item is None:
                return ()
            item["startedAtMs"] = at_ms
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_started",
                    payload={"item": item, "atMs": at_ms},
                ),
            )

        if event_name == "context_compaction" or (
            event_name == "work_activity"
            and payload.get("activity_key") == "context_compaction"
        ):
            item = _context_compaction_item(payload)
            if item is None:
                return ()
            started = payload.get("status") == "started"
            return (
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_started" if started else "item_completed",
                    payload={"item": item, "atMs": at_ms},
                ),
            )

        if event_name == "tool_result":
            call_id = payload.get("call_id")
            if not isinstance(call_id, str):
                return ()
            item = await self._started_item(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=record.run_id,
                item_id=str(payload.get("item_id") or call_id),
            ) or _dynamic_tool_item(payload)
            if item is None:
                return ()
            success = payload.get("status") == "success"
            summary = payload.get("summary")
            item.update(
                {
                    "callId": call_id,
                    "status": "completed" if success else "failed",
                    "contentItems": (
                        [{"type": "inputText", "text": summary}]
                        if isinstance(summary, str) and summary
                        else None
                    ),
                    "success": success,
                    "durationMs": payload.get("duration_ms"),
                    "display": payload.get("display"),
                    "executionGroup": payload.get("execution_group")
                    or item.get("executionGroup"),
                    "output": payload.get("output"),
                    "artifacts": payload.get("artifacts", []),
                    "outcome": payload.get("outcome"),
                    "summary": summary,
                }
            )
            writes = [
                _record_write(
                    record,
                    offset=0,
                    record_kind="item_completed",
                    payload={"item": item, "atMs": at_ms},
                )
            ]
            return tuple(writes)

        if event_name == "answer_document":
            identity = _required_final_response_identity(payload)
            attribution = payload.get("attribution")
            if (
                record.user_id != user_id
                or record.session_id != thread_id
                or payload.get("run_id") != record.run_id
                or not isinstance(attribution, dict)
                or attribution.get("run_id") != record.run_id
                or attribution.get("session_id") != record.session_id
            ):
                raise ChatTurnControlError(
                    "INVALID_FINAL_RESPONSE_IDENTITY",
                    "Answer document does not identify its authoring session and turn",
                )
            document = payload.get("document")
            text = document.get("plain_text") if isinstance(document, dict) else None
            if not isinstance(text, str):
                return ()
            item_id = identity["item_id"]
            started_item = await self._started_item(
                user_id=user_id,
                thread_id=thread_id,
                turn_id=record.run_id,
                item_id=item_id,
                exclude_source_sequence=record.global_seq,
            )
            item = {
                "type": "agentMessage",
                "id": item_id,
                "text": text,
                "phase": "final_answer",
                "memoryCitation": identity.get("memory_citation"),
            }
            writes: list[ChatProtocolRecordWrite] = []
            if started_item is None:
                started_item = {**item, "text": ""}
                writes.append(
                    _record_write(
                        record,
                        offset=0,
                        record_kind="item_started",
                        payload={"item": started_item, "atMs": at_ms},
                    )
                )
            writes.extend(
                (
                    _record_write(
                        record,
                        offset=1,
                        record_kind="item_completed",
                        payload={"item": item, "atMs": at_ms},
                    ),
                    _sidecar_write(
                        record,
                        offset=2,
                        method=_SIDECAR_METHODS["answer_document"],
                    ),
                )
            )
            return tuple(writes)
        sidecar_method = _SIDECAR_METHODS.get(str(event_name))
        if sidecar_method is not None:
            return (_sidecar_write(record, offset=0, method=sidecar_method),)
        return ()

    async def _item_text(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        item_id: str,
        delta_method: str,
    ) -> str:
        records = await self._turn_control.protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            turn_ids=(turn_id,),
            include_context=False,
            record_kinds=("item_delta",),
            item_id=item_id,
        )
        return "".join(
            str(record.payload.get("delta"))
            for record in records
            if record.record_kind == "item_delta"
            and record.payload.get("method") == delta_method
            and record.payload.get("itemId") == item_id
            and isinstance(record.payload.get("delta"), str)
        )

    async def _started_item(
        self,
        *,
        user_id: str,
        thread_id: str,
        turn_id: str,
        item_id: str,
        exclude_source_sequence: int | None = None,
    ) -> dict[str, Any] | None:
        records = await self._turn_control.protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            turn_ids=(turn_id,),
            include_context=False,
            record_kinds=("item_started",),
            item_id=item_id,
        )
        for record in reversed(records):
            item = record.payload.get("item")
            if (
                record.record_kind == "item_started"
                and record.source_sequence != exclude_source_sequence
                and isinstance(item, dict)
                and item.get("id") == item_id
            ):
                return dict(item)
        return None

    async def replay_snapshot(
        self,
        *,
        user_id: str,
        thread_id: str,
        limit: int | None = None,
        before_sequence: int | None = None,
    ):
        return await self._turn_control.replay_snapshot(
            user_id=user_id,
            thread_id=thread_id,
            limit=limit,
            before_sequence=before_sequence,
        )

    async def replay_pages(
        self,
        *,
        user_id: str,
        thread_id: str,
        after_sequence: int = 0,
        through_sequence: int | None = None,
        turn_ids: Sequence[str] | None = None,
    ):
        async for page in self._turn_control.history_record_pages(
            user_id=user_id,
            thread_id=thread_id,
            after_sequence=after_sequence,
            through_sequence=through_sequence,
            turn_ids=turn_ids,
        ):
            yield await self._hydrate_archived_turns(
                page, user_id=user_id, thread_id=thread_id
            )

    async def _hydrate_archived_turns(self, records, *, user_id, thread_id):
        missing = [
            r
            for r in records
            if r.record_kind == "turn_completed"
            and "analysisOutcomes" not in r.payload["turn"]
        ]
        if not missing or self._analysis_outcomes is None:
            return records
        outcomes = await self._analysis_outcomes(
            user_id=user_id,
            thread_id=thread_id,
            turn_ids=tuple(r.turn_id for r in missing),
        )
        return tuple(
            replace(
                r,
                payload={
                    **r.payload,
                    "turn": {
                        **r.payload["turn"],
                        "analysisOutcomes": outcomes[r.turn_id],
                    },
                },
            )
            if r.record_kind == "turn_completed" and r.turn_id in outcomes
            else r
            for r in records
        )

    async def replay(
        self,
        *,
        user_id: str,
        thread_id: str,
        after_sequence: int = 0,
    ) -> tuple[ChatProtocolRecord, ...]:
        records = await self._turn_control.protocol_records(
            user_id=user_id,
            thread_id=thread_id,
            after_sequence=after_sequence,
            include_context=False,
        )
        records = await self._hydrate_archived_turns(
            records, user_id=user_id, thread_id=thread_id
        )
        return records if after_sequence else compact_protocol_records(records)


def compact_protocol_records(
    records: Sequence[ChatProtocolRecord],
) -> tuple[ChatProtocolRecord, ...]:
    # Cold history needs each item's terminal snapshot, not its token-by-
    # token animation. Keep unfinished items verbatim, including interrupted
    # reasoning, and leave cursor-based reconnects on the live event path.
    # A completed item owns authoritative text; transient prefixes do not
    # override it. Ambiguous legacy lifecycles remain in original order.
    starts: dict[tuple[str, str], dict[str, Any]] = {}
    completions: set[tuple[str, str]] = set()
    unsafe: set[tuple[str, str]] = set()

    def same_or_resolved_phase(started: dict[str, Any], item: dict[str, Any]) -> bool:
        return started.get("phase") == item.get("phase") or (
            started.get("type") == "agentMessage"
            and "phase" in started
            and started["phase"] is None
            and item.get("phase") in _ASSISTANT_MESSAGE_PHASES
        )

    for record in records:
        item = record.payload.get("item")
        if record.record_kind == "item_started" and isinstance(item, dict):
            if isinstance(item.get("id"), str):
                key = (record.turn_id, item["id"])
                if key in starts or (
                    item.get("type") == "agentMessage" and item.get("text")
                ):
                    unsafe.add(key)
                starts[key] = item
        elif record.record_kind == "item_completed" and isinstance(item, dict):
            if isinstance(item.get("id"), str):
                key = (record.turn_id, item["id"])
                started = starts.get(key)
                if (
                    key in completions
                    or started is None
                    or started.get("type") != item.get("type")
                    or not same_or_resolved_phase(started, item)
                ):
                    unsafe.add(key)
                completions.add(key)
        elif (
            record.record_kind == "item_delta"
            and record.payload.get("method") == "item/agentMessage/delta"
        ):
            item_id = record.payload.get("itemId")
            if isinstance(item_id, str) and (record.turn_id, item_id) not in starts:
                unsafe.add((record.turn_id, item_id))
    completed_items: dict[tuple[str, str], dict[str, Any]] = {}
    replay: list[ChatProtocolRecord] = []
    for record in reversed(records):
        item = record.payload.get("item")
        if record.record_kind == "item_completed" and isinstance(item, dict):
            item_id = item.get("id")
            if isinstance(item_id, str):
                key = (record.turn_id, item_id)
                started = starts.get(key)
                if (
                    started is None
                    or started.get("type") != item.get("type")
                    or not same_or_resolved_phase(started, item)
                ):
                    unsafe.add(key)
                if key not in unsafe:
                    completed_items[key] = item
        delta_item_id = record.payload.get("itemId")
        if record.record_kind == "item_delta" and isinstance(delta_item_id, str):
            seal = completed_items.get((record.turn_id, delta_item_id))
            if seal is not None and (
                record.payload.get("method") != "item/reasoning/summaryTextDelta"
                or seal.get("summaryRetracted")
                or any(seal.get("summary") or ())
            ):
                continue
        replay.append(record)
    return tuple(reversed(replay))


def protocol_record_notification(record: ChatProtocolRecord) -> dict[str, Any] | None:
    """Render one durable record as a sequenced Codex v2 notification."""

    if record.context_only or record.record_kind == "context_marker":
        return None
    payload = dict(record.payload)
    method: str
    if record.record_kind == "turn_started":
        method = "turn/started"
        params = {"threadId": record.thread_id, "turn": payload["turn"]}
    elif record.record_kind == "turn_completed":
        method = "turn/completed"
        params = {"threadId": record.thread_id, "turn": payload["turn"]}
    elif record.record_kind == "item_started":
        method = "item/started"
        params = {"item": _project_work_item(payload["item"]), "startedAtMs": payload["atMs"]}
    elif record.record_kind == "item_completed":
        method = "item/completed"
        params = {"item": _project_work_item(payload["item"]), "completedAtMs": payload["atMs"]}
    elif record.record_kind == "item_delta":
        method = str(payload.pop("method"))
        params = payload
    elif record.record_kind == "error":
        method = "error"
        params = {
            "error": payload["error"],
            "willRetry": bool(payload["willRetry"]),
        }
    elif record.record_kind == "sidecar":
        method = str(payload["method"])
        params = dict(payload["params"])
        if method == "vestry/answer/document":
            params = upgrade_persisted_answer_payload(params)
            # Attribution identifies where the answer was authored; a fork
            # inherits that immutable graph. Delivery membership comes from
            # the authenticated, thread-owned record, never from its payload.
            if (
                params.get("run_id") != record.turn_id
                or params.get("attribution", {}).get("run_id") != record.turn_id
            ):
                raise ChatTurnControlError(
                    "INVALID_FINAL_RESPONSE_IDENTITY",
                    "Answer document does not identify its owning turn",
                )
            return {
                "method": method,
                "params": params,
                "seq": record.sequence,
                "scope": {"threadId": record.thread_id, "turnId": record.turn_id},
            }
        elif method == "vestry/work/activity" and params.get("activity_key") == "web_search":
            # Old journals already contain the full native action. Restore its
            # registry-owned work surface when delivering that same receipt.
            metadata = params.get("metadata") or {}
            display = metadata.get("display") or {}
            if not display.get("group_title") and params.get("status") in {"started", "completed", "failed"}:
                from vestry.orchestrator.tools_web import native_web_work_display

                params["metadata"] = {**metadata, "display": {**display, **native_web_work_display(params["status"])}}
        elif method == "vestry/evidence/frontierUpdated":
            params = upgrade_persisted_frontier_event(params)
        return {"method": method, "params": params, "seq": record.sequence}
    else:
        return None
    if record.record_kind not in {"turn_started", "turn_completed"}:
        params.update({"threadId": record.thread_id, "turnId": record.turn_id})
    return {"method": method, "params": params, "seq": record.sequence}


def _append_text_delta(previous: str, delta: str, offset: int | None) -> str:
    if offset is None:
        return previous + delta
    covered = len(previous.encode("utf-16-le")) // 2 - offset
    return previous + delta.encode("utf-16-le")[max(0, covered) * 2 :].decode(
        "utf-16-le"
    )


def fold_protocol_items(
    records: tuple[ChatProtocolRecord, ...],
) -> tuple[dict[str, Any], ...]:
    """Fold canonical item lifecycles without inventing terminal state."""

    order: list[str] = []
    items: dict[str, dict[str, Any]] = {}
    for record in records:
        payload = record.payload
        if record.record_kind in {"item_started", "item_completed"}:
            item = payload.get("item")
            item_id = item.get("id") if isinstance(item, dict) else None
            if not isinstance(item_id, str):
                continue
            previous = items.get(item_id)
            if (
                item.get("type") == "reasoning"
                and not item.get("summaryRetracted")
                and previous
                and any(previous.get("summary") or ())
                and not any(item.get("summary") or ())
            ):
                item = {**item, "summary": previous["summary"]}
            if item_id not in items:
                order.append(item_id)
            items[item_id] = dict(_project_work_item(item))
            continue
        if record.record_kind != "item_delta":
            continue
        item_id = payload.get("itemId")
        if not isinstance(item_id, str):
            continue
        item = items.get(item_id)
        if item is None or item.get("summaryRetracted"):
            continue
        delta = payload.get("delta")
        if not isinstance(delta, str):
            continue
        method = payload.get("method")
        if method == "item/agentMessage/delta":
            item["text"] = _append_text_delta(
                str(item.get("text") or ""), delta, payload.get("textOffset")
            )
        elif method == "item/reasoning/textDelta":
            content = list(item.get("content") or [])
            content_index = int(payload.get("contentIndex") or 0)
            while len(content) <= content_index:
                content.append("")
            content[content_index] = _append_text_delta(
                content[content_index], delta, payload.get("textOffset")
            )
            item["content"] = content
        elif method == "item/reasoning/summaryTextDelta":
            summary = list(item.get("summary") or [])
            summary_index = int(payload.get("summaryIndex") or 0)
            while len(summary) <= summary_index:
                summary.append("")
            summary[summary_index] = _append_text_delta(
                summary[summary_index], delta, payload.get("textOffset")
            )
            item["summary"] = summary
    return tuple(items[item_id] for item_id in order)


__all__ = [
    "ChatProtocolProjector",
    "fold_protocol_items",
    "protocol_record_notification",
]
