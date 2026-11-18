"""V2 extraction evidence selection, ported from memories/write/rollout_input.rs."""

import copy
import json
import re

from .config import DEFAULT_ROLLOUT_TOKEN_LIMIT
from .text import truncate_text

_OMITTED = "[... response items omitted ...]\n"
_RESERVE = 96
_LABELS = ("human user", "assistant final", "other agent", "assistant commentary", "harness context", "tool")
_PERSISTED = frozenset({
    "message", "agent_message", "local_shell_call", "function_call", "tool_search_call",
    "function_call_output", "tool_search_output", "custom_tool_call",
    "custom_tool_call_output", "web_search_call",
})
_REDACTIONS = (
    (re.compile(r"(?i:\bBearer)[ \t]+[A-Za-z0-9._~+/-]{16,}=*"), "Bearer [REDACTED_SECRET]"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "[REDACTED_SECRET]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_SECRET]"),
    # Extraction serializes records first, so quoted keys/values may carry
    # multiple JSON escape layers. Preserve those delimiters when redacting.
    (
        re.compile(
            r'''(?i)\b(api[_-]?key|token|secret|password)\b'''
            r'''((?:\\*["'])?\s*[:=]\s*)(\\*["']?)[^\s"']{8,}?(?=\\*["']|\s|$)'''
        ),
        r"\1\2\3[REDACTED_SECRET]",
    ),
)


def redact_secrets(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def token_limit(prompt_capacity: int | None) -> int:
    if prompt_capacity is None:
        return DEFAULT_ROLLOUT_TOKEN_LIMIT
    if prompt_capacity <= 0:
        raise ValueError("Memory output allowance exhausts the model context window")
    return max(1, prompt_capacity * 70 // 100)


def _marked(text: str, start: str, end: str) -> bool:
    # These markers are ASCII; lower(), rather than casefold(), preserves that contract.
    text = text.strip()
    return text[:len(start)].lower() == start.lower() and text[-len(end):].lower() == end.lower()


def sanitize(item: dict) -> dict | None:
    if item.get("type") not in _PERSISTED:
        return None
    item = copy.deepcopy(item)
    if item["type"] != "message":
        return item
    if item.get("role") == "developer":
        return None
    if item.get("role") == "user":
        item["content"] = [part for part in item["content"] if not (
            part.get("type") == "input_text" and (
                _marked(part["text"], "# AGENTS.md instructions", "</INSTRUCTIONS>")
                or _marked(part["text"], "<skill>", "</skill>")
            )
        )]
        if not item["content"]:
            return None
    return item


def _output_text(output: object) -> str | None:
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        parts = [part.get("text", "") for part in output
                 if isinstance(part, dict) and part.get("type") in {"input_text", "output_text"}]
        return "".join(parts) if parts else None
    return None


def _human_reply(output: object) -> bool:
    try:
        reply = json.loads(_output_text(output) or "")
    except (ValueError, TypeError):
        return False
    answers = reply.get("answers") if isinstance(reply, dict) else None
    return isinstance(answers, dict) and any(
        isinstance(value, dict) and isinstance(value.get("answers"), list)
        and any(isinstance(text, str) and text.strip() for text in value["answers"])
        for value in answers.values()
    )


def _inter_agent_message(text: str) -> bool:
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return False
    return isinstance(value, dict) and all(
        isinstance(value.get(key), kind)
        for key, kind in (("author", str), ("recipient", str),
                          ("content", str), ("trigger_turn", bool))
    )


def _tier(item: dict, question: str | None) -> int:
    if item["type"] == "function_call_output" and question is not None:
        return 0
    if item["type"] == "agent_message":
        return 2
    if item["type"] != "message":
        return 5
    kinds = (item.get("internal_chat_message_metadata_passthrough") or {}).get("content_item_kinds") or []
    texts = [part["text"].lstrip() for part in item["content"]
             if part.get("type") in {"input_text", "output_text"}]
    for text in texts:
        lines = text.splitlines()
        if _inter_agent_message(text) or text.startswith("<subagent_notification>") or (
            len(lines) >= 4 and lines[0].startswith("Message Type:")
            and lines[1].startswith("Task name:") and lines[2].startswith("Sender:")
            and lines[3] == "Payload:"
        ):
            return 2
    if any(kind.startswith("multi_agent.") for kind in kinds):
        return 2
    if item.get("role") == "user":
        if (kinds and all(not kind.startswith("user.") for kind in kinds)) or any(
            _marked(text, "<environment_context>", "</environment_context>") for text in texts
        ):
            return 4
        return 0
    return 3 if item.get("phase") == "commentary" else 1


def serialize_tiered_input(items: list[dict], token_budget: int) -> str:
    rows, questions = [], {}
    for source in items:
        item = sanitize(source)
        if item is None:
            continue
        if item["type"] == "message":
            item["content"] = [
                {
                    "type": "input_text",
                    "text": "[audio omitted]"
                    if part["type"] == "input_audio"
                    else "[image omitted]",
                }
                if part.get("type") in {"input_image", "input_image_ref", "input_audio"}
                else part
                for part in item["content"]
            ]
        question = None
        if item["type"] == "function_call" and item.get("name") == "request_user_input" and item.get("namespace") in {None, "functions"}:
            questions[item["call_id"]] = item["arguments"]
        elif item["type"] == "function_call_output" and item.get("call_id") in questions and _human_reply(item.get("output")):
            question = questions.pop(item["call_id"])
        tier = _tier(item, question)
        text = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        text = redact_secrets(f"Assistant question: {question}\nHuman reply: {text}" if question is not None else text)
        if tier == 5 and item["type"] in {"function_call_output", "custom_tool_call_output", "tool_search_output"}:
            text = truncate_text(text, 8000 - _RESERVE)
        rows.append((tier, f"[{_LABELS[tier]}]\n{truncate_text(text, 10000 - _RESERVE)}\n"))
    remaining = max(0, token_budget * 4 - len(_OMITTED))
    selected = [None] * len(rows)
    for tier in range(6):
        for index in reversed(range(len(rows))):
            row_tier, text = rows[index]
            if row_tier != tier or remaining <= len(_OMITTED) + _RESERVE:
                continue
            budget = remaining - len(_OMITTED)
            if len(text.encode()) > budget:
                text = truncate_text(text, budget - _RESERVE)
            remaining = max(0, remaining - len(text.encode()) - len(_OMITTED))
            selected[index] = text
    rendered, gap = [], False
    for text in selected:
        if text is not None:
            rendered.append(text)
            gap = False
        elif not gap:
            rendered.append(_OMITTED)
            gap = True
    text = "".join(rendered)
    return text if len(text.encode()) <= token_budget * 4 else ""
