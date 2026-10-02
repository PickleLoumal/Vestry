"""Orchestrator system prompt."""

from vestry.prompts.registry import get_prompt

ORCHESTRATOR_SYSTEM_PROMPT = get_prompt("orchestrator/system-v1")
