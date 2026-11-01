"""Store immutable producer captures once; call proofs retain their coordinates.

This is a storage encoding, not a second query/result protocol. Hydration
reconstructs the exact canonical proof before its existing verification runs.
Portable proof exports remain self-contained.
"""

from pathlib import Path


def split_sources(payload):
    sources = {}
    references = []

    def bundle(value, prefix):
        nodes = []
        for index, node in enumerate(value["sources"]):
            identity = node["capture_id"]
            sources[identity] = node
            references.append({"path": [*prefix, "sources", index], "id": identity})
            nodes.append(None)
        return {**value, "sources": nodes}

    stored = bundle(payload, []) if payload.get("protocol") == "vql/1" else payload
    return stored, sources, references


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
