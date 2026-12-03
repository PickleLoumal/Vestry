"""Store immutable producer captures once; call proofs retain their coordinates.

This is a storage encoding, not a second query/result protocol. Hydration
reconstructs the exact canonical proof before its existing verification runs.
Portable proof exports remain self-contained.
"""

from pathlib import Path


def split_sources(payload):
    """Replace producer records in a VQL proof with their storage coordinates."""
    nodes = payload["sources"]
    sources = {node["capture_id"]: node for node in nodes}
    references = [
        {"path": ["sources", index], "id": node["capture_id"]}
        for index, node in enumerate(nodes)
    ]
    return {**payload, "sources": [None] * len(nodes)}, sources, references


def restore_sources(payload, references, sources):
    """Hydrate a newly decoded proof without copying shared captures."""
    for reference in references:
        path = reference["path"]
        parent = payload
        for part in path[:-1]:
            parent = parent[part]
        parent[path[-1]] = sources[reference["id"]]
    return payload


SOURCE_STORAGE_SCHEMA = (
    (
        Path(__file__).resolve().parents[2]
        / "supabase/migrations/20261016083000_vql_source_captures.sql"
    )
    .read_text()
    .split("-- source-captures:core:start", 1)[1]
    .split("-- source-captures:core:end", 1)[0]
)
