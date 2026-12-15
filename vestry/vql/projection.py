"""Select verifiable VQL projections without parsing or rendering answer text.

The caller supplies a resolver for local and externally bound source records.
Equality of displayed numbers is never a field identity.
"""

from collections import defaultdict
from typing import NamedTuple

from vestry.vql.coordinates import field_position, field_reference


class SelectedCell(NamedTuple):
    evidence_id: str | None
    text: str
    reference: str | None


def complete_metric(item) -> bool:
    """Automatic delivery requires observed sources throughout the derivation."""
    scope = item.get("scope", {})
    return (
        scope.get("scope_kind") == "named_metric"
        and scope.get("grounded") is True
        and item.get("availability") == "available"
        and item.get("coverage") == "complete"
        and len(item["rows"]) == 1
        and tuple(item["columns"]) == ("value",)
    )


def _pinned_rows(authored, row_count):
    """Explicit coordinates restrict work to the rows that the caller selected."""
    pinned = set()
    for cells in authored:
        refs = [cell.reference for cell in cells if cell.reference]
        if not refs:
            # An alias can select any occurrence, including a reused result.
            return range(row_count)
        rows = set()
        for ref in refs:
            position = field_position(ref, row_count)
            if position is None:
                return ()
            rows.add(position[0])
        if len(rows) != 1:
            return ()
        pinned.update(rows)
    return pinned


def select_metrics(selected: dict[str, str], roots, resolve):
    """Independent named scalars must belong to exactly one execution."""
    owners = defaultdict(dict)
    for root in roots:
        manifest = root.metadata["vql_result"]
        if (
            manifest.get("scope", {}).get("scope_kind") != "named_metric"
            or len(manifest["rows"]) != 1
            or tuple(manifest["columns"]) != ("value",)
        ):
            continue
        locator = manifest["rows"][0]["cells"].get("value")
        cell = resolve(root, locator)
        if not cell or cell.evidence_id not in selected:
            continue
        ref = selected[cell.evidence_id]
        if ref.startswith("vql://") and ref != field_reference(
            manifest["presentation_id"], 0, "value"
        ):
            continue
        group = owners[root.origin_run_id, root.origin_call_id]
        # A reused field may carry distinct labels in two result projections.
        # A handle alone cannot choose between them.
        group[cell.evidence_id] = None if cell.evidence_id in group else root
    matches = [
        group
        for group in owners.values()
        if all(group.get(key) is not None for key in selected)
    ]
    if len(matches) != 1:
        return None
    return matches[0]


def select_rows(authored: list[list[SelectedCell]], roots, resolve):
    """Require exactly one rectangular projection with distinct rows and columns."""
    if not authored or any(not any(eid for eid, _, _ in row) for row in authored):
        return None
    match = None
    anchors = {eid for row in authored for eid, _, _ in row if eid}
    labels = {text for row in authored for eid, text, _ in row if not eid}
    for root in roots:
        manifest = root.metadata["vql_result"]
        result_id = manifest["presentation_id"]
        source_rows = _pinned_rows(authored, len(manifest["rows"]))
        positions = defaultdict(set)
        row_fields = {}
        for ordinal in source_rows:
            row = manifest["rows"][ordinal]
            fields = defaultdict(set)
            for column, locator in row["cells"].items():
                item = resolve(root, locator)
                if item is None:
                    continue
                if item.evidence_id in anchors:
                    positions[item.evidence_id].add(ordinal)
                    fields[item.evidence_id, None].add(column)
                if item.quantity is None and item.display_value in labels:
                    fields[None, item.display_value].add(column)
            if fields:
                row_fields[ordinal] = fields

        columns = None
        ordinals = []
        for cells in authored:
            candidates = set.intersection(
                *(positions[eid] for eid, _, _ in cells if eid)
            )
            matches = []
            for ordinal in candidates:
                choices = []
                for eid, text, ref in cells:
                    fields = row_fields[ordinal].get(
                        (eid, None) if eid else (None, text), ()
                    )
                    if ref:
                        fields = {
                            col
                            for col in fields
                            if field_reference(result_id, ordinal, col) == ref
                        }
                    choices.append(fields)
                if all(len(choice) == 1 for choice in choices):
                    names = tuple(next(iter(choice)) for choice in choices)
                    if len(set(names)) == len(names) and (
                        columns is None or columns == names
                    ):
                        matches.append((ordinal, names))
            if len(matches) != 1:
                break
            ordinal, columns = matches[0]
            ordinals.append(ordinal)
        else:
            if columns and len(set(ordinals)) == len(ordinals):
                if match is not None:
                    return None
                default_columns = tuple(
                    manifest.get("default_columns") or manifest["columns"]
                )
                if (
                    columns == default_columns
                    and len(ordinals) == len(manifest["rows"])
                    and all(i == ordinal for i, ordinal in enumerate(ordinals))
                ):
                    match = root, None, None
                else:
                    match = root, columns, tuple(ordinals)
    return match
