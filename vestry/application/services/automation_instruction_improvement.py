"""Improve user-authored Automation instructions without executing tools."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from vestry.automation.instruction import validate_automation_instruction
from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.response_turn_adapter import (
    extract_response_delta_text,
    extract_response_text,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.orchestrator.chat_model_modes import (
    provider_options_for_chat_model_mode,
    resolve_chat_model_mode,
)
from vestry.runtime.providers.base import ProviderRegistry

_SYSTEM_PROMPT = """\
You improve instructions for a personal-finance Automation.

Return only the rewritten instruction in the same language as the user's draft.
Make the instruction specific, operational, and easy for an autonomous agent to
follow. Preserve the user's intent and every supplied fact. Clarify the desired
analysis, decision criteria, and output when the draft implies them, but do not
invent schedules, thresholds, recipients, financial facts, or permissions.

The capability and skill context below describes what the Automation may use.
Use it only to keep the instruction feasible. Never mention internal capability
names, skill identifiers, tools, functions, APIs, parameters, or implementation
mechanics. Do not add a heading, explanation, quotation marks, or Markdown fence.
"""


def _context_lines(values: Iterable[str], *, limit: int = 24) -> str:
    normalized = [value.strip() for value in values if value.strip()]
    return "\n".join(f"- {value}" for value in normalized[:limit]) or "- None selected"


def _normalize_model_output(value: str) -> str:
    normalized = value.strip()
    if normalized.startswith("```") and normalized.endswith("```"):
        lines = normalized.splitlines()
        normalized = "\n".join(lines[1:-1]).strip()
    if (
        len(normalized) >= 2
        and normalized[0] == normalized[-1]
        and normalized[0] in {'"', "'", "\u201c", "\u2018"}
    ):
        normalized = normalized[1:-1].strip()
    return normalized


class AutomationInstructionImprover:
    """One-shot model call that returns an instruction-only result."""

    def __init__(self, *, provider_registry: ProviderRegistry) -> None:
        self._provider_registry = provider_registry

    async def improve(
        self,
        *,
        instruction: str,
        model_mode: str,
        capability_context: Iterable[str] = (),
        skill_context: Iterable[str] = (),
        forbidden_capability_names: Iterable[str] = (),
    ) -> str:
        profile = resolve_chat_model_mode(model_mode)
        resolved = self._provider_registry.resolve(
            provider=profile.provider,
            provider_model=profile.provider_model,
        )
        if not resolved.enabled:
            raise RuntimeError(f"{profile.provider.value} provider is disabled")

        request: dict[str, Any] = {
            "model": resolved.model,
            "input": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "Current instruction:\n"
                        f"{instruction.strip()}\n\n"
                        "Available capability context (internal; do not echo names):\n"
                        f"{_context_lines(capability_context)}\n\n"
                        "Selected skill context (internal; do not echo identifiers):\n"
                        f"{_context_lines(skill_context)}"
                    ),
                },
            ],
            "temperature": 0.25,
            "max_output_tokens": 1_500,
        }
        provider_options = provider_options_for_chat_model_mode(profile.id)
        if provider_options is not None:
            request["extra_body"] = {"provider_options": provider_options}

        with ai_usage_scope(scenario="automation_instruction_improvement"):
            if resolved.capabilities.supports_non_streaming:
                response = await resolved.client.create(**request, stream=False)
                response_status = (
                    response.get("status")
                    if isinstance(response, Mapping)
                    else getattr(response, "status", None)
                )
                # Compact adapter projections may omit status; an explicit
                # unsuccessful status must never publish a partial instruction.
                if response_status is not None and response_status != "completed":
                    raise RuntimeError("The model did not complete the instruction")
                output = extract_response_text(response)
            else:
                response_stream = await resolved.client.create(**request, stream=True)
                chunks: list[str] = []
                completed = False
                async for event in response_stream:
                    if isinstance(event, ResponseCompleted):
                        if (
                            event.terminal_status != "completed"
                            or event.finish_reason == "length"
                        ):
                            raise RuntimeError(
                                "The model did not complete the instruction"
                            )
                        completed = True
                    text = extract_response_delta_text(event)
                    if text is not None:
                        chunks.append(text)
                if not completed:
                    raise RuntimeError("The model did not complete the instruction")
                output = "".join(chunks)

        improved = _normalize_model_output(output)
        if not improved:
            raise RuntimeError("The model returned an empty instruction")
        if len(improved) > 50_000:
            raise RuntimeError("The improved instruction is too long")
        return validate_automation_instruction(
            improved,
            capability_names=forbidden_capability_names,
        )


__all__ = ["AutomationInstructionImprover"]
