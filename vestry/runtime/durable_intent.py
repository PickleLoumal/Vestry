"""Durable ownership and restart points for one long-running user intent.

The store owns the whole durability seam: admission happens before provider or
tool work, a lease fences every later dispatch, and completed tool frontiers
advance the same row.  A checkpoint is therefore either an admission restart
point (frontier zero) or an exact next-provider input (frontier one or later).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import (
    AliasChoices,
    Field,
    SkipValidation,
    ValidationInfo,
    field_validator,
    model_validator,
)

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.history import read_persisted_run_snapshot
from vestry.infrastructure.clients.provider_retry import is_retryable_provider_failure
from vestry.infrastructure.runtime_store.attribution_records import (
    append_snapshot,
    load_snapshot,
    snapshot_frontier,
)
from vestry.infrastructure.runtime_store.response_history_records import (
    append_response_history,
    history_window,
    hydrate_response_history,
    load_response_history_streams,
    stage_response_history,
)
from vestry.runtime.contracts import (
    ExecutionMode,
    FrozenJsonObject,
    FrozenJsonValue,
    PreservedText,
    RuntimeModel,
    ToolLogicalIdentity,
)
from vestry.runtime.json_types import freeze_json_value, thaw_json_value
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.transcript_items import ContextCheckpointItem

if TYPE_CHECKING:
    from vestry.runtime.loop.context_assembly import ContextBudget


class IntentContractSnapshot(RuntimeModel):
    """Immutable turn contract retained across deploys and compaction."""

    # Prompt bytes are part of the integrity boundary.  RuntimeModel normally
    # trims strings, which used to make a prompt ending in whitespace disagree
    # with the digest computed immediately before model construction.
    system_prompt: PreservedText = Field(min_length=1)
    system_prompt_sha256: str = Field(
        default_factory=lambda data: stable_payload_sha256(data["system_prompt"]),
        pattern=r"^sha256:[0-9a-f]{64}$",
    )
    active_user_request: PreservedText = Field(min_length=1)
    active_user_request_sha256: str = Field(
        default_factory=lambda data: stable_payload_sha256(data["active_user_request"]),
        pattern=r"^sha256:[0-9a-f]{64}$",
    )
    tool_snapshot_id: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    resume_contract_id: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
        validation_alias=AliasChoices(
            "resume_contract_id", "automation_resume_contract_id"
        ),
    )
    provider: str = Field(min_length=1)
    provider_model: str = Field(min_length=1)
    attribution_contract_version: str = "1"
    managed_prompt_revision: str | None = None

    @field_validator("system_prompt_sha256", "active_user_request_sha256")
    @classmethod
    def _validate_digest(cls, value: str, info: ValidationInfo) -> str:
        field = info.field_name.removesuffix("_sha256")
        if stable_payload_sha256(info.data.get(field)) != value:
            raise ValueError(
                f"durable intent {field.replace('_', ' ')} hash is invalid"
            )
        return value


class IntentFrontierCheckpoint(RuntimeModel):
    """Admission or exact restart point immediately before a provider request."""

    schema_version: Literal[6] = 6
    phase: Literal["admitted", "frontier"] = "frontier"
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    query: PreservedText = Field(min_length=1)
    provider: str = Field(min_length=1)
    provider_model: str = Field(min_length=1)
    provider_options: FrozenJsonObject | None = None
    runtime_metadata: FrozenJsonObject
    tool_pool_request: FrozenJsonObject | None = None
    frontier_index: int = Field(ge=0)
    previous_response_id: str | None = Field(default=None, min_length=1)
    continuation_state: FrozenJsonObject | None = None
    loop_state: ResponsesLoopState | None = None
    next_input: FrozenJsonValue = Field(default_factory=list)
    attribution_snapshot: SkipValidation[AttributionRunSnapshot] | None = None
    tool_runtime_state: FrozenJsonObject | None = None
    contract_snapshot: IntentContractSnapshot | None = None
    compacted: bool = False

    def storage_payload(self) -> dict[str, Any]:
        """Serialize the complete durable contract, including required nulls.

        ``ResponsesLoopState`` deliberately distinguishes a required nullable
        field from an absent field.  Dropping ``None`` recursively therefore
        produces a checkpoint that the same schema cannot restore after a
        process restart.
        """

        return self.model_dump(mode="json", exclude_none=False)

    @field_validator("attribution_snapshot", mode="before")
    @classmethod
    def _decode_attribution(cls, value):
        return (
            read_persisted_run_snapshot(value) if isinstance(value, Mapping) else value
        )

    @field_validator("query")
    @classmethod
    def _validate_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("intent checkpoint query must not be blank")
        return value

    @model_validator(mode="after")
    def _validate_frontier_shape(self) -> IntentFrontierCheckpoint:
        if self.tool_pool_request is not None:
            from vestry.orchestrator.tool_pool import tool_pool_request_from_payload

            tool_pool_request_from_payload(self.tool_pool_request)
        if (
            self.contract_snapshot is not None
            and self.contract_snapshot.active_user_request != self.query
        ):
            raise ValueError("intent checkpoint request differs from contract")
        if self.attribution_snapshot is not None:
            snapshot = self.attribution_snapshot
            if snapshot.run_id != self.run_id or snapshot.session_id != self.session_id:
                raise ValueError("intent attribution frontier identity mismatch")
        if self.phase == "admitted":
            if self.frontier_index != 0 or self.loop_state is not None:
                raise ValueError(
                    "admitted intent checkpoint must be frontier zero "
                    "without loop state"
                )
            if self.contract_snapshot is not None and self.tool_pool_request is None:
                raise ValueError(
                    "sealed intent admission requires its tool-pool request"
                )
            return self
        if self.frontier_index < 1 or self.loop_state is None:
            raise ValueError("intent frontier checkpoint requires a current loop state")
        if self.contract_snapshot is None:
            raise ValueError("intent frontier checkpoint requires a turn contract")
        if self.tool_pool_request is None:
            raise ValueError(
                "intent frontier checkpoint requires its tool-pool request"
            )
        return self

    def resume_payload(self, *, lease_id: str) -> dict[str, Any]:
        """Return the model-loop payload restored by ``SynthesisNodeService``."""

        if self.phase == "admitted" or self.frontier_index == 0:
            serialized_tool_pool_request = self.model_dump(mode="json")[
                "tool_pool_request"
            ]
            return {
                "schema_version": self.schema_version,
                "lease_id": lease_id,
                "frontier_index": 0,
                "restart_from_admission": True,
                "contract_snapshot": (
                    self.contract_snapshot.model_dump(mode="json")
                    if self.contract_snapshot is not None
                    else None
                ),
                "tool_pool_request": (
                    serialized_tool_pool_request
                    if self.tool_pool_request is not None
                    else None
                ),
            }
        serialized = self.model_dump(mode="json", exclude_none=False)
        return {
            "schema_version": self.schema_version,
            "lease_id": lease_id,
            "frontier_index": self.frontier_index,
            "previous_response_id": self.previous_response_id,
            "continuation_state": serialized["continuation_state"],
            "prepared_outputs": serialized["next_input"],
            "loop_state": serialized["loop_state"],
            "attribution_snapshot": serialized["attribution_snapshot"],
            "tool_runtime_state": serialized["tool_runtime_state"],
            "contract_snapshot": serialized["contract_snapshot"],
            "tool_pool_request": serialized["tool_pool_request"],
            "compacted": self.compacted,
        }


class DurableIntentLeaseLost(RuntimeError):
    """The active worker no longer owns the intent execution lease."""

    retryable = True


class DurableIntentCorruption(RuntimeError):
    """A persisted checkpoint failed its server-owned integrity contract."""

    retryable = False


class _ToolContinuationLeaseRenewalLost(RuntimeError):
    """Internal rollback sentinel for paired continuation/intent renewal."""


def is_retryable_intent_failure(exc: BaseException) -> bool:
    """Classify failures that must retain the last durable frontier."""

    if isinstance(exc, DurableIntentLeaseLost):
        return True
    return is_retryable_provider_failure(exc)


def stable_payload_sha256(value: Any) -> str:
    return encode_durable_payload(value)[1]


def encode_durable_payload(value: Any) -> tuple[str, str]:
    """Serialize once for both the database payload and its migration digest."""
    serialized = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return (
        serialized,
        f"sha256:{hashlib.sha256(serialized.encode('utf-8')).hexdigest()}",
    )


@dataclass(frozen=True, slots=True)
class IntentTerminalSnapshot:
    """Publication data; this projection cannot resume provider or tool work."""

    response_items: tuple[dict[str, Any], ...]
    attribution_frontier: dict[str, Any] | None


@dataclass(frozen=True, slots=True)
class DurableIntentState:
    run_id: str
    status: str
    recoverable: bool
    retry_after_seconds: float | None


@dataclass(frozen=True, slots=True)
class DurableIntentSession:
    user_id: str
    session_id: str


@dataclass(frozen=True, slots=True)
class DurableIntentClaim:
    checkpoint: IntentFrontierCheckpoint
    lease_id: str


@dataclass(frozen=True, slots=True)
class DurableToolExecutionDecision:
    action: Literal["execute", "replay", "uncertain"]
    journal_call_id: str
    output: Any = None


ToolExecutionAuditStage = Literal[
    "logical_admitted",
    "deduplicated",
    "journal_claimed",
    "replay",
    "physical_started",
    "physical_completed",
    "physical_cancelled",
    "physical_failed",
    "uncertain",
]


@dataclass(frozen=True, slots=True)
class DurableToolExecutionAttempt:
    """One provider-visible tool invocation and its stable semantic identity.

    ``provider_call_id`` is deliberately not the execution identity: providers
    may allocate a fresh call ID when retrying the same semantic invocation.
    ``semantic_key`` is the durable logical identity. Tool-owned identities are
    stable across provider retries. Without one, reads and external writes are
    scoped to a provider turn plus exact arguments, while workspace writes are
    call-scoped so identical code is never merged merely because its arguments
    happen to match.
    """

    attempt_id: uuid.UUID
    provider_call_id: str
    provider_turn: int
    tool_name: str
    arguments_hash: str
    semantic_key: str
    execution_mode: ExecutionMode
    interrupt_behavior: Literal["cancel", "block"] = "block"

    @classmethod
    def create(
        cls,
        *,
        provider_call_id: str,
        provider_turn: int,
        tool_name: str,
        arguments: Mapping[str, Any],
        execution_mode: ExecutionMode,
        interrupt_behavior: Literal["cancel", "block"] = "block",
        logical_identity: ToolLogicalIdentity | None = None,
    ) -> DurableToolExecutionAttempt:
        call_id = provider_call_id.strip()
        name = tool_name.strip()
        if not call_id:
            raise ValueError("tool execution attempt requires a provider call id")
        if provider_turn < 0:
            raise ValueError("tool execution provider turn must be non-negative")
        if not name:
            raise ValueError("tool execution attempt requires a tool name")
        arguments_hash = stable_payload_sha256(dict(arguments))
        if logical_identity is not None:
            semantic_key = f"{name}:logical:{stable_payload_sha256(logical_identity)}"
        elif execution_mode is ExecutionMode.WORKSPACE_WRITE:
            semantic_key = f"{name}:call:{call_id}"
        else:
            semantic_key = f"{name}:turn:{provider_turn}:arguments:{arguments_hash}"
        return cls(
            attempt_id=uuid.uuid4(),
            provider_call_id=call_id,
            provider_turn=provider_turn,
            tool_name=name,
            arguments_hash=arguments_hash,
            semantic_key=semantic_key,
            execution_mode=execution_mode,
            interrupt_behavior=interrupt_behavior,
        )


@dataclass(frozen=True, slots=True)
class IntentFrontierState:
    """Provider-independent state at a committed tool frontier."""

    frontier_index: int
    provider_model: str
    previous_response_id: str | None
    continuation_state: dict[str, Any] | None
    next_input: list[dict[str, Any]]
    loop_state: ResponsesLoopState
    tool_snapshot_id: str
    tool_pool_request: Mapping[str, Any]
    resume_contract_id: str | None = None
    active_context_tokens: int | None = None
    compacted: bool = False
    compaction_checkpoint: ContextCheckpointItem | None = None
    # The accepted input suffix is already recorded with its message identities
    # in loop_state. Compaction must not add its provider projection a second time.
    recorded_next_input_count: int = 0
    # A compacted checkpoint resumes with the whole replacement as input. Its
    # prefix is already represented by response_items, unlike ordinary suffixes.
    replayed_next_input_count: int = 0
    # Runtime-only request preparation; the durable tool snapshot remains owner.
    request_overhead: ContextBudget | None = None
    provider_rejected: bool = False

    def __post_init__(self) -> None:
        if not (
            self.tool_snapshot_id.startswith("sha256:")
            and len(self.tool_snapshot_id) == 71
        ):
            raise ValueError("intent frontier requires a tool snapshot id")
        from vestry.orchestrator.tool_pool import (
            tool_pool_request_from_payload,
            tool_pool_request_payload,
        )

        canonical_request = freeze_json_value(
            tool_pool_request_payload(
                tool_pool_request_from_payload(self.tool_pool_request)
            )
        )
        if not isinstance(canonical_request, Mapping):
            raise TypeError("intent frontier tool-pool request must be an object")
        object.__setattr__(self, "tool_pool_request", canonical_request)


@dataclass(frozen=True, slots=True)
class IntentFrontierCompaction:
    """A fresh provider chain produced at a safe frontier."""

    next_input: list[dict[str, Any]]
    response_items: tuple[dict[str, Any], ...]
    checkpoint: ContextCheckpointItem
    prefill_input_tokens: int


class DurableIntentCheckpointStore:
    """Lease-backed Postgres adapter for private intent checkpoints."""

    def __init__(self, *, memory: Any, lease_seconds: float = 180.0) -> None:
        self._memory = memory
        self._lease_seconds = max(10.0, float(lease_seconds))

    @staticmethod
    def _checkpoint_payload(checkpoint):
        # Serialize only the small envelope. The append writer owns history
        # serialization and touches only records beyond the persisted frontier.
        payload = checkpoint.model_dump(
            mode="json",
            exclude={"attribution_snapshot", "loop_state", "continuation_state"},
        )
        payload["loop_state"] = (
            checkpoint.loop_state.model_dump(
                mode="json", exclude={"response_items", "compaction_initial_input"}
            )
            if checkpoint.loop_state is not None
            else None
        )
        payload["continuation_state"] = (
            {
                key: thaw_json_value(value)
                for key, value in checkpoint.continuation_state.items()
                if key != "input"
            }
            if checkpoint.continuation_state is not None
            else None
        )
        payload["attribution_snapshot"] = (
            snapshot_frontier(checkpoint.attribution_snapshot)
            if checkpoint.attribution_snapshot is not None
            else None
        )
        return payload

    async def admit(
        self,
        checkpoint: IntentFrontierCheckpoint,
        *,
        lease_id: str,
    ) -> bool:
        """Fence a new intent before its first provider request.

        The partial unique index on ``(user_id, session_id)`` makes this the
        cross-worker counterpart of the in-process SessionActor mailbox.
        """

        if checkpoint.frontier_index != 0 or checkpoint.phase != "admitted":
            raise ValueError("intent admission requires an admitted frontier zero")
        serialized = self._checkpoint_payload(checkpoint)
        payload, checkpoint_hash = encode_durable_payload(serialized)
        async with self._memory._connection() as conn, conn.transaction():
            # Use the same lock order as event/terminal publication: run before
            # checkpoint row, then immutable record suffix. No second cursor lock.
            from vestry.runtime.chat_run_events import ChatRunEventStore

            await ChatRunEventStore._lock_run_lifecycle(conn, run_id=checkpoint.run_id)

            row = await conn.fetchrow(
                """
                INSERT INTO rag_intent_checkpoints (
                    user_id, session_id, run_id, status, frontier_index,
                    checkpoint, checkpoint_hash, lease_id, lease_expires_at
                )
                VALUES ($1, $2, $3, 'claimed', 0, $4::jsonb, $5, $6::uuid,
                        NOW() + make_interval(secs => $7::double precision))
                ON CONFLICT DO NOTHING
                RETURNING run_id
                """,
                checkpoint.user_id,
                checkpoint.session_id,
                checkpoint.run_id,
                payload,
                checkpoint_hash,
                lease_id,
                self._lease_seconds,
            )
            if row is not None and checkpoint.attribution_snapshot is not None:
                await append_snapshot(
                    conn, checkpoint.attribution_snapshot, user_id=checkpoint.user_id
                )
        return row is not None

    async def save(
        self,
        checkpoint: IntentFrontierCheckpoint,
        *,
        lease_id: str,
        context_checkpoint: ContextCheckpointItem | None = None,
    ) -> bool:
        """Atomically advance an admitted run owned by ``lease_id``.

        A stale worker cannot overwrite a newer frontier or a checkpoint whose
        lease has moved to another actor.
        """

        serialized = self._checkpoint_payload(checkpoint)
        async with self._memory._connection() as conn, conn.transaction():
            # Use the same lock order as event/terminal publication: run before
            # checkpoint row, then immutable record suffix. No second cursor lock.
            from vestry.runtime.chat_run_events import ChatRunEventStore

            await ChatRunEventStore._lock_run_lifecycle(conn, run_id=checkpoint.run_id)

            records = []
            if checkpoint.loop_state is not None:
                reference, records = await stage_response_history(
                    conn,
                    user_id=checkpoint.user_id,
                    session_id=checkpoint.session_id,
                    run_id=checkpoint.run_id,
                    window_id=history_window(checkpoint.loop_state),
                    histories={
                        "canonical": checkpoint.loop_state.response_items,
                        "initial": checkpoint.loop_state.compaction_initial_input,
                        "native": (checkpoint.continuation_state or {}).get(
                            "input", ()
                        ),
                    },
                )
                serialized["response_history"] = reference
            payload, checkpoint_hash = encode_durable_payload(serialized)
            row = await conn.fetchrow(
                """
                UPDATE rag_intent_checkpoints
                SET status = 'claimed', frontier_index = $4,
                    -- A replay still renews ownership, but retains the existing
                    -- TOAST value instead of rewriting identical large input.
                    checkpoint = CASE WHEN checkpoint = $5::jsonb
                        THEN checkpoint ELSE $5::jsonb END,
                    checkpoint_hash = $8,
                    lease_expires_at = NOW()
                        + make_interval(secs => $7::double precision),
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status = 'claimed' AND lease_id = $6::uuid
                  AND (
                      $4 > frontier_index
                      OR ($4 = frontier_index AND checkpoint = $5::jsonb)
                  )
                RETURNING frontier_index
                """,
                checkpoint.user_id,
                checkpoint.session_id,
                checkpoint.run_id,
                checkpoint.frontier_index,
                payload,
                lease_id,
                self._lease_seconds,
                checkpoint_hash,
            )
            if row is not None:
                await append_response_history(conn, records)
            if row is not None and checkpoint.attribution_snapshot is not None:
                await append_snapshot(
                    conn, checkpoint.attribution_snapshot, user_id=checkpoint.user_id
                )
            if row is not None and context_checkpoint is not None:
                from vestry.runtime.chat_run_events import ChatRunEventStore

                await ChatRunEventStore(
                    memory=self._memory
                ).append_context_checkpoint_on_connection(
                    conn,
                    run_id=checkpoint.run_id,
                    session_id=checkpoint.session_id,
                    user_id=checkpoint.user_id,
                    checkpoint=context_checkpoint,
                )
        return row is not None

    async def seal_admission(
        self,
        checkpoint: IntentFrontierCheckpoint,
        *,
        lease_id: str,
    ) -> bool:
        """Persist the immutable turn contract before the first provider call."""

        if (
            checkpoint.phase != "admitted"
            or checkpoint.frontier_index != 0
            or checkpoint.contract_snapshot is None
        ):
            raise ValueError("sealed admission requires a turn contract")
        serialized = self._checkpoint_payload(checkpoint)
        payload, checkpoint_hash = encode_durable_payload(serialized)
        async with self._memory._connection() as conn, conn.transaction():
            # Use the same lock order as event/terminal publication: run before
            # checkpoint row, then immutable record suffix. No second cursor lock.
            from vestry.runtime.chat_run_events import ChatRunEventStore

            await ChatRunEventStore._lock_run_lifecycle(conn, run_id=checkpoint.run_id)

            row = await conn.fetchrow(
                """
                UPDATE rag_intent_checkpoints
                SET checkpoint = $5::jsonb, checkpoint_hash = $6,
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status = 'claimed' AND lease_id = $4::uuid
                  AND frontier_index = 0
                  AND checkpoint->>'phase' = 'admitted'
                  AND lease_expires_at > NOW()
                RETURNING run_id
                """,
                checkpoint.user_id,
                checkpoint.session_id,
                checkpoint.run_id,
                lease_id,
                payload,
                checkpoint_hash,
            )
            if row is not None and checkpoint.attribution_snapshot is not None:
                await append_snapshot(
                    conn, checkpoint.attribution_snapshot, user_id=checkpoint.user_id
                )
        return row is not None

    async def admission_is_unstarted(
        self, *, user_id: str, session_id: str, run_id: str, lease_id: str
    ) -> bool:
        """A crash before the first frontier can still leave a call or approval."""
        async with self._memory._connection() as conn:
            return await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints c
                    WHERE c.user_id = $1 AND c.session_id = $2 AND c.run_id = $3
                      AND c.status = 'claimed' AND c.lease_id = $4::uuid
                      AND c.lease_expires_at > NOW() AND c.frontier_index = 0
                      AND c.checkpoint->>'phase' = 'admitted'
                      AND NOT EXISTS (
                          SELECT 1 FROM rag_intent_tool_executions
                          WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM rag_tool_continuations
                          WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      )
                )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )

    async def owns_lease(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> bool:
        """Return whether this worker may dispatch more provider/tool work."""

        async with self._memory._connection() as conn:
            value = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND status = 'claimed' AND lease_id = $4::uuid
                      AND lease_expires_at > NOW()
                )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )
        return bool(value)

    @staticmethod
    async def _append_tool_execution_audit(
        conn: Any,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        attempt: DurableToolExecutionAttempt,
        stage: ToolExecutionAuditStage,
        journal_call_id: str | None = None,
        related_attempt_id: uuid.UUID | None = None,
        source_revision: str | None = None,
        outcome: str | None = None,
    ) -> bool:
        """Append one immutable execution fact without storing tool payloads."""

        result = await conn.execute(
            """
            INSERT INTO rag_intent_tool_execution_attempts (
                user_id, session_id, run_id, attempt_id,
                provider_call_id, journal_call_id, related_attempt_id,
                lease_id, provider_turn, tool_name, arguments_hash,
                semantic_key, execution_mode, stage, source_revision, outcome
            )
            VALUES (
                $1, $2, $3, $4::uuid, $5, $6, $7::uuid,
                $8::uuid, $9, $10, $11, $12, $13, $14, $15, $16
            )
            ON CONFLICT (user_id, session_id, run_id, attempt_id, stage)
            DO NOTHING
            """,
            user_id,
            session_id,
            run_id,
            str(attempt.attempt_id),
            attempt.provider_call_id,
            journal_call_id,
            str(related_attempt_id) if related_attempt_id is not None else None,
            lease_id,
            attempt.provider_turn,
            attempt.tool_name,
            attempt.arguments_hash,
            attempt.semantic_key,
            attempt.execution_mode.value,
            stage,
            source_revision,
            outcome,
        )
        return result.endswith(" 1")

    async def admit_tool_execution_attempt(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        attempt: DurableToolExecutionAttempt,
    ) -> bool:
        """Persist every provider-visible logical invocation before dedupe."""

        async with self._memory._connection() as conn, conn.transaction():
            owns = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND status = 'claimed' AND lease_id = $4::uuid
                      AND lease_expires_at > NOW()
                      AND cancel_requested_at IS NULL
                )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )
            if not owns:
                raise DurableIntentLeaseLost(
                    "Durable intent lease was lost before tool admission"
                )
            return await self._append_tool_execution_audit(
                conn,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
                attempt=attempt,
                stage="logical_admitted",
            )

    async def record_tool_execution_stage(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        attempt: DurableToolExecutionAttempt,
        stage: ToolExecutionAuditStage,
        journal_call_id: str | None = None,
        related_attempt_id: uuid.UUID | None = None,
        source_revision: str | None = None,
        outcome: str | None = None,
    ) -> bool:
        """Append a run-owned execution stage while the caller holds the lease."""

        if stage in {
            "logical_admitted",
            "journal_claimed",
            "replay",
            "physical_completed",
            "uncertain",
        }:
            raise ValueError(f"{stage} is owned by the journal admission path")
        async with self._memory._connection() as conn, conn.transaction():
            owns = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND status = 'claimed' AND lease_id = $4::uuid
                      AND lease_expires_at > NOW()
                )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )
            if not owns:
                raise DurableIntentLeaseLost(
                    "Durable intent lease was lost before tool audit publication"
                )
            return await self._append_tool_execution_audit(
                conn,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
                attempt=attempt,
                stage=stage,
                journal_call_id=journal_call_id,
                related_attempt_id=related_attempt_id,
                source_revision=source_revision,
                outcome=outcome,
            )

    async def begin_tool_execution(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        attempt: DurableToolExecutionAttempt,
    ) -> DurableToolExecutionDecision:
        """Claim one call or replay its canonical completed output.

        Provider call IDs are transport identities, so retries may allocate a
        fresh one.  The journal keeps the first call ID as the canonical row
        while matching successful results by their declared semantic identity.
        An unresolved write also blocks the same tool and canonical arguments
        across provider turns, including a crash before the next checkpoint.
        Completed writes with a known outcome retain ordinary repeat semantics.
        Only an interrupted read can be retried under a new lease.
        """

        call_id = attempt.provider_call_id
        async with self._memory._connection() as conn, conn.transaction():
            owns = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND status = 'claimed' AND lease_id = $4::uuid
                      AND lease_expires_at > NOW()
                      AND cancel_requested_at IS NULL
                )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )
            if not owns:
                raise DurableIntentLeaseLost(
                    "Durable intent lease was lost before tool execution"
                )
            lookup_sql = """
                SELECT call_id, tool_name, provider_turn, status,
                       arguments_hash, semantic_key, execution_mode,
                       lease_id, output
                FROM rag_intent_tool_executions
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND (
                      call_id = $4
                      OR (tool_name = $5 AND semantic_key = $6 AND (
                          execution_mode <> 'read' OR status <> 'completed'
                          OR output->>'outcome_kind' = 'succeeded'
                      ))
                      OR (
                          tool_name = $5 AND arguments_hash = $7
                          AND execution_mode <> 'read'
                          AND (
                              status IN ('executing', 'uncertain')
                              OR output->>'side_effect_state' = 'uncertain'
                          )
                      )
                  )
                ORDER BY (call_id = $4) DESC,
                         (semantic_key = $6) DESC,
                         (status = 'completed') DESC,
                         created_at ASC,
                         call_id ASC
                LIMIT 1
                FOR UPDATE
                """
            lookup_args = (
                user_id,
                session_id,
                run_id,
                call_id,
                attempt.tool_name,
                attempt.semantic_key,
                attempt.arguments_hash,
            )
            row = await conn.fetchrow(lookup_sql, *lookup_args)
            if row is None:
                inserted = await conn.execute(
                    """
                    INSERT INTO rag_intent_tool_executions (
                        user_id, session_id, run_id, call_id, tool_name,
                        provider_turn, arguments_hash, semantic_key,
                        execution_mode, status, lease_id, interrupt_behavior
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9,
                            'executing', $10::uuid, $11)
                    ON CONFLICT DO NOTHING
                    """,
                    user_id,
                    session_id,
                    run_id,
                    call_id,
                    attempt.tool_name,
                    attempt.provider_turn,
                    attempt.arguments_hash,
                    attempt.semantic_key,
                    attempt.execution_mode.value,
                    lease_id,
                    attempt.interrupt_behavior,
                )
                if inserted.endswith(" 1"):
                    await self._append_tool_execution_audit(
                        conn,
                        user_id=user_id,
                        session_id=session_id,
                        run_id=run_id,
                        lease_id=lease_id,
                        attempt=attempt,
                        stage="journal_claimed",
                        journal_call_id=call_id,
                    )
                    return DurableToolExecutionDecision(
                        action="execute",
                        journal_call_id=call_id,
                    )
                # A concurrent owner may have inserted the primary/semantic
                # identity after the initial SELECT. Re-read and classify that
                # canonical row instead of surfacing a unique-key failure.
                row = await conn.fetchrow(lookup_sql, *lookup_args)
                if row is None:
                    raise RuntimeError(
                        "Durable tool execution conflict has no canonical row"
                    )
            journal_call_id = str(row["call_id"])
            if str(row["arguments_hash"]) != attempt.arguments_hash:
                raise RuntimeError(
                    "Provider reused a tool call id with different arguments"
                )
            if (
                journal_call_id == call_id
                and str(row["semantic_key"]) != attempt.semantic_key
            ):
                raise RuntimeError("Durable tool execution logical identity changed")
            stored_execution_mode = ExecutionMode(str(row["execution_mode"]))
            if stored_execution_mode is not attempt.execution_mode:
                raise RuntimeError(
                    "Durable tool execution mode differs from its admitted contract"
                )
            if journal_call_id == call_id and (
                str(row["tool_name"]) != attempt.tool_name
                or int(row["provider_turn"]) != attempt.provider_turn
            ):
                raise RuntimeError(
                    "Provider reused a tool call id for a different tool invocation"
                )
            status = str(row["status"])
            if status == "completed":
                await self._append_tool_execution_audit(
                    conn,
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                    attempt=attempt,
                    stage="replay",
                    journal_call_id=journal_call_id,
                )
                return DurableToolExecutionDecision(
                    action="replay",
                    journal_call_id=journal_call_id,
                    output=self._memory._parse_jsonb(row.get("output")),
                )
            can_retry_read = (
                stored_execution_mode is ExecutionMode.READ
                and attempt.execution_mode is ExecutionMode.READ
            )
            if can_retry_read:
                await conn.execute(
                    """
                    UPDATE rag_intent_tool_executions
                    SET status = 'executing', lease_id = $5::uuid,
                        updated_at = NOW()
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND call_id = $4
                    """,
                    user_id,
                    session_id,
                    run_id,
                    journal_call_id,
                    lease_id,
                )
                await self._append_tool_execution_audit(
                    conn,
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                    attempt=attempt,
                    stage="journal_claimed",
                    journal_call_id=journal_call_id,
                )
                return DurableToolExecutionDecision(
                    action="execute",
                    journal_call_id=journal_call_id,
                )
            await conn.execute(
                """
                UPDATE rag_intent_tool_executions
                SET status = 'uncertain', updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND call_id = $4 AND status <> 'completed'
                """,
                user_id,
                session_id,
                run_id,
                journal_call_id,
            )
            await self._append_tool_execution_audit(
                conn,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
                attempt=attempt,
                stage="uncertain",
                journal_call_id=journal_call_id,
            )
            return DurableToolExecutionDecision(
                action="uncertain",
                journal_call_id=journal_call_id,
            )

    async def analysis_outcomes(self, *, user_id, session_id, turn_ids):
        """Small lifecycle projections for yielded commands, even if Stop cut off a poll event."""
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT ON (run_id, cmd.execution_id)
                       run_id, cmd.execution_id, cmd.workspace_id, cmd.status,
                       cmd.duration_ms, cmd.exit_code, cmd.error_code, cmd.error_message
                FROM rag_intent_tool_executions e
                CROSS JOIN LATERAL jsonb_to_record(e.output->'canonical_output') AS cmd(
                    execution_id text, workspace_id text, status text, duration_ms bigint,
                    exit_code int, error_code text, error_message text)
                WHERE user_id = $1 AND session_id = $2 AND run_id = ANY($3::text[])
                  AND e.status = 'completed' AND tool_name IN ('analysis_exec', 'analysis_write')
                  AND jsonb_typeof(e.output->'canonical_output') = 'object'
                  AND cmd.execution_id IS NOT NULL
                  AND (tool_name = 'analysis_write' OR cmd.status = 'running')
                ORDER BY run_id, cmd.execution_id, (cmd.status <> 'running') DESC,
                         updated_at DESC, call_id
                """,
                user_id,
                session_id,
                list(turn_ids),
            )
        return [dict(row) for row in rows]

    async def read_completed_tool_executions(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        tool_names: tuple[str, ...],
    ) -> tuple[dict[str, Any], ...]:
        """Read current-run receipts independently of compacted model history."""
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT execution.call_id, execution.tool_name,
                       execution.provider_turn, execution.output,
                       ARRAY(
                           SELECT DISTINCT attempt.provider_call_id
                           FROM rag_intent_tool_execution_attempts attempt
                           WHERE attempt.user_id = execution.user_id
                             AND attempt.session_id = execution.session_id
                             AND attempt.run_id = execution.run_id
                             AND attempt.journal_call_id = execution.call_id
                             AND attempt.stage = 'replay'
                       ) AS replay_call_ids
                FROM rag_intent_tool_executions execution
                WHERE execution.user_id = $1 AND execution.session_id = $2
                  AND execution.run_id = $3 AND execution.status = 'completed'
                  AND execution.tool_name = ANY($4::text[])
                ORDER BY execution.provider_turn, execution.call_id
                """,
                user_id,
                session_id,
                run_id,
                list(tool_names),
            )
        return tuple(dict(row) for row in rows)

    async def complete_tool_execution(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        attempt: DurableToolExecutionAttempt,
        journal_call_id: str,
        output: Any,
        source_revision: str | None,
        outcome: str,
    ) -> bool:
        payload = json.dumps(
            output,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        async with self._memory._connection() as conn, conn.transaction():
            result = await conn.execute(
                """
                UPDATE rag_intent_tool_executions
                SET status = 'completed', output = $6::jsonb, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND call_id = $4 AND lease_id = $5::uuid
                  AND status = 'executing'
                  AND EXISTS (
                      SELECT 1 FROM rag_intent_checkpoints checkpoint
                      WHERE checkpoint.user_id = $1
                        AND checkpoint.session_id = $2
                        AND checkpoint.run_id = $3
                        AND checkpoint.status = 'claimed'
                        AND checkpoint.lease_id = $5::uuid
                        AND checkpoint.lease_expires_at > NOW()
                  )
                """,
                user_id,
                session_id,
                run_id,
                journal_call_id,
                lease_id,
                payload,
            )
            if not result.endswith(" 1"):
                raise DurableIntentLeaseLost(
                    "Durable tool result could not be committed by its execution lease"
                )
            # A preparation rejection closes the journal without executing the
            # handler. Keep it out of physical-execution accounting.
            if (
                not isinstance(output, Mapping)
                or output.get("execution_state") != "not_started"
            ):
                await self._append_tool_execution_audit(
                    conn,
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                    attempt=attempt,
                    stage="physical_completed",
                    journal_call_id=journal_call_id,
                    source_revision=source_revision,
                    outcome=outcome,
                )
        return True

    async def renew(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> bool:
        """Renew an intent and every warm permission claim sharing its lease.

        A live permission waiter deliberately claims its continuation with the
        already-owned intent lease.  Renewing those rows here prevents the
        continuation TTL from expiring independently while the original
        worker is still healthy.
        """

        async with self._memory._connection() as conn, conn.transaction():
            result = await conn.execute(
                """
                UPDATE rag_intent_checkpoints
                SET lease_expires_at = NOW()
                        + make_interval(secs => $5::double precision),
                    updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status = 'claimed' AND lease_id = $4::uuid
                  AND lease_expires_at > NOW()
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
                self._lease_seconds,
            )
            if not result.endswith(" 1"):
                return False
            await conn.execute(
                """
                UPDATE rag_tool_continuations
                SET lease_expires_at = NOW()
                        + make_interval(secs => $5::double precision),
                    updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status = 'claimed' AND lease_id = $4::uuid
                  AND lease_expires_at > NOW()
                  AND EXISTS (
                      SELECT 1
                      FROM rag_intent_checkpoints checkpoint
                      WHERE checkpoint.user_id = $1
                        AND checkpoint.session_id = $2
                        AND checkpoint.run_id = $3
                        AND checkpoint.status = 'claimed'
                        AND checkpoint.lease_id = $4::uuid
                        AND checkpoint.lease_expires_at > NOW()
                  )
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
                self._lease_seconds,
            )
        return True

    async def list_states(
        self,
        *,
        user_id: str,
        session_id: str,
    ) -> tuple[DurableIntentState, ...]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT run_id, status,
                       CASE
                           WHEN status = 'active' THEN TRUE
                           WHEN status = 'claimed' AND (
                               lease_expires_at IS NULL OR lease_expires_at <= NOW()
                           ) THEN TRUE
                           ELSE FALSE
                       END AS recoverable,
                       CASE
                           WHEN status = 'claimed' AND lease_expires_at > NOW()
                           THEN EXTRACT(EPOCH FROM (lease_expires_at - NOW()))
                           ELSE NULL
                       END AS retry_after_seconds
                FROM rag_intent_checkpoints
                WHERE user_id = $1 AND session_id = $2
                  AND status IN ('active', 'claimed')
                ORDER BY updated_at ASC, run_id ASC
                """,
                user_id,
                session_id,
            )
        return tuple(
            DurableIntentState(
                run_id=str(row["run_id"]),
                status=str(row["status"]),
                recoverable=bool(row["recoverable"]),
                retry_after_seconds=(
                    float(row["retry_after_seconds"])
                    if row.get("retry_after_seconds") is not None
                    else None
                ),
            )
            for row in rows
        )

    async def list_recoverable_sessions(self) -> tuple[DurableIntentSession, ...]:
        """Discover sessions that must be rehydrated after process startup."""

        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT user_id, session_id
                FROM rag_intent_checkpoints
                WHERE status IN ('active', 'claimed')
                ORDER BY user_id, session_id
                """
            )
        return tuple(
            DurableIntentSession(
                user_id=str(row["user_id"]),
                session_id=str(row["session_id"]),
            )
            for row in rows
        )

    async def claim(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> DurableIntentClaim | None:
        lease_id = str(uuid.uuid4())
        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE rag_intent_checkpoints
                SET status = 'claimed', lease_id = $4::uuid,
                    lease_expires_at = NOW()
                        + make_interval(secs => $5::double precision),
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status IN ('active', 'claimed')
                  AND cancel_requested_at IS NULL
                  AND (
                      status = 'active' OR lease_expires_at IS NULL
                      OR lease_expires_at <= NOW()
                  )
                RETURNING checkpoint, checkpoint_hash
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
                self._lease_seconds,
            )
        if row is None:
            return None
        return await self._validated_claim(
            row,
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
        )

    async def claim_for_tool_continuation(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        call_id: str,
        continuation_lease_id: str,
    ) -> DurableIntentClaim | None:
        """Transfer one intent to its exclusively claimed permission frontier.

        The continuation row is the authority that permits replacing an
        otherwise healthy intent lease: the old worker is waiting at the user
        decision boundary and must be fenced before the approved handler can
        run elsewhere.  Both rows leave the transaction with the same lease
        and expiry, so there is no side-effect window with split ownership.
        """

        try:
            uuid.UUID(continuation_lease_id)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("tool continuation lease must be a UUID") from exc
        if not call_id.strip():
            raise ValueError("tool continuation call id is required")

        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE rag_intent_checkpoints AS checkpoint
                SET status = 'claimed', lease_id = $5::uuid,
                    lease_expires_at = NOW()
                        + make_interval(secs => $6::double precision),
                    version = version + 1, updated_at = NOW()
                WHERE checkpoint.user_id = $1
                  AND checkpoint.session_id = $2
                  AND checkpoint.run_id = $3
                  AND checkpoint.status IN ('active', 'claimed')
                  AND checkpoint.cancel_requested_at IS NULL
                  AND EXISTS (
                      SELECT 1
                      FROM rag_tool_continuations AS continuation
                      WHERE continuation.user_id = $1
                        AND continuation.session_id = $2
                        AND continuation.run_id = $3
                        AND continuation.call_id = $4
                        AND continuation.status = 'claimed'
                        AND continuation.lease_id = $5::uuid
                        AND continuation.lease_expires_at > NOW()
                  )
                RETURNING checkpoint.checkpoint, checkpoint.checkpoint_hash
                """,
                user_id,
                session_id,
                run_id,
                call_id,
                continuation_lease_id,
                self._lease_seconds,
            )
            if row is None:
                return None
            continued = await conn.execute(
                """
                UPDATE rag_tool_continuations
                SET lease_expires_at = NOW()
                        + make_interval(secs => $6::double precision),
                    updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND call_id = $4 AND status = 'claimed'
                  AND lease_id = $5::uuid AND lease_expires_at > NOW()
                """,
                user_id,
                session_id,
                run_id,
                call_id,
                continuation_lease_id,
                self._lease_seconds,
            )
            if not continued.endswith(" 1"):
                raise DurableIntentLeaseLost(
                    "Tool continuation lease was lost during intent takeover"
                )
        return await self._validated_claim(
            row,
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=continuation_lease_id,
        )

    async def renew_for_tool_continuation(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        call_id: str,
        lease_id: str,
    ) -> bool:
        """Atomically renew the paired detached-continuation ownership rows."""

        try:
            async with self._memory._connection() as conn, conn.transaction():
                checkpoint_result = await conn.execute(
                    """
                    UPDATE rag_intent_checkpoints AS checkpoint
                    SET lease_expires_at = NOW()
                            + make_interval(secs => $6::double precision),
                        updated_at = NOW()
                    WHERE checkpoint.user_id = $1
                      AND checkpoint.session_id = $2
                      AND checkpoint.run_id = $3
                      AND checkpoint.status = 'claimed'
                      AND checkpoint.lease_id = $5::uuid
                      AND checkpoint.lease_expires_at > NOW()
                      AND EXISTS (
                          SELECT 1
                          FROM rag_tool_continuations AS continuation
                          WHERE continuation.user_id = $1
                            AND continuation.session_id = $2
                            AND continuation.run_id = $3
                            AND continuation.call_id = $4
                            AND continuation.status = 'claimed'
                            AND continuation.lease_id = $5::uuid
                            AND continuation.lease_expires_at > NOW()
                      )
                    """,
                    user_id,
                    session_id,
                    run_id,
                    call_id,
                    lease_id,
                    self._lease_seconds,
                )
                if not checkpoint_result.endswith(" 1"):
                    return False
                continuation_result = await conn.execute(
                    """
                    UPDATE rag_tool_continuations
                    SET lease_expires_at = NOW()
                            + make_interval(secs => $6::double precision),
                        updated_at = NOW()
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND call_id = $4 AND status = 'claimed'
                      AND lease_id = $5::uuid AND lease_expires_at > NOW()
                    """,
                    user_id,
                    session_id,
                    run_id,
                    call_id,
                    lease_id,
                    self._lease_seconds,
                )
                if not continuation_result.endswith(" 1"):
                    raise _ToolContinuationLeaseRenewalLost
        except _ToolContinuationLeaseRenewalLost:
            return False
        return True

    def _validated_checkpoint_payload(
        self, row: Mapping[str, Any], *, user_id: str, session_id: str, run_id: str
    ) -> Mapping[str, Any]:
        raw = self._memory._parse_jsonb(row.get("checkpoint"))
        if not isinstance(raw, Mapping):
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint is not a JSON object"
            )
        if stable_payload_sha256(raw) != row.get("checkpoint_hash"):
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint hash is invalid"
            )
        if (raw.get("user_id"), raw.get("session_id"), raw.get("run_id")) != (
            user_id,
            session_id,
            run_id,
        ):
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint identity does not match its row"
            )
        return raw

    async def _validate_checkpoint_row(
        self,
        row: Mapping[str, Any],
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> IntentFrontierCheckpoint:
        raw = self._validated_checkpoint_payload(
            row, user_id=user_id, session_id=session_id, run_id=run_id
        )
        try:
            async with self._memory._connection() as conn:
                raw = await hydrate_response_history(
                    conn, raw, user_id=user_id, session_id=session_id, run_id=run_id
                )
                if frontier := raw.get("attribution_snapshot"):
                    raw = {
                        **raw,
                        "attribution_snapshot": await load_snapshot(
                            conn, frontier, user_id=user_id
                        ),
                    }
            checkpoint = IntentFrontierCheckpoint.model_validate(raw)
        except Exception as exc:
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint schema is invalid"
            ) from exc
        return checkpoint

    async def read_terminal_snapshot(
        self, *, user_id: str, session_id: str, run_id: str
    ) -> IntentTerminalSnapshot | None:
        """Retain committed canonical items and the existing proof reference."""
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT checkpoint, checkpoint_hash FROM rag_intent_checkpoints "
                "WHERE user_id=$1 AND session_id=$2 AND run_id=$3",
                user_id,
                session_id,
                run_id,
            )
            if row is None:
                return None
            raw = self._validated_checkpoint_payload(
                row, user_id=user_id, session_id=session_id, run_id=run_id
            )
            if raw.get("loop_state") is None:
                return None
            try:
                streams = await load_response_history_streams(
                    conn,
                    raw["response_history"],
                    user_id=user_id,
                    session_id=session_id,
                    run_id=run_id,
                    kinds=("canonical",),
                )
                return IntentTerminalSnapshot(
                    response_items=tuple(streams["canonical"]),
                    attribution_frontier=raw.get("attribution_snapshot"),
                )
            except Exception as exc:
                raise DurableIntentCorruption(
                    "Stored terminal history is invalid"
                ) from exc

    async def read_checkpoint(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> IntentFrontierCheckpoint | None:
        """Read the last committed frontier without claiming or executing it."""
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT checkpoint, checkpoint_hash FROM rag_intent_checkpoints "
                "WHERE user_id = $1 AND session_id = $2 AND run_id = $3",
                user_id,
                session_id,
                run_id,
            )
        return (
            await self._validate_checkpoint_row(
                row,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
            )
            if row is not None
            else None
        )

    async def _validated_claim(
        self,
        row: Mapping[str, Any],
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> DurableIntentClaim:
        """Validate a newly fenced checkpoint before any provider/tool work."""
        try:
            checkpoint = await self._validate_checkpoint_row(
                row,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
            )
        except DurableIntentCorruption:
            await self.abandon(
                user_id=user_id, session_id=session_id, run_id=run_id, lease_id=lease_id
            )
            raise
        return DurableIntentClaim(checkpoint=checkpoint, lease_id=lease_id)

    async def complete(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str | None = None,
    ) -> bool:
        return await self._terminalize(
            status="completed",
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
        )

    async def abandon(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str | None = None,
    ) -> bool:
        return await self._terminalize(
            status="abandoned",
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            lease_id=lease_id,
        )

    async def release(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> bool:
        async with self._memory._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_intent_checkpoints
                SET status = 'active', lease_id = NULL, lease_expires_at = NULL,
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status = 'claimed' AND lease_id = $4::uuid
                  AND cancel_requested_at IS NULL
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
            )
        return result.endswith(" 1")

    async def request_cancellation(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> str | None:
        """Latch cancellation for one exact active run without stealing its lease."""

        async with self._memory._connection() as conn:
            return await conn.fetchval(
                """
                UPDATE rag_intent_checkpoints
                SET cancel_requested_at = COALESCE(cancel_requested_at, NOW()),
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status IN ('active', 'claimed')
                RETURNING status
                """,
                user_id,
                session_id,
                run_id,
            )

    async def cancellation_requested(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> bool:
        """Read the durable cancellation signal for the current lease owner."""

        async with self._memory._connection() as conn:
            return bool(
                await conn.fetchval(
                    """
                    SELECT cancel_requested_at IS NOT NULL
                    FROM rag_intent_checkpoints checkpoint
                    WHERE checkpoint.user_id = $1
                      AND checkpoint.session_id = $2
                      AND checkpoint.run_id = $3
                      AND checkpoint.status = 'claimed'
                      AND checkpoint.lease_id = $4::uuid
                      AND checkpoint.lease_expires_at > NOW()
                    """,
                    user_id,
                    session_id,
                    run_id,
                    lease_id,
                )
            )

    async def abandon_unclaimed_cancellation(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> bool:
        """Retire a cancelled frontier when no executor owns a valid lease.

        Expiry fences a crashed worker just as an explicit release does. Keep
        tool execution journals intact: an interrupted run does not imply its
        already-started side effects were rolled back.
        """

        async with self._memory._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_intent_checkpoints
                SET status = 'abandoned',
                    lease_id = NULL, lease_expires_at = NULL,
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND cancel_requested_at IS NOT NULL
                  AND (
                      (status = 'active' AND lease_id IS NULL)
                      OR (status = 'claimed' AND (
                          lease_expires_at IS NULL OR lease_expires_at <= NOW()
                      ))
                  )
                """,
                user_id,
                session_id,
                run_id,
            )
        return result.endswith(" 1")

    async def exists_active(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> bool:
        async with self._memory._connection() as conn:
            value = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND status IN ('active', 'claimed')
                )
                """,
                user_id,
                session_id,
                run_id,
            )
        return bool(value)

    async def _terminalize(
        self,
        *,
        status: Literal["completed", "abandoned"],
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str | None,
    ) -> bool:
        async with self._memory._connection() as conn, conn.transaction():
            result = await conn.execute(
                """
                UPDATE rag_intent_checkpoints
                SET status = $4,
                    checkpoint = CASE WHEN $4 = 'completed'
                        THEN '{}'::jsonb ELSE checkpoint END,
                    checkpoint_hash = CASE WHEN $4 = 'completed'
                        THEN $6 ELSE checkpoint_hash END,
                    lease_id = NULL, lease_expires_at = NULL,
                    version = version + 1, updated_at = NOW()
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND status IN ('active', 'claimed')
                  AND ($5::uuid IS NULL OR lease_id = $5::uuid)
                """,
                user_id,
                session_id,
                run_id,
                status,
                lease_id,
                stable_payload_sha256({}),
            )
            if status == "completed" and result.endswith(" 1"):
                # Completion clears the checkpoint. A permission continuation
                # may still reference the same immutable history window.
                await conn.execute(
                    """
                    DELETE FROM rag_response_history_records AS history
                    WHERE user_id=$1 AND session_id=$2 AND run_id=$3
                      AND NOT EXISTS (
                        SELECT 1 FROM rag_tool_continuations c
                        WHERE c.user_id=history.user_id AND c.session_id=history.session_id
                          AND c.run_id=history.run_id
                          AND c.snapshot->'response_history'->>'window_id'=history.window_id
                      )
                    """,
                    user_id, session_id, run_id,
                )
        return result.endswith(" 1")


class NullDurableIntentCheckpointStore:
    """Adapter for runtimes/tests without the durable memory database."""

    async def analysis_outcomes(self, **_kwargs):
        return []

    async def read_terminal_snapshot(
        self, **_kwargs: Any
    ) -> IntentTerminalSnapshot | None:
        return None

    async def read_checkpoint(self, **_kwargs: Any) -> IntentFrontierCheckpoint | None:
        return None

    async def admit(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def save(self, *_args: Any, **_kwargs: Any) -> bool:
        return False

    async def seal_admission(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def renew(self, **_kwargs: Any) -> bool:
        return True

    async def owns_lease(self, **_kwargs: Any) -> bool:
        return True

    async def admit_tool_execution_attempt(self, **_kwargs: Any) -> bool:
        return True

    async def record_tool_execution_stage(self, **_kwargs: Any) -> bool:
        return True

    async def begin_tool_execution(self, **kwargs: Any) -> DurableToolExecutionDecision:
        attempt = kwargs["attempt"]
        if not isinstance(attempt, DurableToolExecutionAttempt):
            raise TypeError("durable tool execution attempt is required")
        return DurableToolExecutionDecision(
            action="execute",
            journal_call_id=attempt.provider_call_id,
        )

    async def complete_tool_execution(self, **_kwargs: Any) -> bool:
        return True

    async def list_states(self, **_kwargs: Any) -> tuple[DurableIntentState, ...]:
        return ()

    async def list_recoverable_sessions(self) -> tuple[DurableIntentSession, ...]:
        return ()

    async def claim(self, **_kwargs: Any) -> DurableIntentClaim | None:
        return None

    async def claim_for_tool_continuation(
        self, **_kwargs: Any
    ) -> DurableIntentClaim | None:
        return None

    async def renew_for_tool_continuation(self, **_kwargs: Any) -> bool:
        return True

    async def complete(self, **_kwargs: Any) -> bool:
        return False

    async def abandon(self, **_kwargs: Any) -> bool:
        return False

    async def release(self, **_kwargs: Any) -> bool:
        return False

    async def exists_active(self, **_kwargs: Any) -> bool:
        return False

    async def request_cancellation(self, **_kwargs: Any) -> str | None:
        return "claimed"

    async def cancellation_requested(self, **_kwargs: Any) -> bool:
        return True

    async def abandon_unclaimed_cancellation(self, **_kwargs: Any) -> bool:
        return False


__all__ = [
    "DurableIntentCheckpointStore",
    "DurableIntentClaim",
    "DurableIntentCorruption",
    "DurableIntentLeaseLost",
    "DurableIntentSession",
    "DurableIntentState",
    "DurableToolExecutionAttempt",
    "DurableToolExecutionDecision",
    "IntentContractSnapshot",
    "IntentFrontierCheckpoint",
    "IntentFrontierCompaction",
    "IntentFrontierState",
    "NullDurableIntentCheckpointStore",
    "ToolExecutionAuditStage",
    "is_retryable_intent_failure",
    "stable_payload_sha256",
]
