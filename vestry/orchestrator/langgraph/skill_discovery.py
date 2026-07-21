"""Layer 3 — concurrent fast-model skill discovery (Claude-Code-faithful).

Claude Code fires ``startSkillDiscoveryPrefetch`` (query.ts) concurrently with
the main turn: a cheap model semantically classifies the user's query against
the full skill catalog and surfaces the best matches. We mirror that here.

Flow:
- ``_bootstrap_node`` (graph.py) kicks off ``classify_skills`` as a fire-and-
  forget ``asyncio.create_task`` and stashes it in a run-keyed registry.
- ``SynthesisNodeService._build_system_prompt`` later calls
  ``collect_recommendations(run_id)`` which awaits the task with a short
  timeout and injects the result as a "Recommended for this turn" hint.

Everything degrades gracefully: a disabled flag, a missing task, a slow model,
invalid JSON, or any exception all collapse to ``[]`` so the turn proceeds on
Layers 1 + 2 (full catalog + general blocking mandate) alone.

The registry is a plain module-level dict keyed by ``run_id``. LangGraph runs
each request in a single process on one event loop, so no cross-process or
cross-loop coordination is required (this mirrors CC's module-level prefetch
state).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping
from typing import Any, Literal

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.logging import get_logger
from vestry.runtime.skills.constants import ALWAYS_LOADED_SKILL_IDS
from vestry.runtime.skills.models import SkillManifest, UserSkillPreferences
from vestry.runtime.skills.visibility import skill_is_visible, visible_skill_manifests

logger = get_logger(__name__)

# Keep the recommendation list short. A long list (10+) dilutes the activation
# signal until the model treats it as optional background noise — Claude Code's
# discovery attachment likewise surfaces only the top handful of matches.
_DEFAULT_MAX_RECOMMENDATIONS = 5
# Discovery launches at bootstrap and is collected at synthesis (after
# planning + retrieval, normally several seconds later), so a fast non-reasoning
# classifier is essentially always done. The window is a safety bound, not the
# expected wait. Shielded, so exceeding it never cancels the task.
_DEFAULT_COLLECT_TIMEOUT_SECONDS = 3.0
_CLASSIFIER_TEMPERATURE = 0.0
_CLASSIFIER_MAX_OUTPUT_TOKENS = 256
_CATALOG_WHEN_TO_USE_CHARS = 220

# Run-keyed task registry. Same process / same event loop per LangGraph run.
_TASKS: dict[str, asyncio.Task[list[str]]] = {}


# ----------------------------------------------------------------------
# Run-level task registry
# ----------------------------------------------------------------------


def register_task(run_id: str, task: asyncio.Task[list[str]]) -> None:
    """Stash a discovery task under ``run_id`` (no-op for empty ids)."""
    if not run_id:
        return
    _TASKS[run_id] = task


def pop_task(run_id: str) -> asyncio.Task[list[str]] | None:
    """Remove and return the discovery task for ``run_id`` (or ``None``)."""
    if not run_id:
        return None
    return _TASKS.pop(run_id, None)


def discard(run_id: str) -> None:
    """Drop any registered task for ``run_id`` without awaiting it."""
    if run_id:
        _TASKS.pop(run_id, None)


# ----------------------------------------------------------------------
# Classifier
# ----------------------------------------------------------------------

_SYSTEM_PROMPT = (
    "You are a fast skill router for a personal-finance AI. Given a user "
    "request and a catalog of specialized skills, return the skill ids whose "
    "purpose best matches the request. Only pick skills that are clearly "
    "relevant — return an empty list when nothing fits. Respond with ONLY a "
    'JSON array of skill id strings, e.g. ["inv-stock-eval"].'
)

_TURN_PREFETCH_SYSTEM_PROMPT = (
    "You are the turn prefetch classifier for a personal-finance AI. Return "
    'ONLY JSON: {"skills":["skill-id"],"opening_route":"agentic"}. '
    "Choose at most the requested number of clearly relevant skill ids. Use "
    '"direct" only for a greeting, thanks, acknowledgment, farewell, or casual '
    "small talk needing no user facts, ledger data, calculation, research, "
    'advice, or action. Use "agentic" for all finance/data/action requests and '
    "whenever intent is ambiguous."
)


def _build_user_prompt(
    query: str,
    manifests: list[SkillManifest],
    *,
    max_recommendations: int,
) -> str:
    lines: list[str] = []
    for m in manifests:
        wtu = (m.when_to_use or m.description or "").strip().replace("\n", " ")
        if len(wtu) > _CATALOG_WHEN_TO_USE_CHARS:
            wtu = wtu[: _CATALOG_WHEN_TO_USE_CHARS - 1] + "\u2026"
        lines.append(f"- {m.id}: {wtu}")
    catalog = "\n".join(lines)
    return (
        f"User request:\n{query.strip()}\n\n"
        f"Skill catalog:\n{catalog}\n\n"
        f"Return at most {max_recommendations} skill ids as a JSON array, "
        "ordered most relevant first. Use exactly the ids shown above."
    )


def _parse_ids(text: str, *, valid_ids: set[str], limit: int) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, dict):
        # Tolerate {"skills": [...]} / {"ids": [...]} / first list value.
        candidate = parsed.get("skills") or parsed.get("ids")
        if candidate is None:
            for value in parsed.values():
                if isinstance(value, list):
                    candidate = value
                    break
        parsed = candidate
    if not isinstance(parsed, list):
        return []
    out: list[str] = []
    for item in parsed:
        if not isinstance(item, str):
            continue
        sid = item.strip()
        if sid and sid in valid_ids and sid not in out:
            out.append(sid)
        if len(out) >= limit:
            break
    return out


def _extract_response_text(response: Any) -> str:
    from vestry.infrastructure.clients.xai_responses import extract_response_text

    text = extract_response_text(response)
    if text:
        return text
    if isinstance(response, dict):
        output_text = response.get("output_text")
        if isinstance(output_text, str):
            return output_text
    return ""


async def classify_skills(
    query: str,
    manifests: list[SkillManifest],
    *,
    client: Any,
    model: str,
    max_recommendations: int = _DEFAULT_MAX_RECOMMENDATIONS,
) -> list[str]:
    """Classify ``query`` against ``manifests`` using a cheap LLM.

    Returns an ordered list of recommended skill ids (subset of the manifest
    ids, deduped, capped at ``max_recommendations``). Any failure path —
    disabled/missing client, empty inputs, LLM error, or unparseable output —
    degrades to ``[]`` so the caller never has to handle exceptions.
    """
    manifests = [
        manifest
        for manifest in manifests
        if manifest.id not in ALWAYS_LOADED_SKILL_IDS
    ]
    if not query or not manifests:
        return []
    if not getattr(client, "enabled", False):
        return []

    valid_ids = {m.id for m in manifests}
    limit = max(1, int(max_recommendations))
    started = time.monotonic()
    try:
        user_prompt = _build_user_prompt(query, manifests, max_recommendations=limit)
        with ai_usage_scope(scenario="skill_discovery"):
            response = await client.create(
                model=model,
                input=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                stream=False,
                temperature=_CLASSIFIER_TEMPERATURE,
                max_output_tokens=_CLASSIFIER_MAX_OUTPUT_TOKENS,
            )
        text = _extract_response_text(response)
        ids = _parse_ids(text, valid_ids=valid_ids, limit=limit)
        logger.info(
            "skill_discovery_classified",
            model=model,
            recommended=ids,
            recommended_count=len(ids),
            candidate_count=len(manifests),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return ids
    except Exception as exc:
        # Discovery is best-effort: never surface a classifier failure.
        logger.warning(
            "skill_discovery_classify_failed",
            model=model,
            error=str(exc),
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        return []


async def _classify_turn_prefetch(
    query: str,
    manifests: list[SkillManifest],
    *,
    client: Any,
    model: str,
    max_recommendations: int = _DEFAULT_MAX_RECOMMENDATIONS,
) -> tuple[list[str], Literal["agentic", "direct"]]:
    """Classify skills and opening text routing in one provider request."""

    if not query or not manifests or not getattr(client, "enabled", False):
        return [], "agentic"
    valid_ids = {manifest.id for manifest in manifests}
    limit = max(1, int(max_recommendations))
    user_prompt = _build_user_prompt(
        query,
        manifests,
        max_recommendations=limit,
    )
    try:
        with ai_usage_scope(scenario="skill_discovery"):
            response = await client.create(
                model=model,
                input=[
                    {"role": "system", "content": _TURN_PREFETCH_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                stream=False,
                temperature=_CLASSIFIER_TEMPERATURE,
                max_output_tokens=_CLASSIFIER_MAX_OUTPUT_TOKENS,
            )
        text = _extract_response_text(response)
        ids = _parse_ids(text, valid_ids=valid_ids, limit=limit)
        opening_route: Literal["agentic", "direct"] = "agentic"
        try:
            payload = json.loads((text or "").strip())
        except json.JSONDecodeError:
            payload = None
        if (
            isinstance(payload, dict)
            and payload.get("opening_route") == "direct"
        ):
            opening_route = "direct"
        return ids, opening_route
    except Exception as exc:
        logger.warning(
            "turn_prefetch_classify_failed",
            model=model,
            error=str(exc),
        )
        return [], "agentic"


# ----------------------------------------------------------------------
# Collection (synthesis side)
# ----------------------------------------------------------------------


def start_skill_discovery(
    *,
    run_id: str,
    query: str,
    provider_registry: Any,
    settings: Any | None = None,
    activation_ctx: Mapping[str, Any] | None = None,
) -> asyncio.Task[list[str]] | None:
    """Fire-and-forget launcher used by the bootstrap node.

    Resolves the ``skill_discovery`` model slot (enable flag + provider/model),
    builds the visible manifest catalog, and schedules ``classify_skills``.
    Returns the task (or ``None`` when disabled / not launchable). Every
    failure path is swallowed so a broken discovery launch can never
    destabilize the run.
    """
    _ = settings  # legacy arg; enablement/model come from model_routing
    if not run_id or not query:
        return None

    try:
        from vestry.runtime.model_routing import (
            ModelSlot,
            resolve,
            resolve_provider_client,
        )
        from vestry.runtime.skills.registry import get_skill_registry

        binding = resolve(ModelSlot.SKILL_DISCOVERY)
        if not binding.enabled:
            return None

        manifests = [
            manifest
            for manifest in visible_skill_manifests(
                get_skill_registry(),
                UserSkillPreferences(),
                activation_ctx=activation_ctx,
            )
            if manifest.id not in ALWAYS_LOADED_SKILL_IDS
        ]
        if not manifests:
            return None
        client, binding = resolve_provider_client(
            ModelSlot.SKILL_DISCOVERY,
            provider_registry=provider_registry,
        )
        async def _classify_and_publish() -> list[str]:
            from .turn_opening import register_prefetched_opening_route

            ids, opening_route = await _classify_turn_prefetch(
                query,
                manifests,
                client=client,
                model=binding.model,
            )
            register_prefetched_opening_route(run_id, opening_route)
            return ids

        task = asyncio.create_task(_classify_and_publish())
        register_task(run_id, task)
        logger.info(
            "skill_discovery_launched",
            run_id=run_id,
            model=binding.model,
            provider=binding.provider,
            candidate_count=len(manifests),
        )
        return task
    except Exception as exc:
        # Launcher must never crash the run; degrade to no discovery.
        logger.warning("skill_discovery_launch_failed", run_id=run_id, error=str(exc))
        return None


async def collect_recommendations(
    run_id: str,
    *,
    timeout: float = _DEFAULT_COLLECT_TIMEOUT_SECONDS,
) -> list[str]:
    """Await + consume the discovery task for ``run_id``.

    Pops the task (cleanup), then awaits it under ``timeout``. Mirrors Claude
    Code's ``collectSkillDiscoveryPrefetch``: the classify task is launched at
    bootstrap and runs concurrently while planning/retrieval execute, so by the
    time synthesis collects it the (fast, non-reasoning) classifier is normally
    already done.

    The await is **shielded** so a timeout does NOT cancel the task — cancelling
    it (``CancelledError`` is ``BaseException``, uncatchable by classify's
    ``except Exception``) would silently drop the result *and* its log line.
    With shield, a slow task still completes and logs ``skill_discovery_*`` for
    observability; this turn just proceeds on Layers 1 + 2.
    """
    task = pop_task(run_id)
    if task is None:
        return []
    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except TimeoutError:
        logger.warning(
            "skill_discovery_collect_timeout",
            run_id=run_id,
            timeout_s=timeout,
        )
        return []
    except Exception as exc:
        # Best-effort — retreat to no recommendations.
        logger.debug("skill_discovery_collect_failed", run_id=run_id, error=str(exc))
        return []
    if isinstance(result, list):
        ids = [str(x) for x in result if isinstance(x, str)]
        if ids:
            logger.info(
                "skill_discovery_collected",
                run_id=run_id,
                recommended=ids,
                recommended_count=len(ids),
            )
        return ids
    return []


# ----------------------------------------------------------------------
# Per-turn activation reminder (Claude Code skill_discovery attachment)
# ----------------------------------------------------------------------

_REMINDER_DESC_CHARS = 200


def build_skill_discovery_reminder(
    skill_ids: list[str] | tuple[str, ...],
    *,
    registry: Any | None = None,
    prefs: UserSkillPreferences | None = None,
    activation_ctx: Mapping[str, Any] | None = None,
) -> str:
    """Render the matched skills as a ``<system-reminder>`` user message.

    Claude Code injects discovered skills as a system-reminder attachment
    adjacent to the user message (messages.ts ``skill_discovery`` case) — far
    more salient than a hint buried at the tail of a long system prompt. We
    mirror that shape and add the SkillTool prompt's BLOCKING REQUIREMENT
    sentence so a matched skill is loaded before any user-visible conclusion.

    Returns ``""`` when no listed id resolves to a known manifest, so callers
    can skip injection entirely.
    """
    if not skill_ids:
        return ""
    if registry is None:
        from vestry.runtime.skills.registry import get_skill_registry

        registry = get_skill_registry()

    lines: list[str] = []
    seen: set[str] = set()
    for raw_id in skill_ids:
        sid = str(raw_id).strip()
        if not sid or sid in ALWAYS_LOADED_SKILL_IDS or sid in seen:
            continue
        seen.add(sid)
        manifest = registry.get(sid)
        if manifest is None:
            continue
        if prefs is not None and not skill_is_visible(
            manifest,
            prefs,
            activation_ctx=activation_ctx,
        ):
            continue
        lines.append(
            f"- {manifest.id}: {manifest.listing_line(max_chars=_REMINDER_DESC_CHARS)}"
        )
    if not lines:
        return ""

    listing = "\n".join(lines)
    return (
        "<system-reminder>\n"
        "Skills relevant to this task:\n\n"
        f"{listing}\n\n"
        "These skills encode the required protocols for this kind of request. "
        "When one matches the user's request, invoking it is a BLOCKING "
        "REQUIREMENT: call the `Skill` tool with that id BEFORE producing any "
        "user-visible conclusions. Never claim a skill's method or framework "
        "without having called `Skill` for its id this turn.\n"
        "</system-reminder>"
    )


# ----------------------------------------------------------------------
# Visibility event
# ----------------------------------------------------------------------


def build_skill_retrieval_event(
    *,
    run_id: str,
    sequence: int,
    query: str,
    skill_ids: list[str],
    node: str | None = None,
) -> Any:
    """Build a ``RetrievalEvent`` advertising the loaded discovery skills.

    Reuses the retrieval envelope with ``source="skill"`` so the existing SSE
    plumbing carries it to the frontend, which renders ``Loaded N skills`` from
    the item count. ``query`` falls back to a placeholder when blank because
    ``RetrievalEvent.query`` requires a non-empty string.
    """
    from vestry.runtime import RetrievalEvent
    from vestry.runtime.contracts import ProvenanceRecord, RetrievalItem

    items = tuple(
        RetrievalItem(
            provenance=ProvenanceRecord(
                provenance_id=f"skill:{sid}",
                source_kind="system",
                title=sid,
            )
        )
        for sid in skill_ids
    )
    return RetrievalEvent(
        run_id=run_id,
        sequence=sequence,
        node=node,
        source="skill",
        query=query.strip() or "skill discovery",
        items=items,
    )


__all__ = [
    "build_skill_discovery_reminder",
    "build_skill_retrieval_event",
    "classify_skills",
    "collect_recommendations",
    "discard",
    "pop_task",
    "register_task",
    "start_skill_discovery",
]
