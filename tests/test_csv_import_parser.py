from __future__ import annotations

import codecs

import pytest

from vestry.imports import (
    MAX_FILE_SIZE_BYTES,
    MAX_ROW_COUNT,
    MAX_SAMPLED_ROWS,
    CsvColumnKind,
    CsvImportParseError,
    CsvKindCount,
    CsvParseErrorCode,
    CsvProfile,
    parse_csv,
)


def test_parse_csv_profiles_a_basic_utf8_file() -> None:
    profile = parse_csv(
        b"date,description,amount\n2026-07-01,Coffee,-4.50\n",
        filename="transactions.csv",
    )

    assert isinstance(profile, CsvProfile)
    assert profile.filename == "transactions.csv"
    assert profile.encoding == "utf-8"
    assert profile.delimiter == ","
    assert profile.headers == ("date", "description", "amount")
    assert profile.row_count == 1
    assert profile.sampled_rows[0].values == ("2026-07-01", "Coffee", "-4.50")


def test_parse_csv_detects_delimiter_without_splitting_quoted_values() -> None:
    profile = parse_csv(
        b'Date;Description;Amount\n01/07/2026;"Groceries, weekly";-52.10\n',
        filename="bank-export.csv",
    )

    assert profile.delimiter == ";"
    assert profile.headers == ("Date", "Description", "Amount")
    assert profile.sampled_rows[0].values == (
        "01/07/2026",
        "Groceries, weekly",
        "-52.10",
    )


def test_parse_csv_detects_and_removes_a_utf8_bom() -> None:
    profile = parse_csv(
        codecs.BOM_UTF8 + "日期,描述\n2026-07-01,咖啡\n".encode(),
        filename="utf8-bom.csv",
    )

    assert profile.encoding == "utf-8-sig"
    assert profile.headers == ("日期", "描述")


def test_parse_csv_detects_utf16() -> None:
    profile = parse_csv(
        "日期\t描述\n2026-07-01\t咖啡\n".encode("utf-16"),
        filename="utf16.csv",
    )

    assert profile.encoding == "utf-16-le"
    assert profile.delimiter == "\t"
    assert profile.headers == ("日期", "描述")


def test_parse_csv_detects_gb18030_when_utf8_is_invalid() -> None:
    profile = parse_csv(
        "日期,描述\n2026-07-01,早餐\n".encode("gb18030"),
        filename="gb-export.csv",
    )

    assert profile.encoding == "gb18030"
    assert profile.headers == ("日期", "描述")
    assert profile.sampled_rows[0].values == ("2026-07-01", "早餐")


def test_parse_csv_rejects_files_larger_than_25_megabytes() -> None:
    with pytest.raises(CsvImportParseError) as caught:
        parse_csv(
            b"x" * (MAX_FILE_SIZE_BYTES + 1),
            filename="too-large.csv",
        )

    assert caught.value.code is CsvParseErrorCode.FILE_TOO_LARGE


def test_parse_csv_rejects_more_than_100000_data_rows() -> None:
    data = b"value\n" + b"1\n" * (MAX_ROW_COUNT + 1)

    with pytest.raises(CsvImportParseError) as caught:
        parse_csv(data, filename="too-many-rows.csv")

    assert caught.value.code is CsvParseErrorCode.TOO_MANY_ROWS


def test_parse_csv_detects_a_header_after_export_preamble_rows() -> None:
    profile = parse_csv(
        b"Account statement\n"
        b"Generated,2026-07-11\n"
        b"Date,Description,Amount\n"
        b"2026-07-01,Coffee,-4.50\n"
        b"2026-07-02,Rent,-1200.00\n",
        filename="statement.csv",
    )

    assert profile.header_row_index == 2
    assert profile.headers == ("Date", "Description", "Amount")
    assert profile.row_count == 2
    assert tuple(row.values for row in profile.source_prefix_rows[:3]) == (
        ("Account statement",),
        ("Generated", "2026-07-11"),
        ("Date", "Description", "Amount"),
    )
    assert 2 in profile.header_candidates


def test_parse_csv_accepts_a_validated_header_row_override() -> None:
    profile = parse_csv(
        b"Metadata,Value\nDate,Not the real header\n"
        b"Booked,Description,Amount\n2026-07-01,Coffee,-4.50\n",
        filename="override.csv",
        header_row_index=2,
    )

    assert profile.header_row_index == 2
    assert profile.headers == ("Booked", "Description", "Amount")
    assert tuple(row.values for row in profile.rows) == (
        ("2026-07-01", "Coffee", "-4.50"),
    )


def test_parse_csv_infers_column_kinds_and_full_file_statistics() -> None:
    profile = parse_csv(
        b"Date,Description,Amount\n"
        b"2026-07-01,Coffee,-4.50\n"
        b"2026-07-02,Coffee,10.00\n"
        b",Cab,\n",
        filename="typed.csv",
    )

    date_column, description_column, amount_column = profile.columns
    assert date_column.inferred_kind is CsvColumnKind.DATE
    assert date_column.non_empty_count == 2
    assert date_column.empty_count == 1
    assert date_column.distinct_count == 2
    assert date_column.minimum == "2026-07-01"
    assert date_column.maximum == "2026-07-02"

    assert description_column.inferred_kind is CsvColumnKind.TEXT
    assert description_column.distinct_count == 2
    assert description_column.sample_values == ("Coffee", "Cab")

    assert amount_column.inferred_kind is CsvColumnKind.DECIMAL
    assert amount_column.non_empty_count == 2
    assert amount_column.empty_count == 1
    assert amount_column.minimum == "-4.50"
    assert amount_column.maximum == "10.00"


def test_parse_csv_reports_mixed_value_kind_counts() -> None:
    profile = parse_csv(
        b"Count,Enabled,Timestamp,Blank,Mixed\n"
        b"1,yes,2026-07-01T08:30:00,,2\n"
        b"2,no,2026-07-02 09:45:00,,unknown\n",
        filename="mixed.csv",
    )

    count, enabled, timestamp, blank, mixed = profile.columns
    assert count.inferred_kind is CsvColumnKind.INTEGER
    assert enabled.inferred_kind is CsvColumnKind.BOOLEAN
    assert timestamp.inferred_kind is CsvColumnKind.DATETIME
    assert blank.inferred_kind is CsvColumnKind.EMPTY
    assert mixed.inferred_kind is CsvColumnKind.MIXED
    assert mixed.kind_counts == (
        CsvKindCount(kind=CsvColumnKind.INTEGER, count=1),
        CsvKindCount(kind=CsvColumnKind.TEXT, count=1),
    )


def test_parse_csv_samples_across_the_file_while_profiling_every_row() -> None:
    values = range(MAX_SAMPLED_ROWS * 2 + 1)
    profile = parse_csv(
        ("Value\n" + "".join(f"{value}\n" for value in values)).encode(),
        filename="many.csv",
    )

    assert profile.row_count == MAX_SAMPLED_ROWS * 2 + 1
    assert len(profile.sampled_rows) == MAX_SAMPLED_ROWS
    assert profile.sampled_rows[0].values == ("0",)
    assert profile.sampled_rows[-1].values == (str(MAX_SAMPLED_ROWS * 2),)
    assert profile.columns[0].non_empty_count == MAX_SAMPLED_ROWS * 2 + 1


def test_parse_csv_exposes_every_data_row_for_downstream_staging() -> None:
    profile = parse_csv(
        b"Date,Amount\n2026-07-01,-4.50\n2026-07-02,10.00\n",
        filename="stage.csv",
    )

    assert tuple(row.values for row in profile.rows) == (
        ("2026-07-01", "-4.50"),
        ("2026-07-02", "10.00"),
    )


def test_parse_csv_rejects_an_empty_file_with_a_stable_error_code() -> None:
    with pytest.raises(CsvImportParseError) as caught:
        parse_csv(b"", filename="empty.csv")

    assert caught.value.code is CsvParseErrorCode.EMPTY_FILE


def test_parse_csv_rejects_bytes_outside_supported_encodings() -> None:
    with pytest.raises(CsvImportParseError) as caught:
        parse_csv(b"\xff\xff\xff", filename="unknown.csv")

    assert caught.value.code is CsvParseErrorCode.UNSUPPORTED_ENCODING


def test_parse_csv_ignores_blank_records_around_real_rows() -> None:
    profile = parse_csv(
        b"\nDate,Amount\n\n2026-07-01,-4.50\n,\n2026-07-02,10.00\n\n",
        filename="spaced.csv",
    )

    assert profile.header_row_index == 1
    assert profile.row_count == 2
    assert tuple(row.values for row in profile.rows) == (
        ("2026-07-01", "-4.50"),
        ("2026-07-02", "10.00"),
    )


@pytest.mark.parametrize(
    ("codec", "expected_encoding"),
    (("utf-16-le", "utf-16-le"), ("utf-16-be", "utf-16-be")),
)
def test_parse_csv_detects_utf16_without_a_bom(
    codec: str, expected_encoding: str
) -> None:
    profile = parse_csv(
        "Date\tAmount\n2026-07-01\t-4.50\n".encode(codec),
        filename="utf16-no-bom.csv",
    )

    assert profile.encoding == expected_encoding
    assert profile.delimiter == "\t"
    assert profile.headers == ("Date", "Amount")


def test_parse_csv_preserves_the_first_record_when_no_header_exists() -> None:
    profile = parse_csv(
        b"2026-07-01,Coffee,-4.50\n2026-07-02,Rent,-1200.00\n",
        filename="headerless.csv",
    )

    assert profile.header_row_index is None
    assert profile.headers == ("column_1", "column_2", "column_3")
    assert profile.row_count == 2
    assert profile.rows[0].values == ("2026-07-01", "Coffee", "-4.50")


def test_parse_csv_infers_formatted_financial_numbers_without_rewriting_them() -> None:
    profile = parse_csv(
        b'Amount\n"$1,234.50"\n"(52.10)"\n',
        filename="formatted-amounts.csv",
    )

    amount = profile.columns[0]
    assert amount.inferred_kind is CsvColumnKind.DECIMAL
    assert amount.minimum == "(52.10)"
    assert amount.maximum == "$1,234.50"
    assert tuple(row.values for row in profile.rows) == (
        ("$1,234.50",),
        ("(52.10)",),
    )
