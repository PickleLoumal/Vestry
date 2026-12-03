"""Published memory pages and original conversations selected by the answer."""

from pydantic import BaseModel, ConfigDict, Field

from vestry.attribution.contracts import AttributionGraphSnapshot


class MemoryCitationEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    line_start: int
    line_end: int
    note: str
    evidence_id: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class MemoryCitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    entries: list[MemoryCitationEntry]
    rollout_ids: list[str]


def cited_memories(graph: AttributionGraphSnapshot) -> MemoryCitation | None:
    """Publish only passages bound to a citation in the delivered answer."""
    cited_edges = {edge for group in graph.citation_groups for edge in group.edge_ids}
    if not cited_edges:
        return None
    ids = dict.fromkeys(
        binding.evidence_id
        for edge in graph.edges
        if edge.edge_id in cited_edges
        for binding in edge.bindings
    )
    memories = {
        item.evidence_id: item
        for item in graph.evidence
        if item.evidence_id in ids
        and item.source_authority == "historical_profile"
        and item.tool_name in {"memories_read", "memories_save_page", "memories_search"}
        and "end_line_number" in item.metadata
    }
    entries = []
    sessions = {}
    for evidence_id in ids:
        if (item := memories.get(evidence_id)) is None:
            continue
        data = item.metadata
        entries.append(
            MemoryCitationEntry(
                path=data["path"],
                line_start=data["start_line_number"],
                line_end=data["end_line_number"],
                note=item.label,
                evidence_id=item.evidence_id,
            )
        )
        sessions.update(dict.fromkeys(data["rollout_ids"]))
    return (
        MemoryCitation(entries=entries, rollout_ids=list(sessions)) if entries else None
    )
