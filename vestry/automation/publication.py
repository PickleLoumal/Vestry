"""Typed authoring and verified publication metadata for Automations."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
)

_BLOCK_PREFIX_RE = re.compile(r"^(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>|```|~~~)")

AUTOMATION_FINALIZE_TOOL_NAME = "automation_finalize"
AUTOMATION_PUBLICATION_TITLE_MAX_CHARS = 120
AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS = 400
AUTOMATION_PUBLICATION_TITLE_DESCRIPTION = (
    "A concise plain-text news headline stating this run's most consequential "
    "user-facing conclusion. Report the finding, not the Automation's activity "
    "or completion status. Keep the subject and time scope explicit when needed; "
    "do not use Markdown, field labels, clickbait, internal tool names, or present "
    "advice or a forecast as established fact. Use model evidence references for "
    "producer-backed quantities; when no verified quantity supports the conclusion, "
    "write a qualitative headline."
)
AUTOMATION_PUBLICATION_SUMMARY_DESCRIPTION = (
    "One plain-text sentence that explains why the headline matters using the "
    "most important supported context, consequence, or next consideration. Keep "
    "the same subject, conclusion, and time scope as the headline; add information "
    "instead of repeating it. Do not narrate the report process, Automation status, "
    "or internal tools. Use model evidence references for producer-backed quantities."
)
AUTOMATION_FINALIZATION_BODY_DESCRIPTION = (
    "The complete standalone user-facing deliverable in Markdown. Include every "
    "requested section, table, conclusion, and action; do not submit a draft, "
    "outline, progress update, or condensed recap. Use model evidence references "
    "for producer-backed quantities. This exact field becomes the final answer, so "
    "do not repeat it after the tool call."
)
AUTOMATION_FINALIZE_TOOL_DESCRIPTION = (
    "Required final submission for model-authored Automation attempts that do not "
    "declare a terminal result tool. Call it exactly once, "
    "after all research, calculations, tool calls, and evidence checks are complete, "
    "as the only and final tool call. Atomically submit the complete standalone "
    "deliverable, its independent Overview news headline and quick summary, and "
    "concise memory bullets. The headline and summary are not extracted from the "
    "answer body. The submitted body is published as the final answer; do not emit "
    "another answer after the call."
)
AUTOMATION_PUBLICATION_SYSTEM_PROMPT = "\n".join(
    (
        "## Automation publication protocol",
        "",
        (
            "To publish the final answer, you MUST call `automation_finalize` exactly "
            "once. Do so only after all research, calculations, other tool calls, "
            "and evidence checks are complete. It must be the only tool call in "
            "that provider turn and the final tool call of the attempt. After it "
            "succeeds, the runtime publishes its `body_markdown` verbatim as the "
            "answer; emit no further text and call no more tools."
        ),
        "",
        (
            "Submit one atomic finalization payload:"
        ),
        "",
        f"- `body_markdown`: {AUTOMATION_FINALIZATION_BODY_DESCRIPTION}",
        f"- `title`: {AUTOMATION_PUBLICATION_TITLE_DESCRIPTION}",
        f"- `summary`: {AUTOMATION_PUBLICATION_SUMMARY_DESCRIPTION}",
        "",
        (
            "Submit concise memory bullets describing what this attempt did, "
            "validated, changed, and should remember. The publication fields are "
            "independent metadata, so do not add an H1 or standfirst to "
            "`body_markdown` merely to populate them; include those only when the "
            "requested deliverable itself needs them. Do not present any part of "
            "the deliverable before `automation_finalize`."
        ),
    )
)


class AutomationFinalizationDraft(BaseModel):
    """One model-authored Automation result before attribution verification."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
    )

    title: str = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
    )
    summary: str = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    )
    body_markdown: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_fields(self) -> AutomationFinalizationDraft:
        for field_name, value in (("title", self.title), ("summary", self.summary)):
            if "\n" in value or "\r" in value:
                raise ValueError(f"publication {field_name} must be one paragraph")
            if _BLOCK_PREFIX_RE.match(value):
                raise ValueError(
                    f"publication {field_name} must be plain attributable text"
                )
        if not self.body_markdown.strip():
            raise ValueError("Automation body_markdown must not be blank")
        return self


class AutomationFinalizationReceipt(BaseModel):
    """Durable result of the one terminal Automation finalization call."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
    )

    schema_version: Literal[1] = 1
    summary: Literal["Finalized this Automation report and memory update."]
    automation_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    memory_status: Literal["staged"]
    finalization: AutomationFinalizationDraft


class AutomationPublication(BaseModel):
    """Guardian-processed card metadata stored with an Automation answer."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        str_strip_whitespace=True,
    )

    schema_version: Literal[2] = 2
    title: str = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
    )
    summary: str = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    )
    title_document: AnswerDocument
    title_attribution: AttributionGraphSnapshot
    summary_document: AnswerDocument
    summary_attribution: AttributionGraphSnapshot
    verification_status: Literal["passed", "flagged"]

    @classmethod
    def from_attributed_fields(
        cls,
        *,
        title: AttributedAnswer,
        summary: AttributedAnswer,
        verification_status: Literal["passed", "flagged"],
    ) -> AutomationPublication:
        return cls(
            title=title.document.plain_text,
            summary=summary.document.plain_text,
            title_document=title.document,
            title_attribution=title.attribution,
            summary_document=summary.document,
            summary_attribution=summary.attribution,
            verification_status=verification_status,
        )

    @model_validator(mode="after")
    def validate_attributed_publication(self) -> AutomationPublication:
        for field_name, value in (("title", self.title), ("summary", self.summary)):
            if "\n" in value or "\r" in value:
                raise ValueError(f"publication {field_name} must be one paragraph")
            if _BLOCK_PREFIX_RE.match(value):
                raise ValueError(
                    f"publication {field_name} must be plain attributable text"
                )
        AttributedAnswer(
            document=self.title_document,
            attribution=self.title_attribution,
        )
        AttributedAnswer(
            document=self.summary_document,
            attribution=self.summary_attribution,
        )
        if self.title_document.plain_text != self.title:
            raise ValueError("publication title must match its attributed document")
        if self.summary_document.plain_text != self.summary:
            raise ValueError("publication summary must match its attributed document")
        if self.title_attribution.run_id != self.summary_attribution.run_id:
            raise ValueError("publication title and summary must belong to one run")
        if self.title_attribution.session_id != self.summary_attribution.session_id:
            raise ValueError("publication title and summary must belong to one session")
        return self


__all__ = [
    "AUTOMATION_FINALIZATION_BODY_DESCRIPTION",
    "AUTOMATION_FINALIZE_TOOL_DESCRIPTION",
    "AUTOMATION_FINALIZE_TOOL_NAME",
    "AUTOMATION_PUBLICATION_SUMMARY_DESCRIPTION",
    "AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS",
    "AUTOMATION_PUBLICATION_SYSTEM_PROMPT",
    "AUTOMATION_PUBLICATION_TITLE_DESCRIPTION",
    "AUTOMATION_PUBLICATION_TITLE_MAX_CHARS",
    "AutomationFinalizationDraft",
    "AutomationFinalizationReceipt",
    "AutomationPublication",
]
