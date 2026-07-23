"""Private, immutable proof snapshots for tool-backed attribution sources."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator

from vestry.attribution.contracts import AttributionModel, EvidenceItem
from vestry.attribution.tool_evidence import (
    canonical_tool_result_payload,
    tool_result_payload_hash,
)

TOOL_RESULT_CANONICALIZATION_VERSION = "tool-result-json-v1"
TOOL_EVIDENCE_EXTRACTOR_VERSION = "tool-evidence-v1"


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
    encoded = json.dumps(
        [run_id, call_id, tool_name, arguments_hash, payload_hash],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"trs_{hashlib.sha256(encoded).hexdigest()[:40]}"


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
            ledger_id=ledger_id,
            arguments_hash=arguments_hash,
            payload_hash=payload_hash,
            canonical_arguments=canonical_arguments,
            canonical_payload=canonical_payload,
            captured_at=datetime.now(timezone.utc),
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


__all__ = [
    "TOOL_EVIDENCE_EXTRACTOR_VERSION",
    "TOOL_RESULT_CANONICALIZATION_VERSION",
    "ToolResultProofRef",
    "ToolResultSnapshot",
]
