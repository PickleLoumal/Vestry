"""Dream consolidation prompt for the curated memory layer (PR4).

Adapted from Claude Code's `memdir/consolidationPrompt.ts`. The dream
runner forks a sub-agent that reviews a user's *active* curated
memories and proposes a small, conservative set of edits to keep the
store coherent over time:

- merging two memories that say the same thing,
- tightening or rewriting one whose wording has gotten brittle,
- pruning one that is clearly obsolete (with the strict carve-out that
  ``user_profile`` is never deleted — only superseded),
- doing nothing when the store is already clean.

Three things the prompt consciously inherits from CC's design:

1. **Phase separation in the system prompt.** We tell the LLM to walk
   four phases (intake -> dedupe -> coherence -> hygiene) and emit a
   single JSON document at the end. Empty ``ops`` is a valid, expected
   output — the runner is a gardener, not a writer.
2. **Closed op vocabulary.** The four ops mirror what the curated
   service already exposes (``no_op`` / ``supersede`` / ``delete`` /
   ``rewrite``). ``rewrite`` is implemented as a ``supersede`` whose
   ``new_*`` fields rephrase the body in place — keeping a single
   write path on the storage side.
3. **No ID hallucination.** All ids that appear in the output MUST
   come from the inventory rendered in the user prompt. The runner
   double-checks this on apply and rolls the whole transaction back if
   any id is unknown — but the prompt also says it explicitly so the
   model fails the right way.

Only the prompt strings live here. The apply transaction, the gate
that decides *when* to run, and the advisory-lock single-flight all
live in ``vestry.infrastructure.rag.dream`` — the prompt is
intentionally storage-agnostic.
"""

from __future__ import annotations

from typing import Any, Final

from vestry.prompts.registry import get_prompt

# ---------------------------------------------------------------------------
# Output schema
# ---------------------------------------------------------------------------

# A single closed schema that fits all four ops. We collapse them onto
# one shape (with nullable fields per op) so the provider's
# ``response_format=json_schema`` path can validate without union
# branching, which not every gateway supports cleanly.
DREAM_OP_SCHEMA: Final[dict[str, Any]] = {
    "name": "vestry_memory_consolidation_v1",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ops": {
                "type": "array",
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": [
                                "no_op",
                                "supersede",
                                "delete",
                                "rewrite",
                            ],
                            "description": (
                                "Edit kind. ``rewrite`` is just a "
                                "supersede that rephrases the existing "
                                "memory in place; ``supersede`` is the "
                                "canonical 'replace A with B because B "
                                "is more accurate / complete' edit."
                            ),
                        },
                        "memory_id": {
                            "type": ["string", "null"],
                            "description": (
                                "The existing memory being changed. "
                                "MUST appear in the inventory. Required "
                                "for supersede / delete / rewrite; null "
                                "for no_op."
                            ),
                        },
                        "merged_ids": {
                            "type": ["array", "null"],
                            "items": {"type": "string"},
                            "maxItems": 8,
                            "description": (
                                "Optional sibling ids being absorbed "
                                "into ``memory_id`` by this supersede. "
                                "Each one will also be marked superseded "
                                "by the new row. Use to dedupe a small "
                                "cluster in one op."
                            ),
                        },
                        "new_title": {
                            "type": ["string", "null"],
                            "maxLength": 120,
                        },
                        "new_body": {
                            "type": ["string", "null"],
                            "maxLength": 2000,
                        },
                        "reason": {
                            "type": ["string", "null"],
                            "maxLength": 240,
                            "description": (
                                "Short rationale (≤240 chars). Logged "
                                "alongside the op so a human can audit "
                                "consolidation later."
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


# ---------------------------------------------------------------------------
# System prompt (phase walk + guardrails)
# ---------------------------------------------------------------------------

# Vestry-specific guardrail: the consolidation pass must never delete
# a ``user_profile`` row. Profile facts are the layer that justifies
# advice across sessions; if they need to change, supersede with the
# corrected body. Deleting them silently would let the next session
# regress to "I don't know who you are."
DREAM_GUARDRAILS_SECTION: Final[str] = """## Hard guardrails

- Never `delete` a `user_profile` memory. If it is wrong, `supersede` it
  with the corrected body. Profile data justifies cross-session advice;
  silently dropping it makes the next session forget who the user is.
- Never invent an id. Every `memory_id`, `merged_ids[*]`, and
  `supersedes_id` MUST appear in the inventory exactly as shown. The
  apply layer will reject the whole batch if any id is unknown.
- Never `delete` a memory just because it duplicates another — issue a
  `supersede` (optionally with `merged_ids`) so the chain stays
  auditable.
- Never write live numbers, `[ref:...]` tokens, or transaction-scoped
  identifiers into `new_body`. Those rules from the writer prompt
  apply equally here.
- Prefer fewer, higher-confidence edits over many marginal ones. An
  empty `ops` list is a fully valid, expected output when the store is
  already coherent.
"""


DREAM_SYSTEM_PROMPT: Final[str] = get_prompt("nodes/memory-dream/system-v1")


# ---------------------------------------------------------------------------
# User prompt (inventory + recent activity)
# ---------------------------------------------------------------------------


def build_dream_user_prompt(
    *,
    user_id: str,
    inventory: str,
    recent_session_summary: str | None = None,
) -> str:
    """Render the per-run user prompt.

    ``inventory`` is the canonical multi-line listing of the user's
    *active* (non-superseded) curated memories produced by
    ``DreamRunner._render_inventory``. Each line carries
    ``id``, ``memory_type``, ``confidence``, age, and the title /
    body — exactly what Phase 1 needs and exactly the universe of ids
    the model is allowed to reference.

    ``recent_session_summary`` is an optional short note (e.g. "3
    sessions in the last 14 days") that lets the model weigh
    recency. Keep it terse — heavy context here biases the model
    toward *writing* rather than *gardening*.
    """
    parts: list[str] = [
        f"User: {user_id}",
        "",
        "## Active curated memories (full inventory)",
        inventory.strip() if inventory.strip() else "(none)",
    ]
    if recent_session_summary:
        parts.extend(
            [
                "",
                "## Recent activity",
                recent_session_summary.strip(),
            ]
        )
    parts.extend(
        [
            "",
            "Walk the four phases. Output one JSON object matching the",
            "`vestry_memory_consolidation_v1` schema. An empty `ops`",
            "list is correct when the store is already coherent.",
        ]
    )
    return "\n".join(parts)


__all__ = [
    "DREAM_GUARDRAILS_SECTION",
    "DREAM_OP_SCHEMA",
    "DREAM_SYSTEM_PROMPT",
    "build_dream_user_prompt",
]
