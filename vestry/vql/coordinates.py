"""Native result addresses: immutable result identity plus RFC6901 coordinates."""

from urllib.parse import quote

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
