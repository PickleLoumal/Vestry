"""Prompt for Dream's evidence-backed consumer/lifestyle profile synthesis."""

from __future__ import annotations

from typing import Any, Final

PROFILE_DREAM_SCHEMA: Final[dict[str, Any]] = {
    "name": "vestry_memory_profile_dream_v1",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "profile_title": {
                "type": "string",
                "maxLength": 120,
                "description": "Concise title for the user_profile memory.",
            },
            "profile_body": {
                "type": "string",
                "maxLength": 4000,
                "description": (
                    "Markdown bullets with cautious, evidence-backed "
                    "profile claims."
                ),
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
            },
            "evidence_ids": {
                "type": "array",
                "items": {"type": "string"},
                "maxItems": 50,
                "description": "Only evidence ids from the provided signal inventory.",
            },
        },
        "required": [
            "profile_title",
            "profile_body",
            "confidence",
            "evidence_ids",
        ],
    },
}

PROFILE_DREAM_SYSTEM_PROMPT: Final[str] = """
You update Vestry's long-lived user_profile memory from audited profile signals.

Write only lifestyle and consumption preferences directly supported by evidence.
Allowed: breakfast/merchant preferences, dining vs grocery patterns, transport mode,
travel interest, and similar low-risk consumer habits.

Forbidden:
- sensitive attributes or protected-class inference
- moral judgments or personality labels such as 自控力差
- medical, political, religious, relationship, or sexuality inference
- absolute claims; prefer cautious language such as 最近倾向于, 多次出现, 可谨慎视为

Return exactly one JSON object matching the schema. evidence_ids must be copied
from the inventory; never invent ids.
""".strip()


def build_profile_dream_user_prompt(
    *,
    user_id: str,
    existing_profile_body: str | None,
    signal_inventory: str,
) -> str:
    existing = existing_profile_body.strip() if existing_profile_body else "(none)"
    return f"""
User id: {user_id}

Existing user_profile:
{existing}

Audited profile signal inventory:
{signal_inventory or "(none)"}

Task:
Update the user_profile as a compact SOUL-like consumer/lifestyle portrait.
Every bullet must be grounded in evidence_ids from the signal inventory.
Keep useful nuance and human warmth, but do not over-psychologize.
避免敏感推断和 moral wording; explicitly avoid labels like 自控力差.
If the evidence is thin, use cautious language or omit the claim.
""".strip()


__all__ = [
    "PROFILE_DREAM_SCHEMA",
    "PROFILE_DREAM_SYSTEM_PROMPT",
    "build_profile_dream_user_prompt",
]
