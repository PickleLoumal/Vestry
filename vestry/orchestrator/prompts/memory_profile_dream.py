"""Prompt for Dream's evidence-backed financial profile synthesis."""

from __future__ import annotations

from typing import Any, Final

from vestry.prompts.registry import get_prompt

PROFILE_DREAM_SCHEMA: Final[dict[str, Any]] = {
    "name": "vestry_memory_profile_dream_v1",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "profile_title": {
                "type": "string",
                "maxLength": 120,
                "description": "Concise title for the independent Dream profile.",
            },
            "profile_body": {
                "type": "string",
                "maxLength": 4000,
                "deprecated": True,
                "description": (
                    "Legacy fallback. Prefer section_patches."
                ),
            },
            "section_patches": {
                "type": "array",
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "key": {
                            "type": "string",
                            "enum": [
                                "cashflow_profile",
                                "spending_pattern",
                                "risk_constraint_profile",
                                "goals_upcoming_events",
                                "evidence_boundary",
                            ],
                        },
                        "action": {
                            "type": "string",
                            "enum": ["replace", "clear", "keep"],
                        },
                        "content": {
                            "type": "string",
                            "maxLength": 2000,
                        },
                        "reason": {
                            "type": "string",
                            "maxLength": 500,
                        },
                    },
                    "required": ["key", "action"],
                },
                "description": (
                    "Section patches for the independent Dream financial "
                    "profile. clear requires reason; replace requires content."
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
            "section_patches",
            "confidence",
            "evidence_ids",
        ],
    },
}

PROFILE_DREAM_SYSTEM_PROMPT: Final[str] = get_prompt("nodes/profile-dream/system-v1")


def build_profile_dream_user_prompt(
    *,
    user_id: str,
    existing_profile_body: str | None,
    signal_inventory: str,
    recent_transaction_evidence: str | None = None,
    conversation_style_evidence: str | None = None,
) -> str:
    existing = existing_profile_body.strip() if existing_profile_body else "(none)"
    transaction_evidence = (
        recent_transaction_evidence.strip() if recent_transaction_evidence else "(none)"
    )
    style_evidence = (
        conversation_style_evidence.strip() if conversation_style_evidence else "(none)"
    )
    return f"""
User id: {user_id}

Existing Dream financial profile:
{existing}

Audited profile signal inventory:
{signal_inventory or "(none)"}

Recent transaction evidence:
{transaction_evidence}

Conversation style evidence:
{style_evidence}

Task:
Update the independent Dream financial profile by returning section_patches for
these fixed sections only:
- cashflow_profile => Cashflow Profile
- spending_pattern => Spending Pattern
- risk_constraint_profile => Risk/Constraint Profile
- goals_upcoming_events => Goals & Upcoming Events
- evidence_boundary => Evidence Boundary

Use the recent transaction evidence to infer cashflow, spending patterns,
financial constraints, goals, upcoming events, and evidence limits. Use exact
amounts as analysis input, but do not preserve single-transaction ledger details
verbatim in the profile body.
Use conversation evidence only for explicitly stated goals, constraints, and
bookkeeping/financial preferences.
Every durable claim should be grounded in evidence_ids from the signal inventory
or clearly bounded as a recent transaction/chat pattern. If the signal inventory
is empty but transaction/chat evidence is present, still synthesize the profile.
Keep useful nuance and human warmth, but do not over-psychologize.
Avoid legally sensitive attributes; financial behavior labels must be grounded in
observable evidence and phrased as patterns, not moral judgment.
If the evidence is thin, use cautious language or omit the claim.
Use action=keep when a section should remain unchanged. Use action=clear only
when evidence invalidates a previous section, and include a reason; also explain
the limitation inside evidence_boundary.
""".strip()


__all__ = [
    "PROFILE_DREAM_SCHEMA",
    "PROFILE_DREAM_SYSTEM_PROMPT",
    "build_profile_dream_user_prompt",
]
