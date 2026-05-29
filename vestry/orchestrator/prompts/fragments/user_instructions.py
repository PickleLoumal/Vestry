from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs

_HEADINGS = {"user_profile": "User Profile", "playbook": "User Playbook"}


def render_user_instructions_fragment(inputs: SystemPromptInputs) -> str | None:
    items = inputs.user_instructions
    if not items:
        return None
    blocks: list[str] = ["## User Instructions"]
    for memory_type in ("user_profile", "playbook"):
        rows = [m for m in items if m.memory_type == memory_type]
        if not rows:
            continue
        blocks.append(f"### {_HEADINGS[memory_type]}")
        for m in rows:
            title = (m.title or "").strip()
            body = (m.body or "").strip()
            blocks.append(f"- **{title}**: {body}" if title else f"- {body}")
    return "\n".join(blocks) if len(blocks) > 1 else None
