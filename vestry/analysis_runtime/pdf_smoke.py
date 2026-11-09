"""Exercise the shipped Python/Poppler workflow without a model or database."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pdfplumber
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

from vestry.analysis_runtime.native_runtime import native_environment, native_root


def smoke() -> dict:
    source = io.BytesIO()
    pdf = canvas.Canvas(source, pagesize=(600, 400))
    pdf.setFont("Helvetica", 24)
    pdf.drawString(30, 350, "PDF runtime smoke: HKD 123.45")
    pdf.showPage()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf.setFont("STSong-Light", 28)
    pdf.drawString(30, 280, "銀行月結單 金额 合計")
    pdf.showPage()
    pdf.save()
    content = source.getvalue()
    assert "123.45" in PdfReader(io.BytesIO(content)).pages[0].extract_text()
    with pdfplumber.open(io.BytesIO(content)) as document:
        assert "123.45" in document.pages[0].extract_text()
        assert "銀行月結單" in document.pages[1].extract_text()
    root = native_root()
    executable = str(root / "bin/pdftoppm") if root else "pdftoppm"
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "smoke.pdf"
        path.write_bytes(content)
        subprocess.run(
            [
                executable,
                "-png",
                "-singlefile",
                "-f",
                "1",
                "-l",
                "1",
                "-r",
                "150",
                str(path),
                str(Path(directory) / "page"),
            ],
            env={**os.environ, **native_environment()},
            check=True,
            capture_output=True,
        )
        with Image.open(Path(directory) / "page.png") as image:
            image.load()
            assert image.size == (1250, 834)
            assert image.convert("L").getextrema()[0] < 128
        (Path(directory) / "cjk").mkdir()
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pypdfium2_cli",
                "render",
                str(path),
                "--pages",
                "2",
                "--output",
                str(Path(directory) / "cjk"),
                "--format",
                "png",
                "--scale",
                str(150 / 72),
            ],
            check=True,
            capture_output=True,
        )
        with Image.open(next((Path(directory) / "cjk").glob("*.png"))) as image:
            region = image.convert("L").crop((60, 190, 700, 260))
            assert region.getextrema()[0] < 128
    return {
        "status": "passed",
        "native_text": True,
        "poppler_render": True,
        "pdfium_cjk_render": True,
    }


if __name__ == "__main__":
    print(json.dumps(smoke()))
