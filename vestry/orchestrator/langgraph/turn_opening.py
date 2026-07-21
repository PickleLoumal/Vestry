"""Classify whether opening text can be routed as a direct reply.

The route affects only how unlabeled provider text is projected while tools are
available. It never changes the user-selected model, thinking mode, or effort.
``agentic`` is the fail-closed default.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Literal

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.logging import get_logger

OpeningTurnRoute = Literal["agentic", "direct"]

logger = get_logger(__name__)

_COLLECT_TIMEOUT_SECONDS = 3.0
_TASKS: dict[str, asyncio.Task[OpeningTurnRoute]] = {}
_PREFETCHED: dict[str, OpeningTurnRoute] = {}

_SYSTEM_PROMPT = """You classify the opening turn of a personal-finance AI.
Return {"opening_route":"direct"} only for a direct conversational reply:
a greeting, thanks, acknowledgment, farewell, or casual small talk that needs no
user facts, ledger data, calculation, research, advice, or action.

Return {"opening_route":"agentic"} for every request to read, write,
record, change, calculate, compare, explain, plan, recommend, research, or use
personal/financial context. Also return agentic whenever the intent is ambiguous.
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


def _parse_route(text: str) -> OpeningTurnRoute:
    try:
        payload = json.loads((text or "").strip())
    except (TypeError, json.JSONDecodeError):
        return "agentic"
    if (
        isinstance(payload, dict)
        and payload.get("opening_route") == "direct"
    ):
        return "direct"
    return "agentic"


def register_prefetched_opening_route(
    run_id: str,
    route: OpeningTurnRoute,
) -> None:
    """Publish the route produced by the combined skill/opening prefetch."""

    if run_id:
        _PREFETCHED[run_id] = route


async def classify_opening_route(
    query: str,
    *,
    client: Any,
    model: str,
) -> OpeningTurnRoute:
    """Classify the first turn, failing closed to the full agentic policy."""

    if not query.strip() or not getattr(client, "enabled", False):
        return "agentic"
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
        route = _parse_route(_extract_response_text(response))
        logger.info(
            "turn_opening_policy_classified",
            model=model,
            opening_route=route,
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return route
    except Exception as exc:
        logger.warning(
            "turn_opening_policy_failed",
            model=model,
            error=str(exc),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return "agentic"


def start_turn_opening_policy(
    *,
    run_id: str,
    query: str,
    provider_registry: Any,
) -> asyncio.Task[OpeningTurnRoute] | None:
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
            classify_opening_route(query, client=client, model=binding.model)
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


async def collect_turn_opening_route(
    run_id: str,
    *,
    timeout: float = _COLLECT_TIMEOUT_SECONDS,
) -> OpeningTurnRoute:
    """Consume the prefetched directive; timeout and failures stay agentic."""

    task = _TASKS.pop(run_id, None)
    prefetched = _PREFETCHED.pop(run_id, None)
    if prefetched is not None:
        return prefetched
    if task is None:
        return "agentic"
    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except Exception as exc:
        logger.warning(
            "turn_opening_policy_collect_failed",
            run_id=run_id,
            error=str(exc),
        )
        return "agentic"
    return result if result in {"agentic", "direct"} else "agentic"


__all__ = [
    "OpeningTurnRoute",
    "classify_opening_route",
    "collect_turn_opening_route",
    "register_prefetched_opening_route",
    "start_turn_opening_policy",
]
