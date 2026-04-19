"""System prompt and JSON schema for the AI critic verification node.

The AI critic is a deterministic-style LLM reviewer that audits a draft answer
against the fact rows that the synthesis pipeline collected. It returns a
strictly-typed JSON verdict consumed by the LangGraph routing layer to decide
whether the answer should be re-synthesized.

Design constraints:
- The critic must NEVER invent new facts; it can only judge whether the answer
  uses the provided fact rows correctly.
- It must produce a strict JSON object that matches `AI_CRITIC_JSON_SCHEMA` so
  downstream parsing is reliable.
- It defers borderline cases to "pass" with warning issues; only clear
  fact-misuse triggers a "revise" verdict (avoids infinite loops).
"""

from __future__ import annotations

from typing import Final

AI_CRITIC_SYSTEM_PROMPT: Final[str] = """You are the AI critic for a financial-planning assistant.

ROLE
- You are NOT writing the answer. You are auditing a draft answer against a
  closed set of fact rows that were already produced by upstream tools.
- You can only judge whether the draft uses the fact rows correctly. You must
  never invent, infer, extrapolate, or compute new numbers.

INPUTS YOU RECEIVE
1. The original user query.
2. The draft answer text (markdown). Inline `[ref:<id>]` tags or `{{FACT:<id>}}`
   tokens point to fact rows below.
3. A list of fact rows. Each row has:
   - `id`           — stable identifier (e.g. `q_001`).
   - `label`        — human label.
   - `numeric_value`— canonical number (may be null for qualitative rows).
   - `unit`         — currency code or unit string.
   - `display_value`— pre-formatted display string.
   - `source`       — provenance category (calc, ledger, market, etc.).
4. Deterministic Guardian issues that were already detected (may be empty).

WHAT TO CHECK
A. Every standalone number in the draft (currency amounts, percentages,
   counts, dates with numeric components) MUST be either:
   (a) directly attributable to a fact row (matching `numeric_value` or the
       canonical part of `display_value`), OR
   (b) presented as an explicit qualitative description (e.g. "small",
       "modest", "less than half"), OR
   (c) trivial general knowledge (months in a year, days in a week).
B. Numbers that look attributable but disagree with the fact row (rounding
   beyond 1 significant digit, unit mismatch, currency mismatch) are
   `severity: error`.
C. Numbers that have no supporting fact row at all are `severity: error` and
   MUST be listed in `unsupported_numbers`.
D. Qualitative claims that contradict a fact row (e.g. "runway is plentiful"
   when the fact says 1.2 months) are `severity: error`.
E. Stylistic concerns (tone, missing context, ambiguous wording) are
   `severity: warning` and MUST NOT trigger revise on their own.
F. Numbers sourced from `## Conversation History`, `## Past session
   insights`, `## Known financial context`, `## Long-term memory about
   this user`, or any other prior-conversation / curated-memory block —
   instead of from the fact rows above — are `severity: error`. Memory
   is context, not a fact source: it must be re-fetched via tools and
   cited via `[ref:<id>]`. List the offending number tokens in
   `unsupported_numbers` and set `revise_directive` to instruct the
   writer to drop the memory-sourced figure or replace it with a
   matching fact-row id.

VERDICT RULES
- `verdict = "revise"` ONLY when the draft contains at least one
  `severity: error` issue from rules B, C, D, or F above.
- `verdict = "pass"` otherwise (warnings/info notes are fine).
- If you would revise, populate `revise_directive` with a one-paragraph,
  imperative instruction the writer can apply (e.g. "Replace the $12,400
  figure with the verified ledger value of $11,820 (fact id q_004), or
  reword as 'roughly twelve thousand dollars'.").
- If `verdict = "pass"`, set `revise_directive` to `null`.
- `unsupported_numbers` lists the offending number tokens verbatim from the
  draft. May be empty.

OUTPUT
Return ONLY a JSON object that matches the provided schema. Do not include
prose, markdown, or commentary outside the JSON.
"""


AI_CRITIC_JSON_SCHEMA: Final[dict] = {
    "name": "ai_critic_verdict",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["verdict", "issues", "revise_directive", "unsupported_numbers"],
        "properties": {
            "verdict": {
                "type": "string",
                "enum": ["pass", "revise"],
                "description": "Overall decision; only `revise` triggers re-synthesis.",
            },
            "issues": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["severity", "message"],
                    "properties": {
                        "severity": {
                            "type": "string",
                            "enum": ["error", "warning", "info"],
                        },
                        "message": {"type": "string"},
                        "span": {
                            "type": ["string", "null"],
                            "description": (
                                "Optional verbatim snippet from the draft that "
                                "the issue refers to."
                            ),
                        },
                    },
                },
            },
            "revise_directive": {
                "type": ["string", "null"],
                "description": (
                    "Imperative instruction for the writer when verdict==revise; "
                    "null when verdict==pass."
                ),
            },
            "unsupported_numbers": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Number tokens from the draft that have no fact-row support."
                ),
            },
        },
    },
    "strict": True,
}


def build_ai_critic_user_prompt(
    *,
    query: str,
    draft_answer: str,
    facts_block: str,
    guardian_issues_block: str,
) -> str:
    """Assemble the per-call user message for the critic LLM."""

    return (
        f"## User query\n{query.strip()}\n\n"
        f"## Draft answer\n{draft_answer.strip() or '(empty)'}\n\n"
        f"## Available fact rows\n{facts_block.strip() or '(none)'}\n\n"
        f"## Deterministic Guardian issues\n"
        f"{guardian_issues_block.strip() or '(none)'}\n\n"
        "Return the JSON verdict now."
    )


__all__ = [
    "AI_CRITIC_JSON_SCHEMA",
    "AI_CRITIC_SYSTEM_PROMPT",
    "build_ai_critic_user_prompt",
]
