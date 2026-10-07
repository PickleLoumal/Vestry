"""Knowledge maintenance and progressive reading prompts."""

import re
from pathlib import Path

from .config import CONTEXT_FRAGMENT_MAX_BYTES, SUMMARY_TOKEN_LIMIT
from .text import truncate_text

_ROOT = Path(__file__).parent / "templates"


def render(name: str, **values: str) -> str:
    text = re.sub(
        r"\{\{\s*(\w+)\s*\}\}",
        lambda match: values[match[1]],
        (_ROOT / name).read_text(),
    )
    if name in {"consolidation.md", "read_path.md"}:
        text += "\n" + (_ROOT / "content.md").read_text()
    return text


def fragments(text: str, *, role: str, kind: str) -> list[dict]:
    remaining = text.encode("utf-8")
    result = []
    while remaining:
        chunk = remaining[:CONTEXT_FRAGMENT_MAX_BYTES].decode("utf-8", errors="ignore")
        remaining = remaining[len(chunk.encode("utf-8")) :]
        result.append(
            {
                "type": "message",
                "role": role,
                "content": [{"type": "input_text", "text": chunk}],
                "internal_chat_message_metadata_passthrough": {
                    "content_item_kinds": [kind]
                },
            }
        )
    return result


def read_context(root: Path) -> list[dict]:
    try:
        summary = (root / "memory_summary.md").read_text().strip()
    except (OSError, UnicodeError):
        return []
    if not summary:
        return []
    from .workspace import valid_summary

    if not valid_summary(summary):
        return []
    text = render(
        "read_path.md",
        base_path=str(root),
        memory_summary=truncate_text(summary, SUMMARY_TOKEN_LIMIT, tokens=True),
    )
    return fragments(text, role="developer", kind="memories.instructions")


def extraction_input(
    *, rollout_path: str, cwd: str, git_branch: str | None, contents: str
) -> list[dict]:
    text = render(
        "stage_one_input.md",
        rollout_path=rollout_path,
        rollout_cwd=cwd,
        rollout_git_branch=git_branch or "unknown",
        rollout_contents=contents,
    )
    return fragments(text, role="user", kind="memories.extraction_evidence")


def consolidation_prompt(root: Path) -> str:
    return render("consolidation.md", memory_root=str(root))
