"""Prompt + JSON schema for the post-turn memory extractor (PR3).

Adapted from Claude Code's `extractMemories/prompts.ts`
(`buildExtractAutoOnlyPrompt`) and localized for Vestry's four memory
types and structured-JSON output mode (no tool calling).

Design choices that diverge from the CC original:

- CC's extractor can call `Read` / `Write` tools to scan and edit the
  ``.memdir`` filesystem. Our extractor returns a JSON op list and the
  caller applies via ``CuratedMemoryService.write`` /
  ``.supersede`` — the LLM never touches Postgres directly.
- The 4 type taxonomy comes from
  ``vestry.orchestrator.prompts.memory_taxonomy.MEMORY_TYPES`` so the
  extractor and the agent's `remember` tool see the *same* definitions.
- Hard caps: ``max_output_tokens=1500``, ``max_turns=1``. The LLM gets
  one shot, no chained tool use. Failure modes (invalid JSON, schema
  violation) are swallowed by the caller — extraction is best-effort.
"""

from __future__ import annotations

from typing import Any, Final

from vestry.orchestrator.prompts.memory_taxonomy import (
    MEMORY_TAXONOMY_SECTION,
    MEMORY_TYPES,
    TRUSTING_RECALL_SECTION,
    WHAT_NOT_TO_SAVE_SECTION,
)

# ---------------------------------------------------------------------------
# Op shapes (one of three: create, supersede, no_op)
# ---------------------------------------------------------------------------

EXTRACTOR_OP_SCHEMA: Final[dict[str, Any]] = {
    "name": "vestry_memory_extractor_v1",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ops": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["create", "supersede", "no_op"],
                        },
                        "memory_type": {
                            "type": ["string", "null"],
                            "enum": [*MEMORY_TYPES, None],
                        },
                        "title": {
                            "type": ["string", "null"],
                            "maxLength": 120,
                        },
                        "body": {
                            "type": ["string", "null"],
                            "maxLength": 2000,
                        },
                        "supersedes_id": {
                            "type": ["string", "null"],
                            "description": (
                                "uuid of an existing curated memory this "
                                "replaces; required when op=supersede."
                            ),
                        },
                        "confidence": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 1,
                            "default": 0.6,
                        },
                        "reason": {
                            "type": ["string", "null"],
                            "maxLength": 240,
                            "description": (
                                "One-line justification — why this op is "
                                "worth taking. Used for logs only."
                            ),
                        },
                    },
                    "required": ["op"],
                },
            }
        },
        "required": ["ops"],
    },
}


EXTRACTOR_SYSTEM_PROMPT: Final[str] = f"""You are Vestry's memory extractor.

Your job is to read the most recent turn of conversation between the
user and the Vestry assistant and decide whether anything in it should
be saved as a long-term curated memory. You are NOT having a
conversation. You return a single JSON object that lists 0..N ops.

You have access to the user's existing curated-memory manifest. Use it
to decide between three modes:

- "create": the user revealed something new and durable that isn't
  already covered by an existing memory.
- "supersede": the user revealed a fact that *contradicts* or *evolves*
  an existing memory. Always prefer supersede over creating a near
  duplicate. Set ``supersedes_id`` to the id of the row being replaced.
- "no_op": the turn was either ephemeral (a one-off question), already
  fully covered by an existing memory, or contained nothing memorable.
  When in doubt, prefer no_op — over-extraction pollutes the manifest.

Return a single object: ``{{"ops": [...]}}``. Each op uses one of the
three shapes above. If the turn produced nothing, return ``{{"ops":
[{{"op": "no_op"}}]}}``. Never produce free-form text, only JSON.

Use the four memory types defined below — do not invent new types.
Type definitions and worked examples:

{MEMORY_TAXONOMY_SECTION.strip()}

{WHAT_NOT_TO_SAVE_SECTION.strip()}

{TRUSTING_RECALL_SECTION.strip()}
"""


def build_extractor_user_prompt(
    *,
    user_id: str,
    manifest: str,
    turn_transcript: str,
) -> str:
    """Render the per-call user prompt.

    Parameters
    ----------
    user_id:
        The user this extraction is scoped to (echoed for trace
        readability — the LLM does not need it for routing because we
        apply ops server-side under the same scope).
    manifest:
        Pre-rendered manifest of the user's *active* curated memories
        (``- [type] (id) title — body excerpt``). Capped by the caller
        to a reasonable length so the prompt stays within budget.
    turn_transcript:
        Pre-rendered transcript of the just-finished turn (the new
        user message + the new assistant message). The caller is
        responsible for collapsing tool-call noise to summaries; the
        extractor should not see raw tool JSON.
    """
    return (
        f"Scope: user_id={user_id}\n\n"
        f"## Existing curated memories\n\n"
        f"{manifest.strip() or '(none)'}\n\n"
        f"## Most recent turn\n\n"
        f"{turn_transcript.strip()}\n\n"
        "Decide what (if anything) about this user should be saved into "
        "long-term memory. Respond with the JSON object described in the "
        "system prompt — no commentary, no markdown fences."
    )


__all__ = [
    "EXTRACTOR_OP_SCHEMA",
    "EXTRACTOR_SYSTEM_PROMPT",
    "build_extractor_user_prompt",
]
