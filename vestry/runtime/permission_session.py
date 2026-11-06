from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from vestry.attribution.history import read_persisted_run_snapshot
from vestry.logging import get_logger
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    ToolPermissionResolution,
)
from vestry.runtime.contracts import (
    RuntimeStreamEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
)
from vestry.runtime.json_types import thaw_json_object, thaw_json_value

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DurableToolContinuationState:
    call_id: str
    run_id: str | None
    status: str
    recoverable: bool
    retry_after_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class DurableToolContinuationClaim:
    """Database-authoritative execution ownership for one resolved blocker."""

    user_id: str
    session_id: str
    run_id: str
    call_id: str
    lease_id: str


class DurableToolContinuationLeaseLost(RuntimeError):
    """Another worker owns the resumable permission frontier."""

    retryable = True


class DurableToolContinuationCorruption(RuntimeError):
    """A claimed private permission checkpoint is not executable."""

    retryable = False


@dataclass(frozen=True, slots=True)
class PermissionResolutionResult:
    session_id: str
    call_id: str
    live_waiter_notified: bool
    continuation_already_claimed: bool = False

    @property
    def status(self) -> str:
        if self.continuation_already_claimed:
            return "continuation_already_claimed"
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
        self._claims: dict[tuple[str, str, str], str] = {}
        self._claimed_resolutions: dict[
            tuple[str, str, str], ToolPermissionResolution
        ] = {}

    @staticmethod
    def _key(*, session_id: str, call_id: str, actor: str) -> tuple[str, str, str]:
        return (actor, session_id, call_id)

    @staticmethod
    def _intent_lease_from_pending(pending: PendingToolPermission | None) -> str | None:
        if pending is None or not isinstance(pending.runtime_metadata, Mapping):
            return None
        raw_lease_id = pending.runtime_metadata.get("intent_lease_id")
        if not isinstance(raw_lease_id, str) or not raw_lease_id.strip():
            return None
        try:
            UUID(raw_lease_id)
        except ValueError:
            return None
        return raw_lease_id

    @staticmethod
    def _resolution_from_payload(
        payload: object,
    ) -> ToolPermissionResolution | None:
        if not isinstance(payload, Mapping):
            return None
        raw_resolution = payload.get("resolution")
        if not isinstance(raw_resolution, Mapping) or not isinstance(
            raw_resolution.get("approved"), bool
        ):
            return None
        raw_answers = raw_resolution.get("answers")
        answers = (
            {str(key): str(value) for key, value in sorted(raw_answers.items())}
            if isinstance(raw_answers, Mapping) and raw_answers
            else None
        )
        return ToolPermissionResolution(
            approved=raw_resolution["approved"],
            answers=answers,
        )

    @staticmethod
    def serialize_pending(
        pending: PendingToolPermission, *, include_history: bool = True
    ) -> dict[str, Any]:
        if pending.attribution_snapshot is None:
            raise ValueError("Pending tool permission requires an attribution snapshot")
        attribution_snapshot = read_persisted_run_snapshot(pending.attribution_snapshot)
        payload = {
            "session_id": pending.session_id,
            "actor": pending.actor,
            "call_id": pending.call_id,
            "wire_tool_name": pending.wire_tool_name,
            "effective_tool_name": pending.effective_tool_name,
            "tool_ref": pending.tool_ref,
            "tool_snapshot_id": pending.tool_snapshot_id,
            "tool_pool_request": thaw_json_object(pending.tool_pool_request),
            "arguments": thaw_json_object(pending.arguments),
            "previous_response_id": pending.previous_response_id,
            "provider": pending.provider,
            "provider_model": pending.provider_model,
            "continuation_state": (
                {
                    key: thaw_json_value(value)
                    for key, value in pending.continuation_state.items()
                    if include_history or key != "input"
                }
                if pending.continuation_state is not None
                else None
            ),
            "prepared_outputs": [
                thaw_json_object(output) for output in pending.prepared_outputs
            ],
            "deferred_calls": [
                {
                    "index": call.index,
                    "call_id": call.call_id,
                    "wire_tool_name": call.wire_tool_name,
                    "effective_tool_name": call.effective_tool_name,
                    "tool_ref": call.tool_ref,
                    "arguments": thaw_json_object(call.arguments),
                    **({"item_id": call.item_id} if call.item_id is not None else {}),
                    **(
                        {"output_index": call.output_index}
                        if call.output_index is not None
                        else {}
                    ),
                    **(
                        {"provider_turn": call.provider_turn}
                        if call.item_id is not None or call.provider_turn != 0
                        else {}
                    ),
                    **(
                        {"raw_arguments": call.raw_arguments}
                        if call.raw_arguments is not None
                        else {}
                    ),
                }
                for call in pending.deferred_calls
            ],
            "attribution_snapshot": attribution_snapshot.model_dump(mode="json"),
            "original_query": pending.original_query,
        }
        if pending.item_id is not None:
            payload["item_id"] = pending.item_id
            payload["provider_turn"] = pending.provider_turn
        if pending.output_index is not None:
            payload["output_index"] = pending.output_index
        if pending.raw_arguments is not None:
            payload["raw_arguments"] = pending.raw_arguments
        if pending.run_id is not None:
            payload["run_id"] = pending.run_id
        if pending.runtime_metadata:
            payload["runtime_metadata"] = thaw_json_object(pending.runtime_metadata)
        payload["loop_state"] = pending.loop_state.model_dump(
            mode="json",
            exclude=None
            if include_history
            else {"response_items", "compaction_initial_input"},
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
        wire_tool_name = payload.get("wire_tool_name")
        effective_tool_name = payload.get("effective_tool_name")
        tool_ref = payload.get("tool_ref")
        tool_snapshot_id = payload.get("tool_snapshot_id")
        tool_pool_request = payload.get("tool_pool_request")
        arguments = payload.get("arguments")
        previous_response_id = payload.get("previous_response_id")
        provider = payload.get("provider")
        provider_model = payload.get("provider_model")
        continuation_state = payload.get("continuation_state")
        prepared_outputs = payload.get("prepared_outputs")
        deferred_calls = payload.get("deferred_calls")
        attribution_snapshot = payload.get("attribution_snapshot")
        original_query = payload.get("original_query")
        run_id = payload.get("run_id")
        runtime_metadata = payload.get("runtime_metadata")
        loop_state = payload.get("loop_state")
        item_id = payload.get("item_id")
        output_index = payload.get("output_index")
        provider_turn = payload.get("provider_turn")
        raw_arguments = payload.get("raw_arguments")
        if not (
            isinstance(wire_tool_name, str)
            and wire_tool_name.strip()
            and isinstance(effective_tool_name, str)
            and effective_tool_name.strip()
            and isinstance(tool_ref, str)
            and tool_ref.strip()
            and isinstance(tool_snapshot_id, str)
            and tool_snapshot_id.startswith("sha256:")
            and isinstance(tool_pool_request, Mapping)
            and isinstance(arguments, Mapping)
            and isinstance(previous_response_id, str)
            and previous_response_id.strip()
            and isinstance(provider, str)
            and provider.strip()
            and isinstance(attribution_snapshot, Mapping)
            and isinstance(original_query, str)
            and original_query.strip()
            and isinstance(loop_state, Mapping)
        ):
            return None
        try:
            canonical_attribution_snapshot = read_persisted_run_snapshot(
                attribution_snapshot
            ).model_dump(mode="json")
        except ValueError:
            return None
        return PendingToolPermission(
            session_id=session_id,
            actor=actor,
            call_id=call_id,
            wire_tool_name=wire_tool_name,
            effective_tool_name=effective_tool_name,
            tool_ref=tool_ref,
            tool_snapshot_id=tool_snapshot_id,
            tool_pool_request=thaw_json_object(tool_pool_request),
            arguments=thaw_json_object(arguments),
            previous_response_id=previous_response_id,
            provider=provider,
            provider_model=provider_model if isinstance(provider_model, str) else None,
            continuation_state=(
                thaw_json_object(continuation_state)
                if isinstance(continuation_state, Mapping)
                else None
            ),
            prepared_outputs=(
                tuple(thaw_json_object(item) for item in prepared_outputs)
                if isinstance(prepared_outputs, list)
                else ()
            ),
            deferred_calls=tuple(
                PendingToolInvocation(
                    index=int(item.get("index", index)),
                    call_id=str(item.get("call_id", "")),
                    wire_tool_name=str(item.get("wire_tool_name", "")),
                    effective_tool_name=str(item.get("effective_tool_name", "")),
                    tool_ref=str(item.get("tool_ref", "")),
                    arguments=thaw_json_object(item.get("arguments", {})),
                    item_id=(
                        item.get("item_id")
                        if isinstance(item.get("item_id"), str) and item.get("item_id")
                        else None
                    ),
                    output_index=(
                        item.get("output_index")
                        if isinstance(item.get("output_index"), int)
                        and not isinstance(item.get("output_index"), bool)
                        and item.get("output_index") >= 0
                        else None
                    ),
                    provider_turn=(
                        item.get("provider_turn")
                        if isinstance(item.get("provider_turn"), int)
                        and not isinstance(item.get("provider_turn"), bool)
                        and item.get("provider_turn") >= 0
                        else 0
                    ),
                    raw_arguments=(
                        item.get("raw_arguments")
                        if isinstance(item.get("raw_arguments"), str)
                        else None
                    ),
                )
                for index, item in enumerate(deferred_calls)
                if isinstance(deferred_calls, list)
                and isinstance(item, Mapping)
                and isinstance(item.get("call_id"), str)
                and item.get("call_id")
                and isinstance(item.get("wire_tool_name"), str)
                and item.get("wire_tool_name")
                and isinstance(item.get("effective_tool_name"), str)
                and item.get("effective_tool_name")
                and isinstance(item.get("tool_ref"), str)
                and item.get("tool_ref")
                and isinstance(item.get("arguments", {}), Mapping)
            ),
            attribution_snapshot=(canonical_attribution_snapshot),
            original_query=original_query,
            run_id=run_id if isinstance(run_id, str) else None,
            runtime_metadata=(
                thaw_json_object(runtime_metadata)
                if isinstance(runtime_metadata, Mapping)
                else None
            ),
            loop_state=thaw_json_object(loop_state),
            item_id=(item_id if isinstance(item_id, str) and item_id else None),
            output_index=(
                output_index
                if isinstance(output_index, int)
                and not isinstance(output_index, bool)
                and output_index >= 0
                else None
            ),
            provider_turn=(
                provider_turn
                if isinstance(provider_turn, int)
                and not isinstance(provider_turn, bool)
                and provider_turn >= 0
                else 0
            ),
            raw_arguments=(raw_arguments if isinstance(raw_arguments, str) else None),
        )

    async def restore_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
        claim: bool = False,
    ) -> PendingToolPermission | None:
        owner = user_id or actor
        durable_method_name = (
            "claim_tool_continuation" if claim else "load_tool_continuation"
        )
        durable_method = getattr(self._memory_service, durable_method_name, None)
        if callable(durable_method):
            kwargs: dict[str, Any] = {
                "session_id": session_id,
                "call_id": call_id,
                "user_id": owner,
            }
            if claim:
                key = self._key(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                lease_id = self._claims.setdefault(key, str(uuid4()))
                kwargs["lease_id"] = lease_id
            try:
                payload = await durable_method(**kwargs)
            except Exception as exc:
                logger.warning(
                    "vestry_loop_private_continuation_restore_failed",
                    error=str(exc),
                    session_id=session_id,
                    call_id=call_id,
                )
                if claim:
                    self._claims.pop(
                        self._key(
                            session_id=session_id,
                            call_id=call_id,
                            actor=actor,
                        ),
                        None,
                    )
                    raise
                return None
            pending = self.pending_from_payload(
                payload,
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
            if pending is not None and claim:
                resolution = self._resolution_from_payload(payload)
                if resolution is None:
                    key = self._key(
                        session_id=session_id,
                        call_id=call_id,
                        actor=actor,
                    )
                    lease_id = self._claims.get(key)
                    release = getattr(
                        self._memory_service,
                        "release_tool_continuation",
                        None,
                    )
                    if callable(release) and lease_id is not None:
                        await release(
                            session_id=session_id,
                            call_id=call_id,
                            user_id=owner,
                            lease_id=lease_id,
                        )
                    self._claims.pop(key, None)
                    raise DurableToolContinuationCorruption(
                        "Claimed tool continuation is missing its resolution"
                    )
                self._claimed_resolutions[
                    self._key(
                        session_id=session_id,
                        call_id=call_id,
                        actor=actor,
                    )
                ] = resolution
            if pending is None and claim:
                key = self._key(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                lease_id = self._claims.get(key)
                if payload is not None:
                    release = getattr(
                        self._memory_service,
                        "release_tool_continuation",
                        None,
                    )
                    if callable(release) and lease_id is not None:
                        await release(
                            session_id=session_id,
                            call_id=call_id,
                            user_id=owner,
                            lease_id=lease_id,
                        )
                    self._claims.pop(key, None)
                    raise DurableToolContinuationCorruption(
                        "Claimed tool continuation snapshot is invalid"
                    )
                self._claims.pop(key, None)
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
        existing: PendingToolPermission | None = None
        with suppress(KeyError):
            existing = self._store.get(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )

        has_durable_claim = callable(
            getattr(self._memory_service, "claim_tool_continuation", None)
        )
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        if existing is not None and (not has_durable_claim or key in self._claims):
            return existing

        restored_pending = await self.restore_pending(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=user_id,
            claim=has_durable_claim,
        )
        if restored_pending is None:
            raise KeyError(f"Pending tool permission {call_id!r} was not found")
        return self._store.put(restored_pending)

    async def claim_for_execution(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> DurableToolContinuationClaim | None:
        """Acquire and validate the permission frontier before opening a stream."""

        if self._store is None:
            raise RuntimeError("Tool permission session store is not configured")
        owner = user_id or actor
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        pending: PendingToolPermission | None = None
        if key in self._claims:
            with suppress(KeyError):
                pending = self._store.get(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
        if pending is None:
            pending = await self.restore_pending(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=owner,
                claim=True,
            )
            if pending is None:
                return None
            self._store.put(pending)
        lease_id = self._claims.get(key)
        resolution = self._claimed_resolutions.get(key)
        if lease_id is None:
            raise DurableToolContinuationLeaseLost(
                "Tool continuation was not durably claimed"
            )
        if resolution is None or pending.run_id is None:
            await self.release_pending(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=owner,
            )
            raise DurableToolContinuationCorruption(
                "Claimed tool continuation lacks a run identity or resolution"
            )
        return DurableToolContinuationClaim(
            user_id=owner,
            session_id=session_id,
            run_id=pending.run_id,
            call_id=call_id,
            lease_id=lease_id,
        )

    async def persist_pending_for_events(
        self,
        events: Iterable[RuntimeStreamEvent],
        *,
        session_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> None:
        persist = getattr(self._memory_service, "persist_tool_continuation", None)
        if not callable(persist) or self._store is None:
            return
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
            await self.persist_pending(pending, user_id=user_id or actor)
            seen.add(event.call_id)

    async def persist_pending(
        self,
        pending: PendingToolPermission,
        *,
        user_id: str | None = None,
    ) -> None:
        """Commit one private continuation before its public blocker event.

        The turn coordinator uses this checkpoint-first primitive when a
        resumed parallel batch reaches its next permission boundary.  Keeping
        persistence independent of public event construction lets the run
        emitter remain the only event-envelope owner while preserving the
        crash invariant: a blocker is never observable before it is durable.
        """

        persist = getattr(self._memory_service, "persist_tool_continuation", None)
        if not callable(persist):
            return
        await persist(
            snapshot=self.serialize_pending(pending, include_history=False),
            response_histories={
                "canonical": pending.loop_state.response_items,
                "initial": pending.loop_state.compaction_initial_input,
                "native": (pending.continuation_state or {}).get("input", ()),
            },
            session_id=pending.session_id,
            call_id=pending.call_id,
            user_id=user_id or pending.actor,
            run_id=pending.run_id,
        )

    async def list_durable_states(
        self,
        *,
        session_id: str,
        user_id: str,
    ) -> tuple[DurableToolContinuationState, ...]:
        """Return safe recovery identities without exposing private snapshots."""

        list_states = getattr(
            self._memory_service,
            "list_tool_continuation_states",
            None,
        )
        if not callable(list_states):
            return ()
        payloads = await list_states(session_id=session_id, user_id=user_id)
        states: list[DurableToolContinuationState] = []
        for payload in payloads:
            if not isinstance(payload, Mapping):
                continue
            call_id = payload.get("call_id")
            run_id = payload.get("run_id")
            status = payload.get("status")
            recoverable = payload.get("recoverable")
            raw_retry_after = payload.get("retry_after_seconds")
            if not (
                isinstance(call_id, str)
                and call_id
                and status in {"pending", "resolved", "claimed"}
                and isinstance(recoverable, bool)
            ):
                continue
            states.append(
                DurableToolContinuationState(
                    call_id=call_id,
                    run_id=run_id if isinstance(run_id, str) and run_id else None,
                    status=status,
                    recoverable=recoverable,
                    retry_after_seconds=(
                        max(0.0, float(raw_retry_after))
                        if isinstance(raw_retry_after, int | float)
                        and not isinstance(raw_retry_after, bool)
                        else None
                    ),
                )
            )
        return tuple(states)

    async def pending_for_run(
        self, *, session_id: str, run_id: str, user_id: str
    ) -> tuple[PendingToolPermission, ...]:
        """Read the existing local/durable frontiers for terminal cleanup only."""
        pending_by_identity = {
            (pending.actor, pending.call_id): pending
            for pending in (
                self._store.pending_for_run(session_id=session_id, run_id=run_id)
                if self._store is not None
                else ()
            )
        }
        load = getattr(self._memory_service, "load_tool_continuation", None)
        if callable(load):
            for state in await self.list_durable_states(
                session_id=session_id, user_id=user_id
            ):
                if state.run_id != run_id:
                    continue
                payload = await load(
                    session_id=session_id, call_id=state.call_id, user_id=user_id
                )
                if not isinstance(payload, Mapping):
                    continue
                actor = payload.get("actor")
                if not isinstance(actor, str) or not actor:
                    continue
                pending = self.pending_from_payload(
                    payload,
                    session_id=session_id,
                    call_id=state.call_id,
                    actor=actor,
                )
                if pending is not None and pending.run_id == run_id:
                    pending_by_identity[(pending.actor, pending.call_id)] = pending
        return tuple(pending_by_identity.values())

    async def complete_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> None:
        complete = getattr(self._memory_service, "complete_tool_continuation", None)
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        lease_id = self._claims.get(key)
        if callable(complete):
            if lease_id is None:
                raise DurableToolContinuationLeaseLost(
                    "Cannot complete a durable continuation without its lease"
                )
            completed = await complete(
                session_id=session_id,
                call_id=call_id,
                user_id=user_id or actor,
                lease_id=lease_id,
            )
            if not completed:
                raise DurableToolContinuationLeaseLost(
                    "Tool continuation completion lost its execution lease"
                )
        self._claims.pop(key, None)
        self._claimed_resolutions.pop(key, None)

    async def repair_complete_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> bool:
        """Retire stale private state after a canonical run terminal exists.

        This is the only intentionally lease-less completion seam. It is
        reserved for reconciliation, never execution.
        """

        complete = getattr(self._memory_service, "complete_tool_continuation", None)
        completed = True
        if callable(complete):
            completed = bool(
                await complete(
                    session_id=session_id,
                    call_id=call_id,
                    user_id=user_id or actor,
                    lease_id=None,
                )
            )
        if completed:
            key = self._key(session_id=session_id, call_id=call_id, actor=actor)
            self._claims.pop(key, None)
            self._claimed_resolutions.pop(key, None)
            if self._store is not None:
                with suppress(KeyError):
                    self._store.pop(
                        session_id=session_id,
                        call_id=call_id,
                        actor=actor,
                    )
        return completed

    async def release_pending(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> None:
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        lease_id = self._claims.get(key)
        release = getattr(self._memory_service, "release_tool_continuation", None)
        if callable(release):
            if lease_id is None:
                raise DurableToolContinuationLeaseLost(
                    "Cannot release a durable continuation without its lease"
                )
            released = await release(
                session_id=session_id,
                call_id=call_id,
                user_id=user_id or actor,
                lease_id=lease_id,
            )
            if not released:
                raise DurableToolContinuationLeaseLost(
                    "Tool continuation release lost its execution lease"
                )
        self._claims.pop(key, None)
        self._claimed_resolutions.pop(key, None)

    async def complete_resolved_for_events(
        self,
        events: Iterable[RuntimeStreamEvent],
        *,
        session_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> None:
        requested: set[str] = set()
        resolved: set[str] = set()
        for event in events:
            if isinstance(event, ToolPermissionRequestEvent):
                requested.add(event.call_id)
            elif isinstance(event, ToolPermissionResolvedEvent):
                resolved.add(event.call_id)
        for call_id in requested & resolved:
            # Callers pass the cumulative public event log. A later permission
            # boundary therefore still contains earlier request/resolution
            # pairs that were already completed. Only the locally held claim
            # identifies a continuation this worker may retire; replaying an
            # older pair must be a no-op, not a lease-loss failure.
            key = self._key(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
            if key not in self._claims:
                continue
            await self.complete_pending(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                user_id=user_id,
            )

    def claimed_resolution(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> ToolPermissionResolution | None:
        return self._claimed_resolutions.get(
            self._key(session_id=session_id, call_id=call_id, actor=actor)
        )

    def claimed_lease_id(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
    ) -> str | None:
        return self._claims.get(
            self._key(session_id=session_id, call_id=call_id, actor=actor)
        )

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
        normalized_answers = (
            {str(key): str(value) for key, value in sorted(answers.items())}
            if answers
            else None
        )
        requested_resolution = ToolPermissionResolution(
            approved=approved,
            answers=normalized_answers,
        )
        key = self._key(session_id=session_id, call_id=call_id, actor=actor)
        local_pending: PendingToolPermission | None = None
        with suppress(KeyError):
            local_pending = self._store.get(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
        durable_resolve = getattr(
            self._memory_service,
            "resolve_tool_continuation",
            None,
        )
        if callable(durable_resolve):
            durable_claim = getattr(
                self._memory_service,
                "claim_tool_continuation",
                None,
            )
            if not callable(durable_claim):
                raise RuntimeError(
                    "Durable tool continuation resolution requires an execution claim"
                )
            resolved = await durable_resolve(
                session_id=session_id,
                call_id=call_id,
                user_id=user_id or actor,
                approved=approved,
                answers=normalized_answers,
            )
            if not resolved:
                raise KeyError(f"Pending tool permission {call_id!r} was not found")

            already_owned_locally = key in self._claims
            lease_id = (
                self._claims.get(key)
                or self._intent_lease_from_pending(local_pending)
                or str(uuid4())
            )
            claimed_payload = await durable_claim(
                session_id=session_id,
                call_id=call_id,
                user_id=user_id or actor,
                lease_id=lease_id,
            )
            if claimed_payload is None:
                # Another warm waiter or detached worker won the same durable
                # lease. Do not notify this process's waiter: doing so would let
                # two schedulers execute the same mutating call concurrently.
                self._claims.pop(key, None)
                self._claimed_resolutions.pop(key, None)
                return PermissionResolutionResult(
                    session_id=session_id,
                    call_id=call_id,
                    live_waiter_notified=False,
                    continuation_already_claimed=True,
                )

            claimed_pending = self.pending_from_payload(
                claimed_payload,
                session_id=session_id,
                call_id=call_id,
                actor=actor,
            )
            claimed_resolution = self._resolution_from_payload(claimed_payload)
            if (
                claimed_pending is None
                or claimed_resolution is None
                or claimed_resolution != requested_resolution
            ):
                self._claims[key] = lease_id
                await self.release_pending(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                    user_id=user_id,
                )
                raise RuntimeError("Claimed tool continuation payload is inconsistent")

            self._claims[key] = lease_id
            self._claimed_resolutions[key] = claimed_resolution
            if already_owned_locally:
                return PermissionResolutionResult(
                    session_id=session_id,
                    call_id=call_id,
                    live_waiter_notified=False,
                    continuation_already_claimed=True,
                )
            # Durable storage is authoritative. Refresh the process-local item
            # before releasing its waiter so a stale registry can never change
            # what the claimed worker executes.
            self._store.put(claimed_pending)
        try:
            live_waiter_notified = self._store.resolve(
                session_id=session_id,
                call_id=call_id,
                actor=actor,
                approved=approved,
                answers=normalized_answers,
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


__all__ = [
    "DurableToolContinuationClaim",
    "DurableToolContinuationCorruption",
    "DurableToolContinuationLeaseLost",
    "DurableToolContinuationState",
    "PermissionResolutionResult",
    "PermissionSession",
]
