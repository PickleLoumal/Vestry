"""Bounded, read-only tool loop for difficult CSV review resolutions."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

CSV_RESOLUTION_AGENT_PROMPT_VERSION = "csv-resolution-agent-2026-08-04-v1"
MAX_CSV_RESOLUTION_AGENT_TURNS = 3
MAX_CSV_RESOLUTION_AGENT_TOOLS_PER_ROW = 4


class CsvResolutionAgentLLM(Protocol):
    async def complete(self, payload: dict[str, Any]) -> Mapping[str, Any]: ...


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CsvResolutionAgentDecision(_StrictModel):
    row: str
    transaction_type: Literal["expense", "income", "transfer"] | None = None
    category: str | None = None
    destination_account: str | None = None
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]


class CsvResolutionAgentToolCall(_StrictModel):
    call_id: Annotated[str, Field(min_length=1, max_length=64)]
    tool: Literal[
        "read_mapped_evidence",
        "list_category_candidates",
        "list_account_candidates",
        "inspect_transfer_group",
        "validate_proposal",
    ]
    row: str
    query: Annotated[str | None, Field(max_length=120)] = None
    transaction_type: Literal["expense", "income", "transfer"] | None = None
    category: str | None = None
    destination_account: str | None = None


class CsvResolutionAgentResponse(_StrictModel):
    tool_calls: tuple[CsvResolutionAgentToolCall, ...] = ()
    decisions: tuple[CsvResolutionAgentDecision, ...] = ()

    @model_validator(mode="after")
    def _valid_turn(self) -> CsvResolutionAgentResponse:
        if self.tool_calls and self.decisions:
            raise ValueError("A resolution-agent turn cannot mix tools and decisions")
        call_ids = [call.call_id for call in self.tool_calls]
        if len(call_ids) != len(set(call_ids)):
            raise ValueError("Resolution-agent tool call ids must be unique")
        aliases = [decision.row for decision in self.decisions]
        if len(aliases) != len(set(aliases)):
            raise ValueError("Resolution-agent decisions must have unique row aliases")
        return self


def csv_resolution_agent_response_schema() -> dict[str, Any]:
    return CsvResolutionAgentResponse.model_json_schema()


@dataclass(frozen=True, slots=True)
class CsvResolutionAgentResult:
    decisions: Mapping[str, CsvResolutionAgentDecision]
    trajectory: tuple[dict[str, Any], ...]
    needs_user_reasons: Mapping[str, str]


ProposalValidator = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


class CsvResolutionCoordinator:
    """Resolve only first-pass failures through a small typed tool surface."""

    def __init__(
        self,
        *,
        llm: CsvResolutionAgentLLM,
        row_requests: Mapping[str, Mapping[str, Any]],
        categories: Sequence[Sequence[str]],
        accounts: Sequence[Sequence[str]],
        transfer_groups: Mapping[str, Sequence[Mapping[str, Any]]],
        validate_proposal: ProposalValidator,
        min_confidence: float,
        max_turns: int = MAX_CSV_RESOLUTION_AGENT_TURNS,
    ) -> None:
        self._llm = llm
        self._rows = {alias: dict(request) for alias, request in row_requests.items()}
        self._categories = tuple(
            tuple(str(value) for value in item) for item in categories
        )
        self._accounts = tuple(tuple(str(value) for value in item) for item in accounts)
        self._transfer_groups = {
            alias: tuple(dict(value) for value in values)
            for alias, values in transfer_groups.items()
        }
        self._validate_proposal = validate_proposal
        self._min_confidence = min_confidence
        self._max_turns = max(1, min(max_turns, MAX_CSV_RESOLUTION_AGENT_TURNS))

    async def resolve(
        self,
        *,
        aliases: Sequence[str],
        initial_reasons: Mapping[str, str],
    ) -> CsvResolutionAgentResult:
        pending = {alias for alias in aliases if alias in self._rows}
        decisions: dict[str, CsvResolutionAgentDecision] = {}
        reasons = {
            alias: str(initial_reasons.get(alias) or "first_pass_validation_failed")
            for alias in pending
        }
        trajectory: list[dict[str, Any]] = [
            {
                "kind": "escalation",
                "row": alias,
                "reason": reasons[alias],
                "prompt_version": CSV_RESOLUTION_AGENT_PROMPT_VERSION,
            }
            for alias in sorted(pending)
        ]
        observations: list[dict[str, Any]] = []
        observed_aliases: set[str] = set()
        tool_counts: dict[str, int] = dict.fromkeys(pending, 0)
        signatures: set[str] = set()

        for turn in range(1, self._max_turns + 1):
            if not pending:
                break
            payload = {
                "mode": "csv_resolution_agent",
                "prompt_version": CSV_RESOLUTION_AGENT_PROMPT_VERSION,
                "turn": turn,
                "max_turns": self._max_turns,
                "rows": [
                    {
                        "r": alias,
                        "review": self._rows[alias].get("review", []),
                        "resolve": self._rows[alias].get("resolve", {}),
                        "prior_failure": reasons[alias],
                    }
                    for alias in sorted(pending)
                ],
                "available_tools": [
                    "read_mapped_evidence",
                    "list_category_candidates",
                    "list_account_candidates",
                    "inspect_transfer_group",
                    "validate_proposal",
                ],
                "observations": [dict(value) for value in observations],
            }
            try:
                response = CsvResolutionAgentResponse.model_validate(
                    await self._llm.complete(payload)
                )
            except (ConnectionError, TimeoutError, RuntimeError, ValueError) as exc:
                message = str(exc).strip() or type(exc).__name__
                trajectory.append(
                    {
                        "kind": "model_error",
                        "turn": turn,
                        "reason": message[:500],
                    }
                )
                for alias in pending:
                    reasons[alias] = "resolution_agent_model_error"
                continue

            if response.tool_calls:
                for call in response.tool_calls:
                    event = self._execute_tool_call(
                        call,
                        pending=pending,
                        tool_counts=tool_counts,
                        signatures=signatures,
                    )
                    event["turn"] = turn
                    trajectory.append(event)
                    observations.append(
                        {
                            "call_id": call.call_id,
                            "row": call.row,
                            "tool": call.tool,
                            "result": event["result"],
                        }
                    )
                    if event["result"].get("ok") is True:
                        observed_aliases.add(call.row)
                    elif call.row in pending:
                        reasons[call.row] = str(
                            event["result"].get("error")
                            or "resolution_agent_tool_failed"
                        )
                continue

            if response.decisions:
                for decision in response.decisions:
                    alias = decision.row
                    if alias not in pending:
                        trajectory.append(
                            {
                                "kind": "decision_rejected",
                                "turn": turn,
                                "row": alias,
                                "reason": "row_alias_outside_pending_set",
                            }
                        )
                        continue
                    if alias not in observed_aliases:
                        reasons[alias] = "tool_observation_required"
                        trajectory.append(
                            {
                                "kind": "decision_rejected",
                                "turn": turn,
                                "row": alias,
                                "reason": reasons[alias],
                            }
                        )
                        observations.append(
                            {
                                "row": alias,
                                "tool": "proposal_validator",
                                "result": {"ok": False, "errors": [reasons[alias]]},
                            }
                        )
                        continue
                    if decision.confidence < self._min_confidence:
                        reasons[alias] = "agent_confidence_below_threshold"
                        trajectory.append(
                            {
                                "kind": "decision_rejected",
                                "turn": turn,
                                "row": alias,
                                "reason": reasons[alias],
                                "confidence": decision.confidence,
                            }
                        )
                        observations.append(
                            {
                                "row": alias,
                                "tool": "proposal_validator",
                                "result": {"ok": False, "errors": [reasons[alias]]},
                            }
                        )
                        continue
                    validation = dict(
                        self._validate_proposal(alias, decision.model_dump())
                    )
                    valid = validation.get("valid") is True
                    trajectory.append(
                        {
                            "kind": "decision_validation",
                            "turn": turn,
                            "row": alias,
                            "valid": valid,
                            "errors": list(validation.get("errors") or []),
                            "confidence": decision.confidence,
                        }
                    )
                    if not valid:
                        errors = [
                            str(value) for value in validation.get("errors") or []
                        ]
                        reasons[alias] = (
                            errors[0] if errors else "proposal_validation_failed"
                        )
                        observations.append(
                            {
                                "row": alias,
                                "tool": "proposal_validator",
                                "result": {"ok": False, "errors": errors},
                            }
                        )
                        continue
                    decisions[alias] = decision
                    pending.remove(alias)
                continue

            trajectory.append(
                {
                    "kind": "empty_turn",
                    "turn": turn,
                    "rows": sorted(pending),
                }
            )
            for alias in pending:
                reasons[alias] = "resolution_agent_returned_no_action"

        for alias in sorted(pending):
            trajectory.append(
                {
                    "kind": "needs_user",
                    "row": alias,
                    "reason": reasons[alias],
                    "turns_used": self._max_turns,
                }
            )
        return CsvResolutionAgentResult(
            decisions=decisions,
            trajectory=tuple(trajectory),
            needs_user_reasons={alias: reasons[alias] for alias in sorted(pending)},
        )

    def _execute_tool_call(
        self,
        call: CsvResolutionAgentToolCall,
        *,
        pending: set[str],
        tool_counts: dict[str, int],
        signatures: set[str],
    ) -> dict[str, Any]:
        arguments = call.model_dump(exclude={"call_id", "tool"}, exclude_none=True)
        signature = hashlib.sha256(
            json.dumps(
                {"tool": call.tool, "arguments": arguments},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        result: dict[str, Any]
        if call.row not in pending:
            result = {"ok": False, "error": "row_alias_outside_pending_set"}
        elif signature in signatures:
            result = {"ok": False, "error": "duplicate_tool_call"}
        elif tool_counts[call.row] >= MAX_CSV_RESOLUTION_AGENT_TOOLS_PER_ROW:
            result = {"ok": False, "error": "row_tool_budget_exhausted"}
        else:
            signatures.add(signature)
            tool_counts[call.row] += 1
            try:
                result = self._tool_result(call)
            except (KeyError, TypeError, ValueError) as exc:
                result = {
                    "ok": False,
                    "error": str(exc).strip() or type(exc).__name__,
                }
        return {
            "kind": "tool_observation",
            "call_id": call.call_id,
            "row": call.row,
            "tool": call.tool,
            "arguments": arguments,
            "result": result,
        }

    def _tool_result(self, call: CsvResolutionAgentToolCall) -> dict[str, Any]:
        row = self._rows[call.row]
        if call.tool == "read_mapped_evidence":
            return {
                "ok": True,
                "evidence": {
                    key: row.get(key)
                    for key in (
                        "text",
                        "amount",
                        "currency",
                        "account",
                        "current_type",
                        "current_category",
                        "mapped_evidence",
                        "category_hints",
                        "review",
                    )
                },
            }
        if call.tool == "list_category_candidates":
            query = (call.query or "").strip().casefold()
            candidates = [
                list(candidate)
                for candidate in self._categories
                if (
                    call.transaction_type is None
                    or candidate[2] == call.transaction_type
                )
                and (not query or query in candidate[1].casefold())
            ][:8]
            return {"ok": True, "candidates": candidates}
        if call.tool == "list_account_candidates":
            query = (call.query or "").strip().casefold()
            source_name = str(row.get("account") or "").strip().casefold()
            candidates = [
                list(candidate)
                for candidate in self._accounts
                if candidate[1].strip().casefold() != source_name
                and (not query or query in candidate[1].casefold())
            ][:8]
            return {"ok": True, "candidates": candidates}
        if call.tool == "inspect_transfer_group":
            return {
                "ok": True,
                "members": [
                    dict(value) for value in self._transfer_groups.get(call.row, ())
                ],
            }
        if call.tool == "validate_proposal":
            validation = dict(
                self._validate_proposal(
                    call.row,
                    {
                        "row": call.row,
                        "transaction_type": call.transaction_type,
                        "category": call.category,
                        "destination_account": call.destination_account,
                        "confidence": 1.0,
                    },
                )
            )
            return {"ok": True, **validation}
        raise ValueError("unsupported_resolution_agent_tool")


__all__ = [
    "CSV_RESOLUTION_AGENT_PROMPT_VERSION",
    "CsvResolutionAgentDecision",
    "CsvResolutionAgentResult",
    "CsvResolutionCoordinator",
    "csv_resolution_agent_response_schema",
]
