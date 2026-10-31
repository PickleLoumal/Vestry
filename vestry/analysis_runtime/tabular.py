"""Physical table metadata from CSV/Parquet readers, without a query database."""

import csv
from collections import Counter
from io import StringIO
from itertools import islice
from pathlib import Path

import clevercsv
import pyarrow as pa
import pyarrow.csv as pcsv
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, JsonValue


class TableProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str
    columns: dict[str, str] = Field(default_factory=dict)
    row_count: int | None = None
    read_options: dict[str, JsonValue] = Field(default_factory=dict)
    error: str | None = None


def describe_table(path: Path, *, filename: str, media_type: str) -> dict | None:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".tsv", ".parquet"} and media_type not in {
        "text/csv",
        "text/tab-separated-values",
        "application/vnd.apache.parquet",
    }:
        return None
    kind = (
        "parquet"
        if suffix == ".parquet" or media_type == "application/vnd.apache.parquet"
        else "csv"
    )
    try:
        if kind == "parquet":
            file = pq.ParquetFile(path)
            profile = TableProfile(
                format=kind,
                columns={field.name: str(field.type) for field in file.schema_arrow},
                row_count=file.metadata.num_rows,
            )
        else:
            options = _csv_options(path)
            with pcsv.open_csv(
                path,
                read_options=pcsv.ReadOptions(**options["read_options"]),
                parse_options=pcsv.ParseOptions(**options["parse_options"]),
                convert_options=pcsv.ConvertOptions(**options["convert_options"]),
            ) as batches:
                profile = TableProfile(
                    format=kind,
                    columns={field.name: str(field.type) for field in batches.schema},
                    row_count=sum(batch.num_rows for batch in batches),
                    read_options=options,
                )
        return profile.model_dump(mode="json", exclude_none=True)
    except (pa.ArrowException, clevercsv.Error, UnicodeError, ValueError) as exc:
        # Reader errors belong to attachment metadata; the original file remains
        # available. Malformed data rows are never skipped to obtain a count.
        return TableProfile(format=kind, error=str(exc)).model_dump(
            mode="json", exclude_none=True
        )


def _csv_options(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        sample = handle.read()
    sniffer = clevercsv.Sniffer()
    dialect = sniffer.sniff(sample)
    if dialect is None:
        raise ValueError("CSV dialect could not be determined")
    rows = list(islice(clevercsv.reader(StringIO(sample), dialect), 100))
    widths = Counter(map(len, rows))
    width = max(widths, key=lambda size: (widths[size], size))
    start = next(index for index, row in enumerate(rows) if len(row) == width)
    # Dialect detection sees complete quoted records, including embedded newlines.
    # The header sample never determines physical value types.
    table_sample = StringIO()
    csv.writer(table_sample).writerows(rows[start:])
    header = sniffer.has_header(table_sample.getvalue())
    names = rows[start] if header else [f"f{index}" for index in range(width)]
    return {
        "read_options": {
            "skip_rows": start,
            "autogenerate_column_names": not header,
            "encoding": "utf-8-sig",
        },
        "parse_options": {
            "delimiter": dialect.delimiter or "\x1f",
            "quote_char": dialect.quotechar or False,
            "escape_char": dialect.escapechar or False,
            "newlines_in_values": True,
        },
        "convert_options": {
            "column_types": dict.fromkeys(names, "string"),
            "strings_can_be_null": False,
        },
    }
