"""Verify the installed spreadsheet engine with synthetic editable data."""

import hashlib
import json
import tempfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.datavalidation import DataValidation
from pypdf import PdfReader

from vestry.analysis_runtime.sdk.spreadsheet_client import recalculate, render_pdf


def smoke(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    inputs = workbook.active
    inputs.title = "Inputs"
    inputs.append(["Item", "Units", "Price (HKD)"])
    inputs.append(["Plan", 4, 25])
    validation = DataValidation(type="whole", operator="greaterThanOrEqual", formula1=0)
    inputs.add_data_validation(validation)
    validation.add(inputs["B2"])
    output = workbook.create_sheet("Summary")
    output.append(["Item", "Cost (HKD)"])
    output.append(["Plan", "=Inputs!B2*Inputs!C2"])
    output.append(["Total", '=SUMIF(A2:A2,"Plan",B2:B2)'])
    chart = BarChart()
    chart.title = "Cost (HKD)"
    chart.add_data(
        Reference(output, min_col=2, min_row=1, max_row=2), titles_from_data=True
    )
    chart.set_categories(Reference(output, min_col=1, min_row=2, max_row=2))
    output.add_chart(chart, "D2")
    for sheet in workbook:
        sheet.sheet_view.showGridLines = False
        sheet.column_dimensions["A"].width = 22
        sheet.column_dimensions["B"].width = 20
        sheet.column_dimensions["C"].width = 20
        sheet.print_area = "A1:L20" if sheet == output else "A1:C4"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = sheet.page_setup.fitToHeight = 1
    source = root / "budget.xlsx"
    workbook.save(source)
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    final = recalculate(source, root / "final")
    cached = load_workbook(final, data_only=True)
    if cached["Summary"]["B3"].value != 100:
        raise RuntimeError("Spreadsheet formula recalculation failed")
    cached.close()
    editable = load_workbook(final, data_only=False)
    if not editable["Summary"]["B3"].value.startswith("="):
        raise RuntimeError("Formula was flattened on export")
    if len(editable["Summary"]._charts) != 1:
        raise RuntimeError("Chart did not survive export")
    if len(editable["Inputs"].data_validations.dataValidation) != 1:
        raise RuntimeError("Input validation did not survive export")
    editable["Inputs"]["B2"] = 7
    changed = root / "changed.xlsx"
    editable.save(changed)
    editable.close()
    recalculated = recalculate(changed, root / "changed-final")
    cached = load_workbook(recalculated, data_only=True)
    if cached["Summary"]["B3"].value != 175:
        raise RuntimeError("Edited input did not propagate to the dependent formula")
    cached.close()
    preview = render_pdf(final, root / "final")
    pdf = PdfReader(preview)
    text = "\n".join(page.extract_text() for page in pdf.pages)
    if len(pdf.pages) != 2 or "100" not in text or "Cost" not in text:
        raise RuntimeError("Spreadsheet PDF preview lost expected content/pages")
    if hashlib.sha256(source.read_bytes()).hexdigest() != original:
        raise RuntimeError("Spreadsheet source was modified")
    return {
        "status": "passed",
        "recalculated": 100,
        "changed_input_result": 175,
        "chart": True,
        "validation": True,
        "pages": len(pdf.pages),
        "workbook": str(final),
        "preview": str(preview),
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="vestry-spreadsheet-smoke-") as directory:
        print(json.dumps(smoke(Path(directory))))
