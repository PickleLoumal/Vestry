from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from vestry.config import get_settings
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.response_turn_adapter import extract_response_text
from vestry.logging import get_logger
from vestry.runtime.loop.models import TurnExecutionKind, TurnRequest, TurnRoute
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.visibility import visible_skill_manifests

logger = get_logger(__name__)

_MAX_SKILLS = 5
_MAX_DESCRIPTION_CHARS = 160

_DIRECT_PHRASE_PATTERN = (
    r"(?:hi|hello|hey|hiya|yo|good\s+(?:morning|afternoon|evening)|"
    r"thanks?|thank\s+you|thx|bye|goodbye|see\s+you|你好|您好|嗨|哈[啰囉喽]|"
    r"谢谢|多谢|再见|晚安)"
)
_DIRECT_SEPARATOR_PATTERN = r"[\s!\uFF01,.\uFF0C。?\uFF1F~\uFF5E]+"
_DIRECT_GREETING_RE = re.compile(
    rf"^{_DIRECT_PHRASE_PATTERN}"
    rf"(?:{_DIRECT_SEPARATOR_PATTERN}{_DIRECT_PHRASE_PATTERN})*"
    rf"[\s!\uFF01,.\uFF0C。?\uFF1F~\uFF5E]*$",
    re.IGNORECASE,
)

_PREFETCH_PROMPT = """You are the admission router for Vestry, a personal-finance agent.
Return one compact JSON object: {{"skills":["skill-id"],"route":"agentic"}}.

Use route "direct" only for a standalone greeting, thanks, or farewell that
needs no user facts, ledger data, calculation, research,
advice, explanation, recommendation, or action. Use "agentic" for every finance,
data, memory, planning, comparison, write, or ambiguous request.
An acknowledgment such as "done", "okay", or "好了" may resume an earlier
workflow. You do not have conversation history: route it to "agentic" so the
executor can read that history and current approval state.

Choose the smallest non-overlapping set of methods needed for the requested
outcome, at most {limit} skill ids. Prefer the most specific skill over broader
skills covering the same work. A person, purchase,
or transaction mentioned as context does not by itself request financial
optimization. Include both life and finance methods when the user asks for both.
Return JSON only."""


@dataclass(frozen=True, slots=True)
class TurnPlan:
    route: TurnRoute
    execution_kind: TurnExecutionKind = TurnExecutionKind.CHAT
    recommended_skill_ids: tuple[str, ...] = ()
    classifier_used: bool = False
    classifier_latency_ms: int | None = None
    classifier_error: str | None = None


def _certain_direct_route(query: str) -> bool:
    """Recognize only closed-set conversational openings.

    This bypass is intentionally narrow.  Anything containing a financial
    request, a number, multiple clauses, or unrecognized prose falls through to
    the fail-closed classifier.  It removes an otherwise unnecessary model call
    for the most common direct-turn examples without weakening admission safety.
    """

    normalized = " ".join(query.strip().split())
    return bool(
        normalized
        and len(normalized) <= 48
        and _DIRECT_GREETING_RE.fullmatch(normalized)
    )


def _catalog_prompt(query: str, manifests: list[SkillManifest]) -> str:
    lines: list[str] = []
    for manifest in manifests:
        description = (manifest.when_to_use or manifest.description or "").strip()
        description = " ".join(description.split())
        if len(description) > _MAX_DESCRIPTION_CHARS:
            description = f"{description[: _MAX_DESCRIPTION_CHARS - 1].rstrip()}…"
        lines.append(f"- {manifest.id}: {description}")
    return f"User request:\n{query.strip()}\n\nSkill catalog:\n" + "\n".join(lines)


def _parse_plan(text: str, *, valid_ids: set[str]) -> TurnPlan:
    payload = json.loads((text or "").strip())
    if (
        not isinstance(payload, Mapping)
        or payload.get("route") not in {"agentic", "direct"}
        or not isinstance(payload.get("skills"), list)
    ):
        raise ValueError("Admission response requires route and skills")
    route = (
        TurnRoute.DIRECT
        if payload.get("route") == TurnRoute.DIRECT.value
        else TurnRoute.AGENTIC
    )
    raw_skills = payload.get("skills")
    skills: list[str] = []
    if isinstance(raw_skills, list):
        for raw in raw_skills:
            if not isinstance(raw, str):
                continue
            skill_id = raw.strip()
            if skill_id in valid_ids and skill_id not in skills:
                skills.append(skill_id)
            if len(skills) >= _MAX_SKILLS:
                break
    if route is TurnRoute.DIRECT:
        skills.clear()
    return TurnPlan(
        route=route,
        execution_kind=TurnExecutionKind.CHAT,
        recommended_skill_ids=tuple(skills),
        classifier_used=True,
    )


class TurnPrefetch:
    """Run-owned admission and skill prefetch task.

    Unlike the former module-level registries, a task cannot leak into another
    run or survive its owner.  `close` cancels unfinished work on every terminal
    path, mirroring Codex's turn-scoped task ownership.
    """

    def __init__(
        self,
        task: asyncio.Task[TurnPlan] | None,
        *,
        immediate: TurnPlan | None = None,
    ) -> None:
        self._task = task
        self._immediate = immediate
        self._closed = False

    @classmethod
    def start(
        cls,
        *,
        request: TurnRequest,
        provider_registry: Any,
        allowed_skill_ids: tuple[str, ...] | None = None,
        unlimited: bool = False,
    ) -> TurnPrefetch:
        raw_persisted_kind = request.metadata.get("turn_execution_kind")
        if isinstance(raw_persisted_kind, str):
            try:
                persisted_kind = TurnExecutionKind(raw_persisted_kind)
            except ValueError as exc:
                raise ValueError("durable turn execution kind is invalid") from exc
            if (
                persisted_kind is TurnExecutionKind.FINANCIAL_MISSION
                and not get_settings().financial_missions_enabled
            ):
                persisted_kind = TurnExecutionKind.CHAT
            return cls(
                None,
                immediate=TurnPlan(
                    route=TurnRoute.AGENTIC,
                    execution_kind=persisted_kind,
                ),
            )
        if (
            get_settings().financial_missions_enabled
            and request.metadata.get("financial_mission_mode") == "required"
        ):
            return cls(
                None,
                immediate=TurnPlan(
                    route=TurnRoute.AGENTIC,
                    execution_kind=TurnExecutionKind.FINANCIAL_MISSION,
                    classifier_used=False,
                    classifier_latency_ms=0,
                ),
            )
        if _certain_direct_route(request.query):
            return cls(
                None,
                immediate=TurnPlan(
                    route=TurnRoute.DIRECT,
                    execution_kind=TurnExecutionKind.CHAT,
                    classifier_used=False,
                    classifier_latency_ms=0,
                ),
            )
        if unlimited:
            return cls(
                None,
                immediate=TurnPlan(
                    route=TurnRoute.AGENTIC,
                    classifier_latency_ms=0,
                ),
            )
        task = asyncio.create_task(
            cls._classify(
                request=request,
                provider_registry=provider_registry,
                allowed_skill_ids=allowed_skill_ids,
            ),
            name=f"vestry-prefetch-{request.run_id}",
        )
        return cls(task)

    @staticmethod
    async def _classify(
        *,
        request: TurnRequest,
        provider_registry: Any,
        allowed_skill_ids: tuple[str, ...] | None,
    ) -> TurnPlan:
        from vestry.runtime.model_routing import ModelSlot, resolve_provider_client
        from vestry.runtime.skills.registry import get_skill_registry

        started = time.monotonic()
        settings = get_settings()
        manifests: list[SkillManifest] = []
        if settings.skill_discovery_enabled:
            manifests = list(
                visible_skill_manifests(
                    get_skill_registry(),
                    allowed_skill_ids=allowed_skill_ids,
                )
            )
        slot = ModelSlot.SKILL_DISCOVERY if manifests else ModelSlot.TURN_OPENING
        binding = None
        try:
            client, binding = resolve_provider_client(
                slot,
                provider_registry=provider_registry,
            )
            if not getattr(client, "enabled", False):
                return TurnPlan(
                    route=TurnRoute.AGENTIC,
                    execution_kind=TurnExecutionKind.CHAT,
                    classifier_error="ProviderUnavailable",
                )
            prompt = _catalog_prompt(request.query, manifests)
            raw_user_id = request.metadata.get("user_id") or request.metadata.get(
                "actor"
            )
            user_id = (
                raw_user_id.strip()
                if isinstance(raw_user_id, str) and raw_user_id.strip()
                else None
            )
            with ai_usage_scope(
                user_id=user_id,
                scenario="turn_prefetch",
                run_id=request.run_id,
                session_id=request.session_id,
            ):
                response = await client.create(
                    model=binding.model,
                    input=[
                        {
                            "role": "system",
                            "content": _PREFETCH_PROMPT.format(limit=_MAX_SKILLS),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    stream=False,
                    temperature=0.0,
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "turn_plan",
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "route": {
                                        "type": "string",
                                        "enum": ["agentic", "direct"],
                                    },
                                    "skills": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                },
                                "required": ["route", "skills"],
                                "additionalProperties": False,
                            },
                        }
                    },
                )
            plan = _parse_plan(
                extract_response_text(response),
                valid_ids={manifest.id for manifest in manifests},
            )
            return TurnPlan(
                # The classifier sees only this utterance, never the thread.
                # It cannot prove that a short reply is context independent.
                route=(
                    plan.route
                    if _certain_direct_route(request.query)
                    else TurnRoute.AGENTIC
                ),
                execution_kind=plan.execution_kind,
                recommended_skill_ids=plan.recommended_skill_ids,
                classifier_used=True,
                classifier_latency_ms=max(
                    0,
                    int((time.monotonic() - started) * 1000),
                ),
            )
        except Exception as exc:
            logger.warning(
                "turn_prefetch_failed",
                run_id=request.run_id,
                slot=slot.value,
                binding_source=binding.source if binding is not None else None,
                provider_request_id=getattr(exc, "provider_request_id", None),
                status_code=getattr(exc, "status_code", None),
                error_type=type(exc).__name__,
                error=str(exc),
            )
            return TurnPlan(
                route=TurnRoute.AGENTIC,
                execution_kind=TurnExecutionKind.CHAT,
                classifier_used=True,
                classifier_error=type(exc).__name__,
                classifier_latency_ms=max(
                    0,
                    int((time.monotonic() - started) * 1000),
                ),
            )

    async def collect(self, *, timeout: float | None = None) -> TurnPlan:
        # Preparation is awaited. Provider transport owns its request timeout;
        # a second, shorter deadline discarded otherwise successful matching.
        if self._closed:
            raise RuntimeError("TurnPrefetch is closed")
        if self._immediate is not None:
            return self._immediate
        if self._task is None:
            return TurnPlan(
                route=TurnRoute.AGENTIC,
                execution_kind=TurnExecutionKind.CHAT,
            )
        try:
            return await asyncio.wait_for(asyncio.shield(self._task), timeout=timeout)
        except TimeoutError:
            logger.warning("turn_prefetch_timeout", timeout_s=timeout)
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
            return TurnPlan(
                route=TurnRoute.AGENTIC,
                execution_kind=TurnExecutionKind.CHAT,
                classifier_used=True,
                classifier_error="TimeoutError",
            )

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        task = self._task
        self._task = None
        if task is None or task.done():
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


__all__ = ["TurnPlan", "TurnPrefetch"]
