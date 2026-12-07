"""Read workbook cells from immutable uploads; preserve formulas and cached values."""

import hashlib
from datetime import date, datetime, time
from io import BytesIO
from pathlib import Path
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter, range_boundaries
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class SpreadsheetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1)
    action: Literal["inspect", "read", "search"] = "inspect"
    sheet: str | None = None
    range: str = "A1:L30"
    query: str | None = Field(default=None, min_length=1)
    max_matches: int = Field(default=50, ge=1, le=500)

    @model_validator(mode="after")
    def selection(self):
        if self.action != "inspect" and not self.sheet:
            raise ValueError("read/search require an exact sheet name from inspect")
        if self.action == "search" and not self.query:
            raise ValueError("search requires query")
        bounds = range_boundaries(self.range)
        if any(value is None for value in bounds):
            raise ValueError("Use a bounded cell range, for example A1:L30")
        left, top, right, bottom = bounds
        if not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576):
            raise ValueError("Invalid worksheet range")
        if (right - left + 1) * (bottom - top + 1) > 10000:
            raise ValueError(
                "Read at most 10000 cells per call; continue with the next range"
            )
        return self


class SpreadsheetCell(BaseModel):
    sheet: str
    address: str
    value: JsonValue = None
    formula: str | None = None
    number_format: str
    datatype: str
    value_origin: Literal["stored", "formula_cache", "missing_formula_cache"]


class SpreadsheetResult(BaseModel):
    source_id: str
    source_sha256: str
    byte_length: int
    name: str
    action: str
    sheets: list[dict[str, JsonValue]] = Field(default_factory=list)
    cells: list[SpreadsheetCell] = Field(default_factory=list)
    sheet: str | None = None
    range: str | None = None
    query: str | None = None
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


def _value(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return value


def read_spreadsheet(content: bytes, name: str, request: SpreadsheetRequest) -> dict:
    if Path(name).suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError(
            "spreadsheet_read reads xlsx/xlsm without executing macros. "
            "Use the spreadsheets skill to normalize CSV/TSV "
            "or convert legacy XLS/ODS first."
        )
    result = SpreadsheetResult(
        source_id=request.source_id,
        source_sha256=hashlib.sha256(content).hexdigest(),
        byte_length=len(content),
        name=name,
        action=request.action,
        sheet=request.sheet,
        query=request.query if request.action == "search" else None,
    )
    # Read-only mode avoids mutating or round-tripping unsupported workbook parts.
    formulas = load_workbook(BytesIO(content), read_only=True, data_only=False)
    cached = None
    try:
        result.sheets = [
            {
                "name": sheet.title,
                "rows": sheet.max_row,
                "columns": sheet.max_column,
                "state": sheet.sheet_state,
            }
            for sheet in formulas.worksheets
        ]
        if Path(name).suffix.lower() == ".xlsm":
            result.warnings.append(
                "Macros are not executed; do not round-trip this file as XLSX."
            )
        if request.action == "inspect":
            return result.model_dump(mode="json")
        if request.sheet not in formulas.sheetnames:
            raise ValueError(
                f"Unknown sheet {request.sheet!r}; inspect exact names first"
            )
        cached = load_workbook(BytesIO(content), read_only=True, data_only=True)
        left, top, right, bottom = range_boundaries(request.range)
        rows = formulas[request.sheet].iter_rows(
            min_row=top, max_row=bottom, min_col=left, max_col=right
        )
        values = cached[request.sheet].iter_rows(
            min_row=top, max_row=bottom, min_col=left, max_col=right
        )
        for row_index, (row, value_row) in enumerate(
            zip(rows, values, strict=True), top
        ):
            for column, (cell, saved) in enumerate(
                zip(row, value_row, strict=True), left
            ):
                formula = cell.value if cell.data_type == "f" else None
                if formula is not None and not isinstance(formula, str):
                    formula = str(getattr(formula, "text", formula))
                value = saved.value if formula is not None else cell.value
                if value is None and formula is None:
                    continue
                if request.action == "search" and request.query.casefold() not in (
                    f"{value} {formula or ''}".casefold()
                ):
                    continue
                if (
                    request.action == "search"
                    and len(result.cells) >= request.max_matches
                ):
                    result.truncated = True
                    break
                result.cells.append(
                    SpreadsheetCell(
                        sheet=request.sheet,
                        address=f"{get_column_letter(column)}{row_index}",
                        value=_value(value),
                        formula=formula,
                        number_format=cell.number_format,
                        datatype=saved.data_type,
                        value_origin=(
                            "stored"
                            if formula is None
                            else "formula_cache"
                            if value is not None
                            else "missing_formula_cache"
                        ),
                    )
                )
            if result.truncated:
                break
        result.range = request.range
        if any(cell.formula for cell in result.cells):
            result.warnings.append(
                "Formula values are saved caches, not proof of recalculation. "
                "Use spreadsheet_client.recalculate on a copy "
                "and verify changed inputs."
            )
        return result.model_dump(mode="json")
    finally:
        formulas.close()
        if cached is not None:
            cached.close()
