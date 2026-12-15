"""Native result addresses: immutable result identity plus RFC6901 coordinates."""

import re
from urllib.parse import quote, unquote

RESULT_POINTER_PATTERN = (
    r"(?:\#/row_count|\#/rows/(?:0|[1-9][0-9]*)/[A-Za-z0-9_.~%\-]+)?"
)
RESULT_ROOT_PATTERN = r"vql://results/[a-f0-9]{32}"
RESULT_REFERENCE_PATTERN = RESULT_ROOT_PATTERN + RESULT_POINTER_PATTERN


def result_reference(result_id):
    return f"vql://results/{result_id}"


def field_reference(result_id, row, field):
    pointer = quote(field.replace("~", "~0").replace("/", "~1"), safe="~")
    return f"{result_reference(result_id)}#/rows/{row}/{pointer}"


def result_table_cell_id(block_id: str, source_row: int, display_column: int) -> str:
    """Document cell identity retains the selected source row across formatting."""
    return f"{block_id}:cell:{source_row}:{display_column}"


def field_position(reference: str, row_count: int) -> tuple[int, str] | None:
    """Decode only canonical field paths, bounding untrusted ordinals before int()."""
    if not re.fullmatch(RESULT_REFERENCE_PATTERN, reference):
        return None
    root, separator, path = reference.partition("#/rows/")
    if not separator or not row_count:
        return None
    ordinal, _, encoded = path.partition("/")
    maximum = str(row_count - 1)
    if (len(ordinal), ordinal) > (len(maximum), maximum):
        return None
    field = unquote(encoded).replace("~1", "/").replace("~0", "~")
    row = int(ordinal)
    if field_reference(root.rsplit("/", 1)[1], row, field) != reference:
        return None
    return row, field


def result_target(manifest, root_locator: str, reference: str):
    """Resolve an immutable public address into a bound identity or a local path."""
    root = result_reference(manifest["presentation_id"])
    if reference == root + "#/row_count":
        return None, root_locator.rsplit(".", 1)[0] + ".row_count"
    if not reference.startswith(root + "#"):
        return None
    position = field_position(reference, len(manifest["rows"]))
    if position is None:
        return None
    row, field = position
    locator = manifest["rows"][row]["cells"].get(field)
    if locator is None:
        return None
    return manifest.get("evidence_bindings", {}).get(locator), locator


def selected_row_ordinal(block_id: str, cell_id: str, row_count: int) -> int | None:
    """Recover one selected source row without enumerating the whole result."""
    prefix = f"{block_id}:cell:"
    if not cell_id.startswith(prefix) or not cell_id.endswith(":0"):
        return None
    ordinal = cell_id[len(prefix) : -2]
    if (
        not ordinal.isascii()
        or not ordinal.isdecimal()
        or len(ordinal) > len(str(row_count))
    ):
        return None
    row = int(ordinal)
    if row >= row_count or cell_id != result_table_cell_id(block_id, row, 0):
        return None
    return row
