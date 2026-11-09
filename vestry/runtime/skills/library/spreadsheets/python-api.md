# Python API and Vestry bindings

Use ordinary Python through `analysis_exec`, not the Codex JavaScript
`@oai/artifact-tool` API. The installed `spreadsheet_client` is a thin LibreOffice
bridge, not a workbook object model. Dependencies belong to the host application.
Read scratch/source paths from the analysis tool's environment contract.

## Inspect existing files

Use `spreadsheet_read(source_id=..., action="inspect")`, then `action="read"`
with exact `sheet` and bounded `range`. XLSM reads never execute macros.
For edits inspect the archive's entries (`zipfile.ZipFile(path).namelist()`) and
OpenPyXL's sheet names, defined names, tables, data validations, charts and print
settings first. Keep an original byte/hash comparison. `load_workbook(path,
data_only=False)` retains formulas; `data_only=True` reads caches, not an engine.
Saving a data-only workbook destroys formulas: never do that to an editable model.

## Create, recalculate, render and register

```python
import json, os
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from spreadsheet_client import recalculate, render_pdf

scratch = Path(os.environ["VESTRY_WORKSPACE_DIR"])
outputs = Path(os.environ["VESTRY_OUTPUTS_DIR"])
wb = Workbook()
ws = wb.active
ws.title = "Budget"
ws.append(["Item", "Units", "Rate (HKD)", "Total (HKD)"])
ws.append(["Service", 4, 25, "=B2*C2"])
ws.column_dimensions["A"].width = 22
for column in ("B", "C", "D"):
    ws.column_dimensions[column].width = 18
ws["C2"].number_format = ws["D2"].number_format = '#,##0.00;(#,##0.00)'
ws.sheet_view.showGridLines = False
ws.print_area = "A1:J18"
ws.sheet_properties.pageSetUpPr.fitToPage = True
ws.page_setup.orientation = "landscape"
ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
chart = BarChart()
chart.title = "Cost (HKD)"
chart.add_data(Reference(ws, min_col=4, min_row=1, max_row=2), titles_from_data=True)
chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=2))
ws.add_chart(chart, "F2")
working = scratch / "budget.xlsx"
wb.save(working)
# Each destination must not already contain the target name. Never overwrite an
# earlier published artifact; choose a new version/directory when revising.
final = recalculate(working, outputs / "budget-v1")
values = load_workbook(final, data_only=True)
assert values["Budget"]["D2"].value == 100
values.close()
preview = render_pdf(final, outputs / "budget-v1")
Path(os.environ["VESTRY_RESULTS_PATH"]).write_text(json.dumps({"artifacts": [
    {"artifact_id": "budget", "relative_path": str(final.relative_to(outputs)),
     "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    {"artifact_id": "budget-preview", "relative_path": str(preview.relative_to(outputs)),
     "mime_type": "application/pdf"}
]}))
```

This is an API example, not full acceptance: test an input edit on a scratch copy,
recalculate it and check the output changes. Reopen the final workbook to check
native features. After artifact registration, use its returned source identity
with `pdftoppm`, then use `view_image` to inspect every relevant page before delivering.
Use `spreadsheet_read` on the published workbook to obtain cited cell values.
The usual analysis process handle, `analysis_write` polling and cancellation apply.

## Features

OpenPyXL supports cell values/formulas/styles, tables, charts, comments, conditional
formatting and data validation. Use `openpyxl.formula.translate.Translator` for
relative formula movement rather than string replacement. XlsxWriter's
`Workbook`, `add_worksheet`, `write_formula`, `add_table`, `add_chart`, `add_sparkline`,
`data_validation` and `conditional_format` author new files; it does not edit
existing files. Do not claim every feature survives LibreOffice conversion.
Read installed API signatures/source when unsure instead of guessing methods.

Use `spreadsheet_client.recalculate(source, output_dir, timeout=120)` for a new
XLSX from XLSX/XLS/ODS, and `render_pdf` with the same parameters for a PDF using
the workbook's print settings. Both return a Path, reject an existing target,
use private profiles with macros disabled and raise on conversion failure.
LibreOffice and OpenPyXL are not Excel: verify compatibility, caches and intended
features after conversion. XLSM authoring, native What-If tables, live Excel/
Google Sheets control, Power Query and external-connection refresh are unsupported.
