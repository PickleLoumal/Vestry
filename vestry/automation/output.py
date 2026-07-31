"""Deterministic Automation result projection from a verified answer document."""

from __future__ import annotations

import re

from vestry.attribution.contracts import AnswerDocument, HeadingBlock, ParagraphBlock
from vestry.automation.models import AutomationRunResult

_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_BLOCK_PREFIX_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|>\s*)")
_MARKDOWN_PREFIX_RE = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*)+")
_SENTENCE_END_RE = re.compile(r"(?<=[\u3002\uff01\uff1f.!?])\s+")
_WHITESPACE_RE = re.compile(r"\s+")
_TITLE_MAX_LENGTH = 120
_SUMMARY_MAX_LENGTH = 2_000


def build_automation_run_result(document: AnswerDocument) -> AutomationRunResult:
    """Project only text already present in the verifier-approved document."""

    full_text = document.plain_text.strip()
    structured_lead = _extract_structured_lead(document)
    summary = (
        structured_lead[1]
        if structured_lead is not None
        else _extract_summary(full_text)
    )
    return AutomationRunResult(
        title=(
            structured_lead[0]
            if structured_lead is not None
            else _extract_title(full_text, summary=summary)
        ),
        summary=summary,
        full_text=full_text,
        document_id=document.document_id,
        document_digest=document.digest,
    )


def _extract_structured_lead(document: AnswerDocument) -> tuple[str, str] | None:
    if (
        len(document.blocks) < 2
        or not isinstance(document.blocks[0], HeadingBlock)
        or not isinstance(document.blocks[1], ParagraphBlock)
    ):
        return None

    paragraphs = [
        part.strip()
        for part in re.split(r"\n\s*\n", document.plain_text)
        if part.strip()
    ]
    if len(paragraphs) < 2:
        return None

    title = _normalize_title(paragraphs[0])
    summary = _normalize_summary(paragraphs[1])
    if not title or not summary:
        return None
    return title, summary


def _extract_title(full_text: str, *, summary: str) -> str:
    for line in full_text.splitlines():
        match = _MARKDOWN_HEADING_RE.match(line)
        if match:
            title = _normalize_title(match.group(1))
            if title:
                return title

    first_sentence = _SENTENCE_END_RE.split(summary, maxsplit=1)[0]
    title = _normalize_title(first_sentence)
    return title or "Automation result"


def _extract_summary(full_text: str) -> str:
    paragraphs = re.split(r"\n\s*\n", full_text)
    for paragraph in paragraphs:
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines or any(
            line.startswith(("```", "~~~")) or "|" in line for line in lines
        ):
            continue
        prose_lines = [
            line
            for line in lines
            if not _MARKDOWN_HEADING_RE.match(line) and not _BLOCK_PREFIX_RE.match(line)
        ]
        summary = _normalize_summary(" ".join(prose_lines))
        if summary:
            return summary

    for line in full_text.splitlines():
        if not line.strip() or _MARKDOWN_HEADING_RE.match(line):
            continue
        summary = _normalize_summary(line)
        if summary:
            return summary
    return "Automation completed."


def _normalize_title(value: object) -> str:
    if not isinstance(value, str):
        return ""
    title = _MARKDOWN_PREFIX_RE.sub("", value.strip())
    title = title.replace("**", "").replace("__", "").replace("`", "")
    title = _WHITESPACE_RE.sub(" ", title)
    title = title.strip(
        " \t\r\n\"'\u201c\u201d\u2018\u2019\u300c\u300d\u300e\u300f\uff08\uff09()[]{}"
    )
    return title[:_TITLE_MAX_LENGTH].strip()


def _normalize_summary(value: object) -> str:
    if not isinstance(value, str):
        return ""
    summary = _MARKDOWN_PREFIX_RE.sub("", value.strip())
    summary = summary.replace("**", "").replace("__", "").replace("`", "")
    summary = _WHITESPACE_RE.sub(" ", summary).strip()
    summary = summary[:_SUMMARY_MAX_LENGTH].rstrip()
    if not summary:
        return ""
    if "\n" in summary or _BLOCK_PREFIX_RE.match(summary):
        return ""
    return summary


__all__ = [
    "build_automation_run_result",
]
