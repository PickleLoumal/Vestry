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
from typing import Any, Literal

from pydantic import Field, model_validator

from vestry.runtime.contracts import (
    FrozenJsonObject,
    FrozenJsonValue,
    PreservedText,
    RuntimeModel,
)


class IntentContractSnapshot(RuntimeModel):
    """Immutable turn contract retained across deploys and compaction."""

    # Prompt bytes are part of the integrity boundary.  RuntimeModel normally
    # trims strings, which used to make a prompt ending in whitespace disagree
    # with the digest computed immediately before model construction.
    system_prompt: PreservedText = Field(min_length=1)
    system_prompt_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    tool_schema_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    provider: str = Field(min_length=1)
    provider_model: str = Field(min_length=1)
    attribution_contract_version: str = "1"

    @classmethod
    def create(
        cls,
        *,
        system_prompt: str,
        tool_schema_sha256: str,
        provider: str,
        provider_model: str,
    ) -> IntentContractSnapshot:
        """Capture the exact prompt and its digest as one invariant."""

        return cls(
            system_prompt=system_prompt,
            system_prompt_sha256=stable_payload_sha256(system_prompt),
            tool_schema_sha256=tool_schema_sha256,
            provider=provider,
            provider_model=provider_model,
        )

    @model_validator(mode="after")
    def _validate_system_prompt_digest(self) -> IntentContractSnapshot:
        if stable_payload_sha256(self.system_prompt) != self.system_prompt_sha256:
            raise ValueError("durable intent system prompt hash is invalid")
        return self


class IntentFrontierCheckpoint(RuntimeModel):
    """Admission or exact restart point immediately before a provider request."""

    schema_version: Literal[1, 2] = 2
    phase: Literal["admitted", "frontier"] = "frontier"
    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    query: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    provider_model: str = Field(min_length=1)
    provider_options: FrozenJsonObject | None = None
    runtime_metadata: FrozenJsonObject
    frontier_index: int = Field(ge=0)
    previous_response_id: str | None = Field(default=None, min_length=1)
    continuation_state: FrozenJsonObject | None = None
    loop_state: FrozenJsonObject = Field(default_factory=dict)
    next_input: FrozenJsonValue = Field(default_factory=list)
    attribution_snapshot: FrozenJsonObject | None = None
    tool_runtime_state: FrozenJsonObject | None = None
    contract_snapshot: IntentContractSnapshot | None = None
    compacted: bool = False

    def resume_payload(self, *, lease_id: str) -> dict[str, Any]:
        """Return the model-loop payload restored by ``SynthesisNodeService``."""

        if self.phase == "admitted" or self.frontier_index == 0:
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
            "compacted": self.compacted,
        }


class DurableIntentLeaseLost(RuntimeError):
    """The active worker no longer owns the intent execution lease."""

    retryable = True


class DurableIntentCorruption(RuntimeError):
    """A persisted checkpoint failed its server-owned integrity contract."""

    retryable = False


def stable_payload_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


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
    output: Any = None


@dataclass(frozen=True, slots=True)
class IntentFrontierState:
    """Provider-independent state at a committed tool frontier."""

    frontier_index: int
    provider_model: str
    previous_response_id: str | None
    continuation_state: dict[str, Any] | None
    next_input: list[dict[str, Any]]
    loop_state: dict[str, Any]
    response_items: tuple[dict[str, Any], ...]
    provider_prompt_tokens: int | None = None
    compacted: bool = False


@dataclass(frozen=True, slots=True)
class IntentFrontierCompaction:
    """A fresh provider chain produced at a safe frontier."""

    next_input: list[dict[str, Any]]
    response_items: tuple[dict[str, Any], ...]


class DurableIntentCheckpointStore:
    """Lease-backed Postgres adapter for private intent checkpoints."""

    def __init__(self, *, memory: Any, lease_seconds: float = 180.0) -> None:
        self._memory = memory
        self._lease_seconds = max(10.0, float(lease_seconds))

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
        payload = json.dumps(
            checkpoint.model_dump(mode="json", exclude_none=True),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        checkpoint_hash = stable_payload_sha256(
            checkpoint.model_dump(mode="json", exclude_none=True)
        )
        async with self._memory._connection() as conn:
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
        return row is not None

    async def save(
        self,
        checkpoint: IntentFrontierCheckpoint,
        *,
        lease_id: str,
    ) -> bool:
        """Atomically advance an admitted run owned by ``lease_id``.

        A stale worker cannot overwrite a newer frontier or a checkpoint whose
        lease has moved to another actor.
        """

        payload = json.dumps(
            checkpoint.model_dump(mode="json", exclude_none=True),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        checkpoint_hash = stable_payload_sha256(
            checkpoint.model_dump(mode="json", exclude_none=True)
        )
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE rag_intent_checkpoints
                SET status = 'claimed', frontier_index = $4,
                    checkpoint = $5::jsonb,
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
        serialized = checkpoint.model_dump(mode="json", exclude_none=True)
        payload = json.dumps(
            serialized,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        checkpoint_hash = stable_payload_sha256(serialized)
        async with self._memory._connection() as conn:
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
        return row is not None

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

    async def begin_tool_execution(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        call_id: str,
        provider_turn: int,
        tool_name: str,
        arguments: Mapping[str, Any],
        read_only: bool,
    ) -> DurableToolExecutionDecision:
        """Claim one call or replay its canonical completed output.

        An interrupted read can be retried under a new lease.  An interrupted
        write is deliberately marked uncertain: the runtime must reconcile it
        rather than guessing whether an external side effect committed.
        """

        arguments_hash = stable_payload_sha256(dict(arguments))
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
                    "Durable intent lease was lost before tool execution"
                )
            row = await conn.fetchrow(
                """
                SELECT status, arguments_hash, read_only, lease_id, output
                FROM rag_intent_tool_executions
                WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                  AND (
                      call_id = $4
                      OR (
                          read_only = FALSE AND provider_turn = $5
                          AND tool_name = $6 AND arguments_hash = $7
                      )
                  )
                FOR UPDATE
                """,
                user_id,
                session_id,
                run_id,
                call_id,
                provider_turn,
                tool_name,
                arguments_hash,
            )
            if row is None:
                await conn.execute(
                    """
                    INSERT INTO rag_intent_tool_executions (
                        user_id, session_id, run_id, call_id, tool_name,
                        provider_turn, arguments_hash, read_only, status, lease_id
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8,
                            'executing', $9::uuid)
                    """,
                    user_id,
                    session_id,
                    run_id,
                    call_id,
                    tool_name,
                    provider_turn,
                    arguments_hash,
                    read_only,
                    lease_id,
                )
                return DurableToolExecutionDecision(action="execute")
            if str(row["arguments_hash"]) != arguments_hash:
                raise RuntimeError(
                    "Provider reused a tool call id with different arguments"
                )
            status = str(row["status"])
            if status == "completed":
                return DurableToolExecutionDecision(
                    action="replay",
                    output=self._memory._parse_jsonb(row.get("output")),
                )
            previous_lease = str(row["lease_id"])
            can_retry_read = bool(row["read_only"]) and read_only
            if can_retry_read and previous_lease != lease_id:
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
                    call_id,
                    lease_id,
                )
                return DurableToolExecutionDecision(action="execute")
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
                call_id,
            )
            return DurableToolExecutionDecision(action="uncertain")

    async def complete_tool_execution(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
        call_id: str,
        output: Any,
    ) -> bool:
        payload = json.dumps(
            output,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        async with self._memory._connection() as conn:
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
                call_id,
                lease_id,
                payload,
            )
        if not result.endswith(" 1"):
            raise DurableIntentLeaseLost(
                "Durable tool result could not be committed by its execution lease"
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
        async with self._memory._connection() as conn:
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
        return result.endswith(" 1")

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
        raw = self._memory._parse_jsonb(row.get("checkpoint"))
        if not isinstance(raw, Mapping):
            await self.abandon(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
            )
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint is not a JSON object"
            )
        expected_hash = row.get("checkpoint_hash")
        if (
            not isinstance(expected_hash, str)
            or stable_payload_sha256(raw) != expected_hash
        ):
            await self.abandon(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
            )
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint hash is invalid"
            )
        try:
            checkpoint = IntentFrontierCheckpoint.model_validate(raw)
        except Exception as exc:
            await self.abandon(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                lease_id=lease_id,
            )
            raise DurableIntentCorruption(
                "Stored durable intent checkpoint schema is invalid"
            ) from exc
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
                """,
                user_id,
                session_id,
                run_id,
                lease_id,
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
        async with self._memory._connection() as conn:
            result = await conn.execute(
                """
                UPDATE rag_intent_checkpoints
                SET status = $4, checkpoint = '{}'::jsonb,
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
            )
        return result.endswith(" 1")


class NullDurableIntentCheckpointStore:
    """Adapter for runtimes/tests without the durable memory database."""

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

    async def begin_tool_execution(
        self, **_kwargs: Any
    ) -> DurableToolExecutionDecision:
        return DurableToolExecutionDecision(action="execute")

    async def complete_tool_execution(self, **_kwargs: Any) -> bool:
        return True

    async def list_states(self, **_kwargs: Any) -> tuple[DurableIntentState, ...]:
        return ()

    async def list_recoverable_sessions(self) -> tuple[DurableIntentSession, ...]:
        return ()

    async def claim(self, **_kwargs: Any) -> DurableIntentClaim | None:
        return None

    async def complete(self, **_kwargs: Any) -> bool:
        return False

    async def abandon(self, **_kwargs: Any) -> bool:
        return False

    async def release(self, **_kwargs: Any) -> bool:
        return False

    async def exists_active(self, **_kwargs: Any) -> bool:
        return False


__all__ = [
    "DurableIntentCheckpointStore",
    "DurableIntentClaim",
    "DurableIntentCorruption",
    "DurableIntentLeaseLost",
    "DurableIntentSession",
    "DurableIntentState",
    "DurableToolExecutionDecision",
    "IntentContractSnapshot",
    "IntentFrontierCheckpoint",
    "IntentFrontierCompaction",
    "IntentFrontierState",
    "NullDurableIntentCheckpointStore",
    "stable_payload_sha256",
]
