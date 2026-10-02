"""The Codex memories tool wire contracts; no financial-memory taxonomy."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ListArguments(MemoryArguments):
    path: str | None = None
    cursor: str | None = None
    max_results: int | None = Field(default=None, ge=0, json_schema_extra={"minimum": 1})


class ReadArguments(MemoryArguments):
    path: str
    line_offset: int | None = Field(default=None, ge=1)
    max_lines: int | None = Field(default=None, ge=1)


class AnyMatch(MemoryArguments):
    type: Literal["any"] = "any"


class SameLineMatch(MemoryArguments):
    type: Literal["all_on_same_line"]


class LineWindowMatch(MemoryArguments):
    type: Literal["all_within_lines"]
    line_count: int = Field(ge=1)


class SearchArguments(MemoryArguments):
    queries: list[str] = Field(min_length=1)
    match_mode: Annotated[
        AnyMatch | SameLineMatch | LineWindowMatch, Field(discriminator="type")
    ] | None = None
    path: str | None = None
    cursor: str | None = None
    context_lines: int | None = Field(default=None, ge=0)
    case_sensitive: bool | None = None
    normalized: bool | None = None
    max_results: int | None = Field(default=None, ge=0, json_schema_extra={"minimum": 1})


class NoteArguments(MemoryArguments):
    filename: str = Field(
        json_schema_extra={
            "minLength": 24, "maxLength": 128,
            "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,79}\.md$",
        },
    )
    note: str = Field(min_length=1)


class ExtractionOutput(MemoryArguments):
    rollout_summary: str
    rollout_slug: str


# codex-rs/memories/write/src/phase1_output.rs::output_schema(MemoryVersion::V2)
EXTRACTION_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {"rollout_summary": {"type": "string"}, "rollout_slug": {"type": "string"}},
    "required": ["rollout_summary", "rollout_slug"],
    "additionalProperties": False,
}


class MemoryEntry(MemoryArguments):
    path: str
    entry_type: Literal["file", "directory"]


class ListOutput(MemoryArguments):
    path: str | None
    entries: list[MemoryEntry]
    next_cursor: str | None
    truncated: bool


class ReadOutput(MemoryArguments):
    path: str
    start_line_number: int
    content: str
    truncated: bool


class SearchMatch(MemoryArguments):
    path: str
    match_line_number: int
    content_start_line_number: int
    content: str
    matched_queries: list[str]


class SearchOutput(MemoryArguments):
    queries: list[str]
    match_mode: AnyMatch | SameLineMatch | LineWindowMatch
    path: str | None
    matches: list[SearchMatch]
    next_cursor: str | None
    truncated: bool
