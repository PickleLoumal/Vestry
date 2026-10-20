"""Deterministic parsing and profiling for transaction-like CSV files."""

from __future__ import annotations

import codecs
import csv
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from io import StringIO
from typing import Literal

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024
MAX_ROW_COUNT = 100_000
MAX_SAMPLED_ROWS = 50


class CsvParseErrorCode(str, Enum):
    """Stable error codes for parser callers and API adapters."""

    FILE_TOO_LARGE = "file_too_large"
    TOO_MANY_ROWS = "too_many_rows"
    EMPTY_FILE = "empty_file"
    UNSUPPORTED_ENCODING = "unsupported_encoding"


class CsvColumnKind(str, Enum):
    """Structural value kinds inferred without financial-provider semantics."""

    EMPTY = "empty"
    BOOLEAN = "boolean"
    INTEGER = "integer"
    DECIMAL = "decimal"
    DATE = "date"
    DATETIME = "datetime"
    TEXT = "text"
    MIXED = "mixed"


@dataclass(frozen=True, slots=True)
class CsvKindCount:
    """Observed count for one structural value kind within a column."""

    kind: CsvColumnKind
    count: int


class CsvImportParseError(ValueError):
    """Raised when uploaded bytes cannot satisfy the CSV parsing contract."""

    def __init__(self, code: CsvParseErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class CsvSampleRow:
    """One parsed data row used by the complete and sampled row collections."""

    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CsvColumnProfile:
    """Inferred kind and full-file statistics for one CSV column."""

    index: int
    header: str
    inferred_kind: CsvColumnKind
    non_empty_count: int
    empty_count: int
    distinct_count: int
    sample_values: tuple[str, ...]
    kind_counts: tuple[CsvKindCount, ...]
    minimum: str | None
    maximum: str | None


@dataclass(frozen=True, slots=True)
class CsvProfile:
    """Deterministic structural profile of an uploaded CSV file."""

    filename: str
    encoding: str
    delimiter: str
    header_row_index: int | None
    header_candidates: tuple[int, ...]
    source_prefix_rows: tuple[CsvSampleRow, ...]
    headers: tuple[str, ...]
    row_count: int
    rows: tuple[CsvSampleRow, ...]
    sampled_rows: tuple[CsvSampleRow, ...]
    columns: tuple[CsvColumnProfile, ...]


def _trim_trailing_empty_cells(row: list[str]) -> list[str]:
    end = len(row)
    while end and not row[end - 1].strip():
        end -= 1
    return row[:end]


def _header_candidate_indexes(rows: list[list[str]]) -> tuple[int, ...]:
    candidates: list[tuple[tuple[int, int, int], int]] = []
    for index, row in enumerate(rows[:25]):
        values = [value.strip() for value in row]
        if not values or any(not value for value in values):
            continue
        if len({value.casefold() for value in values}) != len(values):
            continue
        if not all(any(character.isalpha() for character in value) for value in values):
            continue
        minimum_data_width = max(1, len(row) // 2)
        matching_rows = sum(
            1
            for following in rows[index + 1 : index + 11]
            if following and minimum_data_width <= len(following) <= len(row)
        )
        if matching_rows:
            candidates.append(((matching_rows, len(row), -index), index))
    if candidates:
        return tuple(index for _score, index in sorted(candidates, reverse=True))
    non_empty_rows = [
        (index, row)
        for index, row in enumerate(rows)
        if any(value.strip() for value in row)
    ]
    if len(non_empty_rows) == 1:
        index, row = non_empty_rows[0]
        if all(any(character.isalpha() for character in value) for value in row):
            return (index,)
    return ()


def _detect_header_row(rows: list[list[str]]) -> int | None:
    candidates = _header_candidate_indexes(rows)
    return candidates[0] if candidates else None


_INTEGER_PATTERN = re.compile(r"^[+-]?\d+$")
_CURRENCY_SYMBOLS = "$€£¥₹₩₽₫฿₱"
_DATE_FORMATS = (
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%m-%d-%Y",
)


def _as_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    for date_format in _DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date()
        except ValueError:
            continue
    return None


def _as_datetime(value: str) -> datetime | None:
    if "T" not in value and " " not in value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _as_decimal(value: str) -> Decimal | None:
    normalized = value.strip().replace("\u00a0", " ")
    negative = normalized.startswith("(") and normalized.endswith(")")
    if negative:
        normalized = normalized[1:-1].strip()
    normalized = normalized.strip(_CURRENCY_SYMBOLS).replace(" ", "").replace("'", "")
    if not normalized:
        return None
    if "," in normalized and "." in normalized:
        decimal_separator = (
            "," if normalized.rfind(",") > normalized.rfind(".") else "."
        )
        grouping_separator = "." if decimal_separator == "," else ","
        normalized = normalized.replace(grouping_separator, "").replace(
            decimal_separator, "."
        )
    elif "," in normalized:
        parts = normalized.split(",")
        if (len(parts) > 2 and all(len(part) == 3 for part in parts[1:])) or (
            len(parts) == 2 and len(parts[1]) == 3
        ):
            normalized = "".join(parts)
        else:
            normalized = "".join(parts[:-1]) + "." + parts[-1]
    try:
        parsed = Decimal(normalized)
    except InvalidOperation:
        return None
    return -parsed if negative else parsed


def _classify_value(value: str) -> CsvColumnKind:
    normalized = value.strip()
    if not normalized:
        return CsvColumnKind.EMPTY
    if normalized.casefold() in {"true", "false", "yes", "no", "y", "n"}:
        return CsvColumnKind.BOOLEAN
    if _INTEGER_PATTERN.fullmatch(normalized):
        return CsvColumnKind.INTEGER
    if _as_decimal(normalized) is not None:
        return CsvColumnKind.DECIMAL
    if _as_datetime(normalized) is not None:
        return CsvColumnKind.DATETIME
    if _as_date(normalized) is not None:
        return CsvColumnKind.DATE
    return CsvColumnKind.TEXT


def _infer_column_kind(values: list[str]) -> CsvColumnKind:
    kinds = {_classify_value(value) for value in values if value.strip()}
    if not kinds:
        return CsvColumnKind.EMPTY
    if len(kinds) == 1:
        return next(iter(kinds))
    if kinds <= {CsvColumnKind.INTEGER, CsvColumnKind.DECIMAL}:
        return CsvColumnKind.DECIMAL
    if kinds <= {CsvColumnKind.DATE, CsvColumnKind.DATETIME}:
        return CsvColumnKind.DATETIME
    return CsvColumnKind.MIXED


def _column_bounds(
    values: list[str], kind: CsvColumnKind
) -> tuple[str | None, str | None]:
    non_empty = [value.strip() for value in values if value.strip()]
    if kind in {CsvColumnKind.INTEGER, CsvColumnKind.DECIMAL}:
        ordered = sorted(
            (parsed, value)
            for value in non_empty
            if (parsed := _as_decimal(value)) is not None
        )
    elif kind is CsvColumnKind.DATE:
        ordered = sorted(
            (parsed, value)
            for value in non_empty
            if (parsed := _as_date(value)) is not None
        )
    elif kind is CsvColumnKind.DATETIME:
        ordered = sorted(
            (parsed, value)
            for value in non_empty
            if (parsed := _as_datetime(value)) is not None
        )
    else:
        return None, None
    if not ordered:
        return None, None
    return ordered[0][1], ordered[-1][1]


def _profile_columns(
    headers: tuple[str, ...], rows: tuple[CsvSampleRow, ...]
) -> tuple[CsvColumnProfile, ...]:
    profiles: list[CsvColumnProfile] = []
    for index, header in enumerate(headers):
        values = [row.values[index] if index < len(row.values) else "" for row in rows]
        non_empty = [value.strip() for value in values if value.strip()]
        kind_counter = Counter(
            _classify_value(value) for value in values if value.strip()
        )
        kind = _infer_column_kind(values)
        minimum, maximum = _column_bounds(values, kind)
        profiles.append(
            CsvColumnProfile(
                index=index,
                header=header,
                inferred_kind=kind,
                non_empty_count=len(non_empty),
                empty_count=len(values) - len(non_empty),
                distinct_count=len(set(non_empty)),
                sample_values=tuple(dict.fromkeys(non_empty))[:5],
                kind_counts=tuple(
                    CsvKindCount(kind=observed_kind, count=kind_counter[observed_kind])
                    for observed_kind in CsvColumnKind
                    if observed_kind in kind_counter
                ),
                minimum=minimum,
                maximum=maximum,
            )
        )
    return tuple(profiles)


def _sample_rows(rows: tuple[CsvSampleRow, ...]) -> tuple[CsvSampleRow, ...]:
    if len(rows) <= MAX_SAMPLED_ROWS:
        return rows
    last_index = len(rows) - 1
    indexes = (
        sample_index * last_index // (MAX_SAMPLED_ROWS - 1)
        for sample_index in range(MAX_SAMPLED_ROWS)
    )
    return tuple(rows[index] for index in indexes)


def _bomless_utf16_encoding(data: bytes) -> str | None:
    prefix = data[:4096]
    if len(prefix) < 4:
        return None
    even = prefix[0::2]
    odd = prefix[1::2]
    even_zero_ratio = even.count(0) / len(even)
    odd_zero_ratio = odd.count(0) / len(odd)
    if odd_zero_ratio >= 0.3 and even_zero_ratio <= 0.1:
        return "utf-16-le"
    if even_zero_ratio >= 0.3 and odd_zero_ratio <= 0.1:
        return "utf-16-be"
    return None


def parse_csv(
    data: bytes,
    filename: str,
    *,
    header_row_index: int | None | Literal["auto"] = "auto",
) -> CsvProfile:
    """Parse CSV bytes into a structural profile without provider assumptions."""

    if len(data) > MAX_FILE_SIZE_BYTES:
        raise CsvImportParseError(
            CsvParseErrorCode.FILE_TOO_LARGE,
            f"CSV file exceeds the {MAX_FILE_SIZE_BYTES}-byte limit",
        )

    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
        decoder = encoding
    elif data.startswith(codecs.BOM_UTF16_LE):
        encoding = "utf-16-le"
        decoder = "utf-16"
    elif data.startswith(codecs.BOM_UTF16_BE):
        encoding = "utf-16-be"
        decoder = "utf-16"
    else:
        encoding = _bomless_utf16_encoding(data)
        decoder = encoding
        if encoding is None:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                encoding = "gb18030"
                try:
                    text = data.decode(encoding)
                except UnicodeDecodeError as error:
                    raise CsvImportParseError(
                        CsvParseErrorCode.UNSUPPORTED_ENCODING,
                        "CSV file is not valid UTF-8, UTF-16, or GB18030",
                    ) from error
            else:
                encoding = "utf-8"
            decoder = None
    if decoder is not None:
        try:
            text = data.decode(decoder)
        except UnicodeDecodeError as error:
            raise CsvImportParseError(
                CsvParseErrorCode.UNSUPPORTED_ENCODING,
                "CSV file is not valid UTF-8, UTF-16, or GB18030",
            ) from error
    if not text.strip("\ufeff \t\r\n"):
        raise CsvImportParseError(
            CsvParseErrorCode.EMPTY_FILE,
            "CSV file is empty",
        )
    # CleverCSV is a research-backed, MIT-licensed drop-in replacement for
    # csv.Sniffer. Its consistency detector is materially more reliable on
    # bank exports containing preambles, uneven rows, and delimiter-like text.
    import clevercsv

    dialect = clevercsv.Sniffer().sniff(
        text[:65536],
        delimiters=(",", ";", "\t", "|"),
    )
    delimiter = dialect.delimiter if dialect is not None else ","
    quotechar = dialect.quotechar if dialect is not None else ""
    escapechar = dialect.escapechar if dialect is not None else ""
    if not quotechar:
        try:
            standard_dialect = csv.Sniffer().sniff(text[:65536], delimiters=delimiter)
        except csv.Error:
            standard_dialect = None
        if standard_dialect is not None:
            quotechar = standard_dialect.quotechar
            escapechar = standard_dialect.escapechar or escapechar
        elif re.search(r'(?m)(?:^|[,;\t|])\s*"', text):
            quotechar = '"'
    rows = [
        _trim_trailing_empty_cells(row)
        for row in clevercsv.reader(
            StringIO(text),
            delimiter=delimiter,
            quotechar=quotechar,
            escapechar=escapechar,
        )
    ]
    if not rows:
        raise CsvImportParseError(
            CsvParseErrorCode.EMPTY_FILE,
            "CSV file is empty",
        )
    header_candidates = _header_candidate_indexes(rows)
    selected_header_row_index = (
        _detect_header_row(rows) if header_row_index == "auto" else header_row_index
    )
    if isinstance(selected_header_row_index, int) and not (
        0 <= selected_header_row_index < len(rows)
    ):
        raise ValueError("header_row_index is outside the parsed CSV rows")
    if selected_header_row_index is None:
        data_source = rows
        column_count = max(
            len(row) for row in rows if any(value.strip() for value in row)
        )
        headers = tuple(
            f"column_{column_index}" for column_index in range(1, column_count + 1)
        )
    else:
        data_source = rows[selected_header_row_index + 1 :]
        headers = tuple(rows[selected_header_row_index])
    data_rows = tuple(
        CsvSampleRow(tuple(row))
        for row in data_source
        if any(value.strip() for value in row)
    )
    if len(data_rows) > MAX_ROW_COUNT:
        raise CsvImportParseError(
            CsvParseErrorCode.TOO_MANY_ROWS,
            f"CSV file exceeds the {MAX_ROW_COUNT}-row limit",
        )
    return CsvProfile(
        filename=filename,
        encoding=encoding,
        delimiter=delimiter,
        header_row_index=selected_header_row_index,
        header_candidates=header_candidates,
        source_prefix_rows=tuple(CsvSampleRow(tuple(row)) for row in rows[:25]),
        headers=headers,
        row_count=len(data_rows),
        rows=data_rows,
        sampled_rows=_sample_rows(data_rows),
        columns=_profile_columns(headers, data_rows),
    )
