from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator.langgraph.types import thaw_json_object
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolPermission,
)
from vestry.runtime.contracts import (
    RuntimeStreamEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PermissionResolutionResult:
    session_id: str
    call_id: str
    live_waiter_notified: bool

    @property
    def status(self) -> str:
        return (
            "live_waiter_notified"
            if self.live_waiter_notified
            else "continuation_required"
        )

    def to_response_payload(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "session_id": self.session_id,
            "call_id": self.call_id,
        }


class PermissionSession:
    """Own pending tool-permission snapshots and waiter lifecycle."""

    def __init__(
        self,
        *,
        store: InMemoryToolPermissionStore | None,
        memory_service: object | None,
    ) -> None:
        self._store = store
        self._memory_service = memory_service

    @staticmethod
    def serialize_pending(pending: PendingToolPermission) -> dict[str, Any]:
        payload = {
            "session_id": pending.session_id,
            "actor": pending.actor,
            "call_id": pending.call_id,
            "tool_name": pending.tool_name,
            "arguments": thaw_json_object(pending.arguments),
            "previous_response_id": pending.previous_response_id,
            "provider": pending.provider,
            "provider_model": pending.provider_model,
            "prepared_outputs": [
                thaw_json_object(output) for output in pending.prepared_outputs
            ],
            "collected_facts": [
                thaw_json_object(fact) for fact in pending.collected_facts
            ],
            "original_query": pending.original_query,
        }
        if pending.run_id is not None:
            payload["run_id"] = pending.run_id
        if pending.runtime_metadata:
            payload["runtime_metadata"] = thaw_json_object(
                pending.runtime_metadata
            )
        return payload

    @staticmethod
    def pending_from_payload(
        payload: object,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> PendingToolPermission | None:
        if not isinstance(payload, Mapping):
            return None
        if payload.get("session_id") != session_id:
            return None
        if payload.get("call_id") != call_id:
            return None
        if payload.get("actor") != actor:
            return None
        tool_name = payload.get("tool_name")
        arguments = payload.get("arguments")
        previous_response_id = payload.get("previous_response_id")
        provider = payload.get("provider")
        provider_model = payload.get("provider_model")
        prepared_outputs = payload.get("prepared_outputs")
        collected_facts = payload.get("collected_facts")
        original_query = payload.get("original_query")
        run_id = payload.get("run_id")
        runtime_metadata = payload.get("runtime_metadata")
        if not (
            isinstance(tool_name, str)
            and tool_name.strip()
            and isinstance(arguments, Mapping)
            and isinstance(previous_response_id, str)
            and previous_response_id.strip()
            and isinstance(provider, str)
            and provider.strip()
        ):
            return None
        return PendingToolPermission(
            session_id=session_id,
            actor=actor,
            call_id=call_id,
            tool_name=tool_name,
            arguments=thaw_json_object(arguments),
            previous_response_id=previous_response_id,
            provider=provider,
            provider_model=provider_model if isinstance(provider_model, str) else None,
            prepared_outputs=(
                tuple(thaw_json_object(item) for item in prepared_outputs)
                if isinstance(prepared_outputs, list)
                else ()
            ),
            collected_facts=(
                tuple(thaw_json_object(item) for item in collected_facts)
                if isinstance(collected_facts, list)
                else ()
            ),
            original_query=original_query if isinstance(original_query, str) else None,
            run_id=run_id if isinstance(run_id, str) else None,
            runtime_metadata=(
                thaw_json_object(runtime_metadata)
                if isinstance(runtime_metadata, Mapping)
                else None
            ),
        )

    def pending_snapshots_for_events(
        self,
        events: Iterable[RuntimeStreamEvent],
        *,
        session_id: str,
        actor: str,
    ) -> list[dict[str, Any]] | None:
        if self._store is None:
            return None
        snapshots: list[dict[str, Any]] = []
        seen: set[str] = set()
        for event in events:
            if not isinstance(event, ToolPermissionRequestEvent):
                continue
            if event.call_id in seen:
                continue
            try:
                pending = self._store.get(
                    session_id=session_id,
                    call_id=event.call_id,
                    actor=actor,
                )
            except KeyError:
                continue
            snapshots.append(self.serialize_pending(pending))
            seen.add(event.call_id)
        return snapshots or None

    async def restore_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> PendingToolPermission | None:
        retrieve_session_history = getattr(
            self._memory_service,
            "retrieve_session_history",
            None,
        )
        if not callable(retrieve_session_history):
            return None
        try:
            interactions = await retrieve_session_history(
                session_id=session_id,
                limit=25,
                user_id=user_id or actor,
            )
        except Exception as exc:
            logger.warning(
                "langgraph_pending_permission_restore_failed",
                error=str(exc),
                session_id=session_id,
                call_id=call_id,
            )
            return None
        for interaction in interactions:
            metadata = getattr(interaction, "interaction_metadata", None)
            if not isinstance(metadata, Mapping):
                continue
            pending_items = metadata.get("pending_tool_permissions")
            if not isinstance(pending_items, list):
                continue
            for item in pending_items:
                pending = self.pending_from_payload(
                    item,
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                if pending is not None:
                    return pending
        return None

    async def get_or_restore_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> PendingToolPermission:
        if self._store is None:
            raise RuntimeError("Tool permission session store is not configured")
        try:
            return self._store.get(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
        except KeyError:
            restored_pending = await self.restore_pending(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=user_id,
            )
            if restored_pending is None:
                raise
            return self._store.put(restored_pending)

    def put_pending(self, pending: PendingToolPermission) -> PendingToolPermission:
        if self._store is None:
            raise RuntimeError("Tool permission session store is not configured")
        return self._store.put(pending)

    def pop_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> PendingToolPermission:
        if self._store is None:
            raise RuntimeError("Tool permission session store is not configured")
        return self._store.pop(session_id=session_id, call_id=call_id, actor=actor)

    def clear_resolved(
        self,
        events: Iterable[RuntimeStreamEvent],
        *,
        session_id: str,
        actor: str,
    ) -> None:
        if self._store is None:
            return
        requested: set[str] = set()
        resolved: set[str] = set()
        for event in events:
            if isinstance(event, ToolPermissionRequestEvent):
                requested.add(event.call_id)
            elif isinstance(event, ToolPermissionResolvedEvent):
                resolved.add(event.call_id)
        for call_id in requested & resolved:
            try:
                self._store.pop(session_id=session_id, call_id=call_id, actor=actor)
            except KeyError:
                continue

    async def resolve(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        approved: bool,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> PermissionResolutionResult:
        if self._store is None:
            raise RuntimeError("Tool permission resolution is not configured")
        try:
            live_waiter_notified = self._store.resolve(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                approved=approved,
                answers=answers,
            )
        except KeyError:
            restored_pending = await self.restore_pending(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=user_id,
            )
            if restored_pending is None:
                raise
            self._store.put(restored_pending)
            live_waiter_notified = False
        return PermissionResolutionResult(
            session_id=session_id,
            call_id=call_id,
            live_waiter_notified=live_waiter_notified,
        )


__all__ = ["PermissionResolutionResult", "PermissionSession"]
