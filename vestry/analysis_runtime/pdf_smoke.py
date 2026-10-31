"""Exercise shipped PDF engines and language data without a model or database."""

from __future__ import annotations

import base64
import io
import json

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

from vestry.analysis_runtime.pdf import PdfRequest, read_pdf, render_page


def smoke() -> dict:
    source = io.BytesIO()
    pdf = canvas.Canvas(source, pagesize=(600, 400))
    pdf.setFont("Helvetica", 24)
    pdf.drawString(30, 350, "PDF runtime smoke: HKD 123.45")
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf.setFont("STSong-Light", 28)
    pdf.drawString(30, 280, "銀行月結單 金额 合計")
    pdf.showPage()
    pdf.save()
    content = source.getvalue()
    request = PdfRequest(source_id="smoke", ocr="never")
    native = read_pdf(content, "smoke.pdf", request)
    if "123.45" not in native["pages"][0]["text"]:
        raise RuntimeError("PDF native text extraction failed")
    png = base64.b64decode(render_page(content, page=1, dpi=300).split(",", 1)[1])
    with Image.open(io.BytesIO(png)) as image:
        if image.size != (2500, 1667):
            raise RuntimeError("PDF rendering dimensions differ")
    scanned = io.BytesIO()
    pdf = canvas.Canvas(scanned, pagesize=(600, 400))
    pdf.drawImage(ImageReader(io.BytesIO(png)), 0, 0, width=600, height=400)
    pdf.showPage()
    pdf.save()
    recognized = read_pdf(
        scanned.getvalue(), "scan.pdf", PdfRequest(source_id="smoke", ocr="always")
    )
    page = recognized["pages"][0]
    if page["ocr_status"] != "completed" or "123.45" not in page["text"]:
        raise RuntimeError(f"PDF OCR failed: {recognized['warnings']}")
    compact = page["text"].replace(" ", "")
    if not any(word in compact for word in ("銀行", "银行")) or "合計" not in compact:
        raise RuntimeError(f"Chinese rendering/OCR failed: {page['text']}")
    return {
        "status": "passed",
        "native_text": True,
        "render": True,
        "ocr": True,
        "chinese": True,
    }


if __name__ == "__main__":
    print(json.dumps(smoke()))
