"""Runtime skill limits (aligned with Claude Code listing budget ideas)."""

from __future__ import annotations

# Show the highest-priority triggers at admission; Skill search covers the rest.
DEFAULT_SKILL_LISTING_CHAR_BUDGET = 2_800
MAX_LISTING_ENTRY_CHARS = 96
MAX_SKILL_BODY_BYTES = 96_000
MAX_SKILL_BODY_CHARS = 48_000

SKILL_TOOL_NAME = "Skill"

SKILL_TOOL_DESCRIPTION = (
    "Discover or load a runtime Skill. Use action=search with query to find skills "
    "omitted from the initial catalog, or omit query to browse a bounded page. "
    "Load an exact skill id with skill. To read a companion Markdown file, "
    "include its relative path in resource. The first read also loads the skill entry point."
)

SKILL_INPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "action": {"type": "string", "enum": ["load", "search"]},
        "skill": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512,
            "description": (
                "Exact skill id from discovery; required for load (default action)."
            ),
        },
        "args": {"type": "string", "maxLength": 4000},
        "resource": {"type": "string", "minLength": 1, "maxLength": 1024},
        "query": {"type": "string", "maxLength": 1000},
        "package_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "Optional exact package ID filter for search.",
        },
        "installation_id": {
            "type": "string",
            "minLength": 1,
            "maxLength": 128,
            "description": "Optional exact installation ID filter for search.",
        },
        "offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
        "limit": {"type": "integer", "minimum": 1, "maximum": 25},
    },
}
