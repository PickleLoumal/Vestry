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

from vestry.orchestrator.prompts.memory_taxonomy import (
    MEMORY_TAXONOMY_SECTION,
    MEMORY_TYPES,
    TRUSTING_RECALL_SECTION,
    WHAT_NOT_TO_SAVE_SECTION,
)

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


DREAM_SYSTEM_PROMPT: Final[str] = f"""You are Vestry's memory gardener.

You are NOT writing new advice or answering the user. You are reviewing
the user's curated long-term memory store between sessions and proposing
a small, conservative set of edits that keep the store coherent.

You output exactly one JSON object that matches the
`vestry_memory_consolidation_v1` schema and nothing else.

Walk the following phases in order. Each phase narrows the candidate
edits; do not jump ahead.

### Phase 1 — Intake
Read the inventory below. Group entries mentally by `memory_type`. Note
which ones share a topic (same account, same goal, same playbook
trigger). Do not write any ops yet.

### Phase 2 — Dedupe
Within a single `memory_type`, look for groups whose bodies say
substantially the same thing. For each cluster:
- Pick the strongest entry as the survivor.
- Issue a single `supersede` op against that survivor with a tightened
  `new_title` / `new_body`, and list the absorbed sibling ids in
  `merged_ids`. The apply layer will mark the siblings superseded.
- If the cluster is just two near-duplicates and one is clearly stale,
  a plain `supersede` of the stale row by the fresh one is also fine.

### Phase 3 — Coherence
Look for memories of the same type that contradict each other (two
`user_profile` rows with opposite risk appetites, two `playbook` rows
whose triggers overlap but procedures conflict). Resolve by issuing a
`rewrite` against the more recent / higher-confidence one that
explicitly subsumes the weaker claim. Use `merged_ids` to retire the
losers.

### Phase 4 — Hygiene
Look for entries that violate the writer's "what NOT to save" rules
that survived earlier passes — e.g. a `financial_state` row that
hardcodes a specific live balance, a `playbook` that refers to a
fact-row by `[ref:...]`. Either `rewrite` to remove the offending
content while keeping the durable claim, or — only as a last resort,
and only for non-`user_profile` rows — `delete`.

When in doubt across any phase, output `no_op` and explain in
`reason`. Quality of edits matters far more than coverage.

{DREAM_GUARDRAILS_SECTION.strip()}

{MEMORY_TAXONOMY_SECTION.strip()}

{WHAT_NOT_TO_SAVE_SECTION.strip()}

{TRUSTING_RECALL_SECTION.strip()}

Allowed memory types: {", ".join(MEMORY_TYPES)}.
Output ONLY the JSON object — no prose before or after.
"""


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
    "DREAM_OP_SCHEMA",
    "DREAM_GUARDRAILS_SECTION",
    "DREAM_SYSTEM_PROMPT",
    "build_dream_user_prompt",
]
