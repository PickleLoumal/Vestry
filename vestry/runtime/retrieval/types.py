"""Typed context-retrieval requests, results, and provenance mappings."""

from __future__ import annotations

from collections.abc import ItemsView, Iterable, KeysView, ValuesView
from typing import Annotated

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    RootModel,
    StringConstraints,
    field_validator,
)

from vestry.runtime import ProvenanceLocator, ProvenanceRecord
from vestry.runtime.contracts import ProvenanceSourceKind, RetrievalSourceKind

RETRIEVAL_MODEL_CONFIG = ConfigDict(
    strict=True,
    frozen=True,
    extra="forbid",
    str_strip_whitespace=True,
)


def _coerce_tuple(value: object) -> object:
    if isinstance(value, list):
        return tuple(value)
    return value


StringTuple = Annotated[tuple[str, ...], BeforeValidator(_coerce_tuple)]
PreservedText = Annotated[str, StringConstraints(strip_whitespace=False)]


class RetrievalModel(BaseModel):
    model_config = RETRIEVAL_MODEL_CONFIG


class RetrievalQuery(RetrievalModel):
    text: str = Field(min_length=1)
    session_id: str | None = None
    user_id: str | None = None

    @field_validator("session_id", "user_id", mode="before")
    @classmethod
    def _normalize_optional_id(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value


class EnabledRetrievalSources(RetrievalModel):
    memory: bool = True
    knowledge: bool = True
    success_cases: bool = True
    domain_knowledge: bool = False


class MemoryRetrievalConfig(RetrievalModel):
    session_limit: int = Field(default=5, ge=0)
    similar_limit: int = Field(default=3, ge=0)
    similarity_threshold: float = Field(default=0.5, ge=0.0, le=1.0)


class KnowledgeRetrievalConfig(RetrievalModel):
    k: int = Field(default=4, ge=0)
    category: str | None = None
    source: str | None = None
    tags: StringTuple = Field(default_factory=tuple)

    @field_validator("category", "source", mode="before")
    @classmethod
    def _normalize_optional_strings(cls, value: object) -> object:
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @field_validator("tags", mode="after")
    @classmethod
    def _drop_blank_tags(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(tag for tag in value if tag)


class RagRetrievalConfig(RetrievalModel):
    n_results: int = Field(default=3, ge=0)
    filter_dict: dict[str, JsonValue] = Field(default_factory=dict)


class RetrievalRequest(RetrievalModel):
    query: RetrievalQuery
    enabled_sources: EnabledRetrievalSources = Field(
        default_factory=EnabledRetrievalSources
    )
    memory: MemoryRetrievalConfig = Field(default_factory=MemoryRetrievalConfig)
    knowledge: KnowledgeRetrievalConfig = Field(
        default_factory=KnowledgeRetrievalConfig
    )
    success_cases: RagRetrievalConfig = Field(default_factory=RagRetrievalConfig)
    domain_knowledge: RagRetrievalConfig = Field(default_factory=RagRetrievalConfig)
    max_selected_items: int = Field(default=12, ge=0)


class RetrievedItem(RetrievalModel):
    item_id: str = Field(min_length=1)
    source: RetrievalSourceKind
    item_kind: str = Field(min_length=1)
    title: str = Field(min_length=1)
    snippet: str | None = None
    content: PreservedText | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance: ProvenanceRecord
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


RetrievedItemTuple = Annotated[
    tuple[RetrievedItem, ...], BeforeValidator(_coerce_tuple)
]


class SourceRetrievalResult(RetrievalModel):
    source: RetrievalSourceKind
    query: str = Field(min_length=1)
    items: RetrievedItemTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)


SourceRetrievalResultTuple = Annotated[
    tuple[SourceRetrievalResult, ...],
    BeforeValidator(_coerce_tuple),
]


class SelectedContextItem(RetrievalModel):
    item_id: str = Field(min_length=1)
    source: RetrievalSourceKind
    item_kind: str = Field(min_length=1)
    title: str = Field(min_length=1)
    snippet: str | None = None
    content: PreservedText | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    provenance_id: str = Field(min_length=1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


SelectedContextItemTuple = Annotated[
    tuple[SelectedContextItem, ...],
    BeforeValidator(_coerce_tuple),
]


class ProvenanceMappingEntry(RetrievalModel):
    provenance_id: str = Field(min_length=1)
    source: RetrievalSourceKind
    item_id: str = Field(min_length=1)
    item_kind: str = Field(min_length=1)
    source_kind: ProvenanceSourceKind
    title: str = Field(min_length=1)
    locator: ProvenanceLocator | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class ProvenanceMap(RootModel[dict[str, ProvenanceMappingEntry]]):
    model_config = ConfigDict(strict=True, frozen=True)

    def __getitem__(self, key: str) -> ProvenanceMappingEntry:
        return self.root[key]

    def __iter__(self):
        return iter(self.root)

    def __len__(self) -> int:
        return len(self.root)

    def keys(self) -> KeysView[str]:
        return self.root.keys()

    def items(self) -> ItemsView[str, ProvenanceMappingEntry]:
        return self.root.items()

    def values(self) -> ValuesView[ProvenanceMappingEntry]:
        return self.root.values()

    @classmethod
    def from_entries(
        cls,
        entries: Iterable[ProvenanceMappingEntry],
    ) -> ProvenanceMap:
        mapped: dict[str, ProvenanceMappingEntry] = {}
        for entry in entries:
            if entry.provenance_id in mapped:
                raise ValueError(
                    "Duplicate provenance_id detected while building "
                    "retrieval provenance map: "
                    f"{entry.provenance_id}"
                )
            mapped[entry.provenance_id] = entry
        return cls(mapped)


class SelectedContext(RetrievalModel):
    query: str = Field(min_length=1)
    sources: StringTuple = Field(default_factory=tuple)
    items: SelectedContextItemTuple = Field(default_factory=tuple)
    source_counts: dict[str, int] = Field(default_factory=dict)
    provenance_map: ProvenanceMap = Field(default_factory=lambda: ProvenanceMap({}))


class SourceRetrievalSummary(RetrievalModel):
    source: RetrievalSourceKind
    query: str = Field(min_length=1)
    item_count: int = Field(default=0, ge=0)
    item_ids: StringTuple = Field(default_factory=tuple)
    duration_ms: int | None = Field(default=None, ge=0)


SourceRetrievalSummaryTuple = Annotated[
    tuple[SourceRetrievalSummary, ...],
    BeforeValidator(_coerce_tuple),
]


class RetrievalState(RetrievalModel):
    selected_context: SelectedContext
    source_results: SourceRetrievalSummaryTuple = Field(default_factory=tuple)
    retrieved_item_count: int = Field(default=0, ge=0)
    selected_item_count: int = Field(default=0, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)


class RetrievalServiceResult(RetrievalModel):
    request: RetrievalRequest
    source_results: SourceRetrievalResultTuple = Field(default_factory=tuple)
    selected_context: SelectedContext
    duration_ms: int | None = Field(default=None, ge=0)


__all__ = [
    "EnabledRetrievalSources",
    "KnowledgeRetrievalConfig",
    "MemoryRetrievalConfig",
    "ProvenanceMap",
    "ProvenanceMappingEntry",
    "RagRetrievalConfig",
    "RetrievalQuery",
    "RetrievalRequest",
    "RetrievalServiceResult",
    "RetrievalState",
    "RetrievedItem",
    "SelectedContext",
    "SelectedContextItem",
    "SourceRetrievalResult",
    "SourceRetrievalSummary",
]
