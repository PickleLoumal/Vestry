"""Append-only tool-execution telemetry for the archived Vestry runtime.

This module is copied into the clean old-arm source tree by
``install_old_arm_telemetry.py``.  It intentionally knows nothing about the
new Vestry Loop or its deduplication rules.  Its only responsibility is to
append payload-free observations to the shared acceptance schema.

Telemetry is fail-open: a missing audit relation or a transient audit write
must never change the archived runtime's tool dispatch, replay, uncertainty,
or completion decision.  The live acceptance harness separately fails its
observability gates when these facts are absent or incomplete.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from vestry.runtime.durable_intent import stable_payload_sha256

logger = logging.getLogger(__name__)
OVERLAY_REVISION = "vestry-old-arm-tool-audit-v1"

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
class OldArmToolExecutionAttempt:
    """One old-runtime provider invocation with a comparison-stable identity."""

    attempt_id: uuid.UUID
    provider_call_id: str
    provider_turn: int
    tool_name: str
    arguments_hash: str
    semantic_key: str
    read_only: bool

    @classmethod
    def create(
        cls,
        *,
        provider_call_id: str,
        provider_turn: int,
        tool_name: str,
        arguments: Mapping[str, Any],
        read_only: bool,
    ) -> OldArmToolExecutionAttempt:
        call_id = provider_call_id.strip()
        name = tool_name.strip()
        if not call_id:
            raise ValueError("tool execution attempt requires a provider call id")
        if provider_turn < 0:
            raise ValueError("tool execution provider turn must be non-negative")
        if not name:
            raise ValueError("tool execution attempt requires a tool name")
        arguments_hash = stable_payload_sha256(dict(arguments))
        return cls(
            attempt_id=uuid.uuid4(),
            provider_call_id=call_id,
            provider_turn=provider_turn,
            tool_name=name,
            arguments_hash=arguments_hash,
            semantic_key=f"{name}:{arguments_hash}",
            read_only=read_only,
        )


class OldArmToolExecutionAudit:
    """Best-effort append-only observer over the old durable store connection."""

    def __init__(
        self,
        *,
        intent_store: Any,
        user_id: str,
        session_id: str,
        run_id: str,
        lease_id: str,
    ) -> None:
        self._intent_store = intent_store
        self._user_id = user_id
        self._session_id = session_id
        self._run_id = run_id
        self._lease_id = lease_id

    async def record(
        self,
        attempt: OldArmToolExecutionAttempt,
        stage: ToolExecutionAuditStage,
        *,
        journal_call_id: str | None = None,
        result_source_revision: str | None = None,
        outcome: str | None = None,
    ) -> bool:
        """Append one fact without reading or mutating the canonical journal."""

        try:
            memory = self._intent_store._memory
            async with memory._connection() as conn:
                result = await conn.execute(
                    """
                    INSERT INTO rag_intent_tool_execution_attempts (
                        user_id, session_id, run_id, attempt_id,
                        provider_call_id, journal_call_id, related_attempt_id,
                        lease_id, provider_turn, tool_name, arguments_hash,
                        semantic_key, read_only, stage, source_revision, outcome
                    )
                    VALUES (
                        $1, $2, $3, $4::uuid, $5, $6, NULL,
                        $7::uuid, $8, $9, $10, $11, $12, $13, $14, $15
                    )
                    ON CONFLICT (
                        user_id, session_id, run_id, attempt_id, stage
                    ) DO NOTHING
                    """,
                    self._user_id,
                    self._session_id,
                    self._run_id,
                    str(attempt.attempt_id),
                    attempt.provider_call_id,
                    journal_call_id,
                    self._lease_id,
                    attempt.provider_turn,
                    attempt.tool_name,
                    attempt.arguments_hash,
                    attempt.semantic_key,
                    attempt.read_only,
                    stage,
                    result_source_revision,
                    outcome,
                )
            return result.endswith(" 1")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The overlay is observational.  Do not turn an audit outage into a
            # different old-arm replay/dispatch/tool outcome.
            logger.warning(
                "old_arm_tool_execution_audit_failed",
                extra={
                    "stage": stage,
                    "overlay_revision": OVERLAY_REVISION,
                    "error_type": exc.__class__.__name__,
                },
            )
            return False


__all__ = [
    "OVERLAY_REVISION",
    "OldArmToolExecutionAttempt",
    "OldArmToolExecutionAudit",
    "ToolExecutionAuditStage",
]
