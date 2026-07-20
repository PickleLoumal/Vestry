"""Conservative opening-turn effort policy for tiered chat orchestration.

The policy changes only the reasoning effort of the first provider turn.  It
never changes retrieval, prompt context, tool visibility, permissions, or the
execution graph.  ``medium`` is the fail-closed default; ``high`` is reserved
for direct conversational replies so they do not require a second high closeout.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Literal

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.logging import get_logger

OpeningTurnEffort = Literal["medium", "high"]

logger = get_logger(__name__)

_COLLECT_TIMEOUT_SECONDS = 3.0
_TASKS: dict[str, asyncio.Task[OpeningTurnEffort]] = {}
_PREFETCHED: dict[str, OpeningTurnEffort] = {}

_SYSTEM_PROMPT = """You classify the opening turn of a personal-finance AI.
Return {"initial_turn_effort":"high"} only for a direct conversational reply:
a greeting, thanks, acknowledgment, farewell, or casual small talk that needs no
user facts, ledger data, calculation, research, advice, or action.

Return {"initial_turn_effort":"medium"} for every request to read, write,
record, change, calculate, compare, explain, plan, recommend, research, or use
personal/financial context. Also return medium whenever the intent is ambiguous.
Return JSON only."""


def _extract_response_text(response: Any) -> str:
    from vestry.infrastructure.clients.xai_responses import extract_response_text

    text = extract_response_text(response)
    if text:
        return text
    if isinstance(response, dict):
        raw = response.get("output_text")
        if isinstance(raw, str):
            return raw
    return ""


def _parse_effort(text: str) -> OpeningTurnEffort:
    try:
        payload = json.loads((text or "").strip())
    except (TypeError, json.JSONDecodeError):
        return "medium"
    if (
        isinstance(payload, dict)
        and payload.get("initial_turn_effort") == "high"
    ):
        return "high"
    return "medium"


def register_prefetched_effort(run_id: str, effort: OpeningTurnEffort) -> None:
    """Publish effort produced by the combined skill/opening prefetch."""

    if run_id:
        _PREFETCHED[run_id] = effort


async def classify_opening_effort(
    query: str,
    *,
    client: Any,
    model: str,
) -> OpeningTurnEffort:
    """Classify the first turn, failing closed to the full agentic policy."""

    if not query.strip() or not getattr(client, "enabled", False):
        return "medium"
    started = time.monotonic()
    try:
        with ai_usage_scope(scenario="turn_opening_policy"):
            response = await client.create(
                model=model,
                input=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": query.strip()},
                ],
                stream=False,
                temperature=0.0,
                max_output_tokens=48,
            )
        effort = _parse_effort(_extract_response_text(response))
        logger.info(
            "turn_opening_policy_classified",
            model=model,
            initial_turn_effort=effort,
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return effort
    except Exception as exc:
        logger.warning(
            "turn_opening_policy_failed",
            model=model,
            error=str(exc),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return "medium"


def start_turn_opening_policy(
    *,
    run_id: str,
    query: str,
    provider_registry: Any,
) -> asyncio.Task[OpeningTurnEffort] | None:
    """Launch policy classification concurrently with planning and retrieval."""

    if not run_id or not query.strip():
        return None
    try:
        from vestry.runtime.model_routing import (
            ModelSlot,
            resolve_provider_client,
        )

        client, binding = resolve_provider_client(
            ModelSlot.TURN_OPENING,
            provider_registry=provider_registry,
        )
        task = asyncio.create_task(
            classify_opening_effort(query, client=client, model=binding.model)
        )
        _TASKS[run_id] = task
        return task
    except Exception as exc:
        logger.warning(
            "turn_opening_policy_launch_failed",
            run_id=run_id,
            error=str(exc),
        )
        return None


async def collect_turn_opening_effort(
    run_id: str,
    *,
    timeout: float = _COLLECT_TIMEOUT_SECONDS,
) -> OpeningTurnEffort:
    """Consume the prefetched directive; timeout and failures stay agentic."""

    task = _TASKS.pop(run_id, None)
    prefetched = _PREFETCHED.pop(run_id, None)
    if prefetched is not None:
        return prefetched
    if task is None:
        return "medium"
    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except Exception as exc:
        logger.warning(
            "turn_opening_policy_collect_failed",
            run_id=run_id,
            error=str(exc),
        )
        return "medium"
    return result if result in {"medium", "high"} else "medium"


__all__ = [
    "OpeningTurnEffort",
    "classify_opening_effort",
    "collect_turn_opening_effort",
    "register_prefetched_effort",
    "start_turn_opening_policy",
]
