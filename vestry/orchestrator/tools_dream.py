"""Unified Chat tool for Dream profile consolidation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Protocol
from uuid import uuid4

from vestry.orchestrator.runtime_context import (
    get_runtime_provider,
    get_runtime_provider_model,
    get_runtime_user_id,
)

DREAM_CONSOLIDATE_TOOL_NAME = "memory_dream_consolidate"

DREAM_CONSOLIDATE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "force": {
            "type": "boolean",
            "default": False,
            "description": (
                "Bypass Dream's timing and evidence-count thresholds while still "
                "requiring evidence and respecting concurrency locks."
            ),
        }
    },
    "additionalProperties": False,
}


class DreamRunnerLike(Protocol):
    async def run(
        self,
        *,
        user_id: str,
        force: bool = False,
        progress: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> Any: ...


DreamRunnerFactory = Callable[..., DreamRunnerLike]

_GATE_AUDIT_KEYS = (
    "status",
    "last_consolidated_at",
    "sessions_since_last",
    "inventory_size",
    "profile_candidate_count",
    "detail",
)
_EVIDENCE_AUDIT_KEYS = (
    "transaction_count",
    "transaction_total",
    "session_count",
)


def normalize_dream_consolidate_arguments(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Materialize the schema default before Automation grant matching."""

    normalized = dict(arguments)
    force = normalized.get("force", False)
    if not isinstance(force, bool):
        raise ValueError("force must be a boolean")
    normalized["force"] = force
    return normalized


def _selected_payload_fields(
    payload: object,
    *,
    keys: tuple[str, ...],
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    return {key: payload[key] for key in keys if key in payload}


def _result_summary(status: str, reason: str | None) -> str:
    if status == "applied":
        return "Dream updated the financial profile from the latest evidence."
    if status == "no_op":
        return "Dream reviewed the latest evidence and found no profile changes."
    if status == "skipped":
        suffix = f" ({reason})" if reason else ""
        return f"Dream skipped this consolidation pass{suffix}."
    return "Dream consolidation failed without changing the profile."


def make_dream_consolidate_handler(
    runner_factory: DreamRunnerFactory,
    *,
    user_id_resolver: Callable[[], str | None] = get_runtime_user_id,
    provider_resolver: Callable[[], str | None] = get_runtime_provider,
    provider_model_resolver: Callable[[], str | None] = get_runtime_provider_model,
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """Bind Dream to the current Chat runtime identity and model selection."""

    async def _handler(arguments: dict[str, Any]) -> dict[str, Any]:
        user_id = user_id_resolver()
        if not user_id:
            return {
                "ok": False,
                "status": "error",
                "error": "no_runtime_identity",
                "summary": (
                    "Dream consolidation was not started because the current Chat "
                    "user could not be resolved."
                ),
            }

        # The factory resolves the concrete provider client and model. Identity is
        # deliberately absent from model-controlled arguments.
        provider = provider_resolver()
        provider_model = provider_model_resolver()
        runner = runner_factory(
            provider=provider,
            provider_model=provider_model,
        )
        audit: dict[str, Any] = {
            "gate": {},
            "evidence": {},
            "usage": {},
            "latency_ms": None,
        }

        async def collect_progress(event: dict[str, Any]) -> None:
            event_name = event.get("event")
            payload = event.get("payload")
            if event_name == "gate_checked":
                audit["gate"] = _selected_payload_fields(
                    payload,
                    keys=_GATE_AUDIT_KEYS,
                )
            elif event_name == "input_evidence_loaded":
                audit["evidence"] = _selected_payload_fields(
                    payload,
                    keys=_EVIDENCE_AUDIT_KEYS,
                )
            elif event_name == "profile_llm_completed" and isinstance(payload, dict):
                usage = payload.get("usage")
                audit["usage"] = dict(usage) if isinstance(usage, dict) else {}
                latency_ms = payload.get("latency_ms")
                audit["latency_ms"] = (
                    latency_ms if isinstance(latency_ms, (int, float)) else None
                )

        normalized_arguments = normalize_dream_consolidate_arguments(arguments)
        force = normalized_arguments["force"]
        try:
            result = await runner.run(
                user_id=user_id,
                force=force,
                progress=collect_progress,
            )
        except Exception:
            # ToolScheduler persists handler exception text in the standard
            # ToolResult summary. Collapse every Dream implementation/provider
            # failure to a fixed message so credentials, DSNs, prompts, and
            # provider payloads cannot enter Chat history.
            raise RuntimeError("Dream consolidation failed.") from None
        status = str(getattr(result, "status", "error") or "error")
        reason_value = getattr(result, "reason", None)
        reason = str(reason_value) if reason_value else None
        if status == "error":
            # Runtime tool boundaries convert handler exceptions into a
            # ToolResultEvent(status="error"). Do not return an ordinary result
            # that a Chat or unattended Automation could mistake for success.
            raise RuntimeError("Dream consolidation failed.")
        ops_proposed = int(getattr(result, "ops_proposed", 0) or 0)
        ops_applied = int(getattr(result, "ops_applied", 0) or 0)
        deleted_ids = [str(item) for item in getattr(result, "deleted_ids", ())]
        superseded_ids = [
            str(item) for item in getattr(result, "superseded_ids", ())
        ]
        rewritten_ids = [
            str(item) for item in getattr(result, "rewritten_ids", ())
        ]
        audit.update(
            {
                "status": status,
                "reason": reason,
                "provider": provider,
                "provider_model": provider_model,
                "operations": {
                    "proposed": ops_proposed,
                    "applied": ops_applied,
                    "deleted_ids": deleted_ids,
                    "superseded_ids": superseded_ids,
                    "rewritten_ids": rewritten_ids,
                },
                # Dream currently owns profile revisions only; rewritten ids are
                # therefore the revision ids created by this consolidation pass.
                "profile_revision_ids": rewritten_ids,
            }
        )
        artifact = {
            "artifact_id": f"dream_audit_{uuid4().hex}",
            "kind": "json",
            "title": "Dream consolidation audit",
            "mime_type": "application/vnd.vestry.dream-audit+json",
            "data": audit,
            "provenance_ids": [],
            "metadata": {
                "inline": True,
                "artifact_kind": "dream_audit",
            },
        }
        output: dict[str, Any] = {
            "ok": True,
            "status": status,
            "reason": reason,
            "summary": _result_summary(status, reason),
            "ops_proposed": ops_proposed,
            "ops_applied": ops_applied,
            "profile_revision_ids": rewritten_ids,
            "provider": provider,
            "provider_model": provider_model,
            "artifact": artifact,
            "_artifacts": [artifact],
        }
        return output

    return _handler


__all__ = [
    "DREAM_CONSOLIDATE_TOOL_NAME",
    "DREAM_CONSOLIDATE_TOOL_SCHEMA",
    "DreamRunnerFactory",
    "make_dream_consolidate_handler",
    "normalize_dream_consolidate_arguments",
]
