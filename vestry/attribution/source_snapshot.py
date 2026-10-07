"""Private, immutable proof snapshots for tool-backed attribution sources."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator

from vestry.attribution.contracts import AttributionModel, EvidenceItem
from vestry.attribution.tool_evidence import (
    canonical_tool_result_payload,
    tool_result_payload_hash,
)
from vestry.canonical_json import canonical_json_hash
from vestry.logging import get_logger

TOOL_RESULT_CANONICALIZATION_VERSION = "tool-result-json-v1"
TOOL_EVIDENCE_EXTRACTOR_VERSION = "tool-evidence-v1"
TOOL_RESULT_PROOF_RETRY_DELAYS = (0.05, 0.2)
# This bounds a complete durable write, including shared-pool admission,
# transaction commit and connection reset. A 500ms envelope cancelled valid
# proofs during ordinary transcript/background contention before SQL began.
TOOL_RESULT_PROOF_ATTEMPT_TIMEOUT_SECONDS = 5.0

logger = get_logger(__name__)


def _canonical_arguments(arguments: Mapping[str, Any]) -> dict[str, Any]:
    canonical = _canonical_argument_value(arguments)
    if not isinstance(canonical, dict):
        raise TypeError("canonical tool arguments must be an object")
    return canonical


def _canonical_argument_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_argument_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonical_argument_value(item) for item in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("tool arguments cannot contain non-finite numbers")
        return format(Decimal(str(value)), "f")
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _arguments_hash(arguments: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _canonical_arguments(arguments),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _snapshot_id(
    *,
    run_id: str,
    call_id: str,
    tool_name: str,
    arguments_hash: str,
    payload_hash: str,
) -> str:
    identity = [run_id, call_id, tool_name, arguments_hash, payload_hash]
    return f"trs_{canonical_json_hash(identity)[:40]}"


class ToolResultSnapshot(AttributionModel):
    """Backend-only generation-time payload bound to a provider tool call."""

    schema_version: Literal[1] = 1
    snapshot_id: str = Field(pattern=r"^trs_[a-f0-9]{40}$")
    interaction_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    ledger_id: str | None = Field(default=None, min_length=1)
    arguments_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    payload_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    canonical_arguments: dict[str, Any]
    canonical_payload: dict[str, Any]
    canonicalization_version: Literal["tool-result-json-v1"] = (
        TOOL_RESULT_CANONICALIZATION_VERSION
    )
    extractor_version: Literal["tool-evidence-v1"] = TOOL_EVIDENCE_EXTRACTOR_VERSION
    captured_at: datetime

    @classmethod
    def capture(
        cls,
        *,
        interaction_id: str,
        user_id: str,
        session_id: str,
        run_id: str,
        call_id: str,
        tool_name: str,
        arguments: Mapping[str, Any],
        payload: Mapping[str, Any],
        ledger_id: str | None = None,
    ) -> ToolResultSnapshot:
        canonical_arguments = _canonical_arguments(arguments)
        canonical_payload = canonical_tool_result_payload(payload)
        query_scope = canonical_payload.get("query_scope")
        payload_ledger_id = (
            query_scope.get("ledger_id") if isinstance(query_scope, Mapping) else None
        )
        argument_ledger_id = canonical_arguments.get("ledger_id")
        resolved_ledger_id = next(
            (
                str(candidate).strip()
                for candidate in (ledger_id, argument_ledger_id, payload_ledger_id)
                if candidate not in (None, "") and str(candidate).strip()
            ),
            None,
        )
        arguments_hash = _arguments_hash(arguments)
        payload_hash = tool_result_payload_hash(tool_name=tool_name, payload=payload)
        return cls(
            snapshot_id=_snapshot_id(
                run_id=run_id,
                call_id=call_id,
                tool_name=tool_name,
                arguments_hash=arguments_hash,
                payload_hash=payload_hash,
            ),
            interaction_id=interaction_id,
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            call_id=call_id,
            tool_name=tool_name,
            ledger_id=resolved_ledger_id,
            arguments_hash=arguments_hash,
            payload_hash=payload_hash,
            canonical_arguments=canonical_arguments,
            canonical_payload=canonical_payload,
            captured_at=datetime.now(UTC),
        )

    @model_validator(mode="after")
    def validate_proof_hashes(self) -> ToolResultSnapshot:
        if self.interaction_id != self.run_id:
            raise ValueError("tool result snapshot must bind interaction_id to run_id")
        if self.arguments_hash != _arguments_hash(self.canonical_arguments):
            raise ValueError("tool result snapshot arguments_hash mismatch")
        expected_payload_hash = tool_result_payload_hash(
            tool_name=self.tool_name,
            payload=self.canonical_payload,
        )
        if self.payload_hash != expected_payload_hash:
            raise ValueError("tool result snapshot payload_hash mismatch")
        expected_snapshot_id = _snapshot_id(
            run_id=self.run_id,
            call_id=self.call_id,
            tool_name=self.tool_name,
            arguments_hash=self.arguments_hash,
            payload_hash=self.payload_hash,
        )
        if self.snapshot_id != expected_snapshot_id:
            raise ValueError("tool result snapshot identity mismatch")
        argument_ledger_id = self.canonical_arguments.get("ledger_id")
        if (
            self.ledger_id is not None
            and argument_ledger_id not in (None, "")
            and str(argument_ledger_id) != self.ledger_id
        ):
            raise ValueError("tool result snapshot ledger_id mismatch")
        query_scope = self.canonical_payload.get("query_scope")
        payload_ledger_id = (
            query_scope.get("ledger_id") if isinstance(query_scope, Mapping) else None
        )
        if (
            self.ledger_id is not None
            and payload_ledger_id not in (None, "")
            and str(payload_ledger_id) != self.ledger_id
        ):
            raise ValueError("tool result snapshot query_scope ledger_id mismatch")
        return self


class ToolResultProofRef(AttributionModel):
    """Stable origin identity for one generation-time tool result proof."""

    run_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)

    @classmethod
    def from_evidence(cls, item: EvidenceItem) -> ToolResultProofRef:
        return cls(run_id=item.origin_run_id, call_id=item.origin_call_id)

    @classmethod
    def from_snapshot(cls, snapshot: ToolResultSnapshot) -> ToolResultProofRef:
        return cls(run_id=snapshot.run_id, call_id=snapshot.call_id)


class ToolResultProofPersistenceResult(AttributionModel):
    """Final durability state after bounded, idempotent snapshot writes."""

    status: Literal["available", "missing"]
    attempts: int = Field(ge=1)
    last_error_type: str | None = None


async def persist_tool_result_snapshot_with_retry(
    snapshot: ToolResultSnapshot,
    *,
    save_snapshot: Callable[
        [ToolResultSnapshot],
        Awaitable[ToolResultSnapshot],
    ],
    retry_delays: tuple[float, ...] = TOOL_RESULT_PROOF_RETRY_DELAYS,
    attempt_timeout_seconds: float = TOOL_RESULT_PROOF_ATTEMPT_TIMEOUT_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> ToolResultProofPersistenceResult:
    """Persist a proof with bounded retries and a strict per-attempt timeout.

    Persistence is idempotent by snapshot identity. Transient storage failures
    move through ``pending`` and retry after two short delays. Contract or
    identity failures are deterministic and become ``missing`` immediately.
    """

    if attempt_timeout_seconds <= 0:
        raise ValueError("proof persistence attempt timeout must be positive")
    max_attempts = len(retry_delays) + 1
    for attempt in range(1, max_attempts + 1):
        try:
            async with asyncio.timeout(attempt_timeout_seconds):
                await save_snapshot(snapshot)
        except Exception as exc:
            retryable = not isinstance(exc, (TypeError, ValueError))
            if not retryable or attempt == max_attempts:
                logger.warning(
                    "tool_result_snapshot_persistence_state",
                    proof_status="missing",
                    run_id=snapshot.run_id,
                    call_id=snapshot.call_id,
                    tool_name=snapshot.tool_name,
                    stage="snapshot_persistence",
                    attempt_timeout_seconds=attempt_timeout_seconds,
                    snapshot=snapshot.model_dump(mode="json"),
                    attempt=attempt,
                    max_attempts=max_attempts,
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
                return ToolResultProofPersistenceResult(
                    status="missing",
                    attempts=attempt,
                    last_error_type=type(exc).__name__,
                )
            delay = retry_delays[attempt - 1]
            logger.warning(
                "tool_result_snapshot_persistence_state",
                proof_status="pending",
                run_id=snapshot.run_id,
                call_id=snapshot.call_id,
                tool_name=snapshot.tool_name,
                stage="snapshot_persistence",
                attempt_timeout_seconds=attempt_timeout_seconds,
                snapshot=snapshot.model_dump(mode="json"),
                attempt=attempt,
                max_attempts=max_attempts,
                retry_in_seconds=delay,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            await sleep(delay)
        else:
            if attempt > 1:
                logger.info(
                    "tool_result_snapshot_persistence_state",
                    proof_status="available",
                    run_id=snapshot.run_id,
                    call_id=snapshot.call_id,
                    tool_name=snapshot.tool_name,
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
            return ToolResultProofPersistenceResult(
                status="available",
                attempts=attempt,
            )
    raise AssertionError("bounded proof persistence loop did not terminate")


__all__ = [
    "TOOL_EVIDENCE_EXTRACTOR_VERSION",
    "TOOL_RESULT_CANONICALIZATION_VERSION",
    "TOOL_RESULT_PROOF_ATTEMPT_TIMEOUT_SECONDS",
    "TOOL_RESULT_PROOF_RETRY_DELAYS",
    "ToolResultProofPersistenceResult",
    "ToolResultProofRef",
    "ToolResultSnapshot",
    "persist_tool_result_snapshot_with_retry",
]
