"""PDF inspection, extraction, OCR and page rendering for the analysis runtime.

All page numbers are one-based PDF indices. Coordinates are PDF points measured
from the top-left of the displayed page (including its rotation).
"""

from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_CANCELLED: ContextVar[threading.Event | None] = ContextVar(
    "pdf_cancelled", default=None
)


def _pdf_text(text: str) -> str:
    """Represent unmapped NUL glyphs before text becomes searchable evidence.

    Keep one character per glyph so search offsets stay stable. U+FFFD also
    feeds the existing incomplete-text/OCR detection; dropping the glyph could
    silently join adjacent numbers. Original PDF bytes remain untouched.
    """
    return text.replace("\x00", "\ufffd")


def _table_rows(table) -> list[list[str | None]]:
    return [
        [_pdf_text(cell) if cell is not None else None for cell in row]
        for row in table.extract()
    ]


async def run_pdf_work(function):
    """Cancel OCR/render subprocesses when their owning tool/provider stops."""
    cancelled = threading.Event()
    token = _CANCELLED.set(cancelled)
    try:
        return await asyncio.to_thread(function)
    except asyncio.CancelledError:
        cancelled.set()
        raise
    finally:
        _CANCELLED.reset(token)


def _check_cancelled():
    cancelled = _CANCELLED.get()
    if cancelled is not None and cancelled.is_set():
        raise InterruptedError("PDF processing cancelled")


class PdfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, description="sourceId of an uploaded PDF")
    action: Literal["inspect", "read", "search", "view"] = "read"
    start_page: int = Field(default=1, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    query: str | None = Field(default=None, min_length=1)
    ocr: Literal["auto", "always", "never"] = "auto"
    languages: str = Field(default="eng+chi_sim+chi_tra", pattern=r"^[A-Za-z0-9_+]+$")
    dpi: int = Field(default=180, ge=72, le=400)
    crop: list[float] | None = Field(
        default=None,
        min_length=4,
        max_length=4,
        description="Optional x0, top, x1, bottom in PDF points",
    )
    table_strategy: Literal["lines", "text"] = "lines"
    max_matches: int = Field(default=50, ge=1, le=500)

    @model_validator(mode="after")
    def validate_selection(self):
        if self.end_page is not None and self.end_page < self.start_page:
            raise ValueError("end_page must be at least start_page")
        if self.action == "search" and not (self.query and self.query.strip()):
            raise ValueError("search requires query")
        if self.crop and not (
            0 <= self.crop[0] < self.crop[2] and 0 <= self.crop[1] < self.crop[3]
        ):
            raise ValueError("crop must be a nonempty top-left rectangle")
        return self


class _PdfModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PdfWord(_PdfModel):
    text: str
    bbox: list[float]
    confidence: float | None = None


class PdfTable(_PdfModel):
    bbox: list[float]
    rows: list[list[str | None]]
    method: Literal["lines", "text", "ocr_text"]


class PdfPage(_PdfModel):
    page: int
    label: str
    width: float
    height: float
    rotation: int
    crop: list[float] | None = None
    native_text_characters: int
    has_images: bool
    ocr_recommended: bool
    text: str = ""
    layout_text: str = ""
    ocr_text: str = ""
    extraction: Literal["native", "ocr", "native+ocr"] = "native"
    ocr_status: Literal["completed", "unavailable", "skipped"] | None = None
    words: list[PdfWord] = Field(default_factory=list)
    tables: list[PdfTable] = Field(default_factory=list)


class PdfMatch(_PdfModel):
    page: int
    label: str
    origin: str
    extraction: Literal["native", "ocr", "native+ocr"]
    offset: int
    text: str


class PdfPageView(_PdfModel):
    source_id: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(ge=0)
    page: int = Field(ge=1)
    dpi: int = Field(ge=72, le=400)
    crop: list[float] | None = None


class PdfOutline(_PdfModel):
    title: str
    page: int | None
    depth: int


class PdfResult(_PdfModel):
    source_id: str
    source_sha256: str
    byte_length: int
    name: str
    page_count: int
    action: str
    pages: list[PdfPage] = Field(default_factory=list)
    matches: list[PdfMatch] = Field(default_factory=list)
    next_page: int | None = None
    warnings: list[str] = Field(default_factory=list)
    outline: list[PdfOutline] = Field(default_factory=list)
    page_views: list[PdfPageView] = Field(default_factory=list)


def native_root() -> Path | None:
    configured = os.environ.get("VESTRY_PDF_RUNTIME")
    if configured:
        return Path(configured).resolve()
    # Relocatable desktop Python: Resources/python/bin/python3.
    candidate = Path(sys.executable).resolve().parents[2] / "pdf"
    return candidate if candidate.is_dir() else None


def native_environment() -> dict[str, str]:
    root = native_root()
    if root is None:
        return {}
    return {
        "TESSDATA_PREFIX": str(root / "share/tessdata"),
        "POPPLER_DATADIR": str(root / "share/poppler"),
        "FONTCONFIG_FILE": str(root / "share/fonts.conf"),
    }


def executable(name: str) -> str:
    root = native_root()
    if root is not None:
        candidate = root / "bin" / name
        if candidate.is_file():
            return str(candidate)
        raise RuntimeError(f"Bundled PDF runtime is missing {name}")
    located = shutil.which(name)
    if not located:
        raise RuntimeError(f"PDF dependency unavailable: {name}")
    return located


def _run(argv: list[str], *, timeout: int = 120) -> bytes:
    _check_cancelled()
    with subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, **native_environment()},
    ) as process:
        started = time.monotonic()
        try:
            while True:
                _check_cancelled()
                if time.monotonic() - started >= timeout:
                    raise subprocess.TimeoutExpired(argv, timeout)
                try:
                    stdout, stderr = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            process.kill()
            process.communicate()
            raise
        if process.returncode:
            raise ValueError(stderr.decode("utf-8", errors="replace").strip())
        return stdout


def _render(path: Path, page: int, dpi: int, crop=None) -> bytes:
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="vestry-pdf-render-") as directory:
        prefix = Path(directory) / "page"
        _run(
            [
                executable("pdftoppm"),
                "-f",
                str(page),
                "-l",
                str(page),
                "-singlefile",
                "-r",
                str(dpi),
                "-png",
                str(path),
                str(prefix),
            ]
        )
        image_path = prefix.with_suffix(".png")
        if crop is None:
            return image_path.read_bytes()
        with Image.open(image_path) as image:
            box = tuple(round(value * dpi / 72) for value in crop)
            if box[2] > image.width + 1 or box[3] > image.height + 1:
                raise ValueError("crop lies outside the PDF page")
            output = io.BytesIO()
            image.crop(box).save(output, format="PNG")
            return output.getvalue()


def render_page(content: bytes, *, page: int, dpi: int, crop=None) -> str:
    """Render the exact immutable source on both live requests and replay."""
    with tempfile.TemporaryDirectory(prefix="vestry-pdf-") as directory:
        path = Path(directory) / "source.pdf"
        path.write_bytes(content)
        png = _render(path, page, dpi, crop)
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _ocr(path: Path, page: int, dpi: int, crop, languages: str) -> dict[str, Any]:
    import pdfplumber

    # TSV preserves the recognition engine's coordinates and confidence; no
    # model-authored confidence or guessed financial meaning is introduced.
    png = _render(path, page, dpi, crop)
    with tempfile.TemporaryDirectory(prefix="vestry-pdf-ocr-") as directory:
        image_path = Path(directory) / "page.png"
        image_path.write_bytes(png)
        output = Path(directory) / "ocr"
        _run(
            [
                executable("tesseract"),
                str(image_path),
                str(output),
                "-l",
                languages,
                "--dpi",
                str(dpi),
                "tsv",
                "pdf",
            ]
        )
        tsv = output.with_suffix(".tsv").read_text()
        tables = []
        with pdfplumber.open(output.with_suffix(".pdf")) as recognized_pdf:
            for table in recognized_pdf.pages[0].find_tables(
                {"vertical_strategy": "text", "horizontal_strategy": "text"}
            ):
                x, y = crop[:2] if crop else (0, 0)
                box = table.bbox
                tables.append(
                    {
                        "bbox": [box[0] + x, box[1] + y, box[2] + x, box[3] + y],
                        "rows": _table_rows(table),
                        "method": "ocr_text",
                    }
                )
    lines: dict[tuple[str, ...], list[str]] = defaultdict(list)
    words = []
    offset_x, offset_y = crop[:2] if crop else (0, 0)
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = _pdf_text(row.get("text") or "").strip()
        if not text:
            continue
        left, top, width, height = (
            float(row[key]) * 72 / dpi for key in ("left", "top", "width", "height")
        )
        words.append(
            {
                "text": text,
                "bbox": [
                    left + offset_x,
                    top + offset_y,
                    left + width + offset_x,
                    top + height + offset_y,
                ],
                "confidence": float(row["conf"]) / 100,
            }
        )
        lines[(row["block_num"], row["par_num"], row["line_num"])].append(text)
    return {
        "text": "\n".join(" ".join(words) for words in lines.values()),
        "words": words,
        "tables": tables,
    }


def _outline(reader, entries, depth=0):
    result = []
    for entry in entries:
        if isinstance(entry, list):
            result.extend(_outline(reader, entry, depth + 1))
        else:
            page = reader.get_destination_page_number(entry)
            result.append(
                {
                    "title": _pdf_text(entry.title),
                    "page": page + 1 if page is not None else None,
                    "depth": depth,
                }
            )
    return result


def read_pdf(content: bytes, name: str, request: PdfRequest) -> dict[str, Any]:
    import pdfplumber
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError(
            "PDF is password protected; provide an unlocked copy before reading"
        )
    count = len(reader.pages)
    if request.start_page > count:
        raise ValueError(f"PDF has {count} pages; start_page is out of range")
    end = request.end_page or (
        count if request.action in {"inspect", "search"} else request.start_page
    )
    if end > count:
        raise ValueError(f"PDF has {count} pages; end_page is out of range")
    result = PdfResult(
        source_id=request.source_id,
        source_sha256=hashlib.sha256(content).hexdigest(),
        byte_length=len(content),
        name=name,
        page_count=count,
        action=request.action,
        next_page=end + 1 if end < count else None,
    )
    if request.action == "inspect":
        result.outline = [
            PdfOutline.model_validate(item) for item in _outline(reader, reader.outline)
        ]
    page_labels = reader.page_labels
    with tempfile.TemporaryDirectory(prefix="vestry-pdf-") as directory:
        path = Path(directory) / "source.pdf"
        path.write_bytes(content)
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for number in range(request.start_page, end + 1):
                _check_cancelled()
                full_page = pdf.pages[number - 1]
                page = full_page.crop(request.crop) if request.crop else full_page
                native_text = _pdf_text(page.extract_text(layout=False) or "")
                image_area = sum(
                    float(image["width"]) * float(image["height"])
                    for image in page.images
                )
                large_image = image_area > float(page.width * page.height) * 0.2
                needs_ocr = (
                    len(native_text.strip()) < 20
                    or large_image
                    or "\ufffd" in native_text
                )
                entry: dict[str, Any] = {
                    "page": number,
                    "label": _pdf_text(page_labels[number - 1]),
                    "width": float(full_page.width),
                    "height": float(full_page.height),
                    "rotation": full_page.rotation,
                    "crop": request.crop,
                    "native_text_characters": len(native_text),
                    "has_images": bool(page.images),
                    "ocr_recommended": needs_ocr,
                }
                if request.action == "inspect":
                    result.pages.append(PdfPage.model_validate(entry))
                    full_page.close()
                    continue
                if request.action == "view":
                    result.page_views.append(
                        PdfPageView.model_validate(
                            {
                                "source_id": request.source_id,
                                "sha256": result.source_sha256,
                                "byte_length": len(content),
                                "page": number,
                                "dpi": request.dpi,
                                "crop": request.crop,
                            }
                        )
                    )
                    result.pages.append(PdfPage.model_validate(entry))
                    full_page.close()
                    continue
                entry.update(
                    text=native_text,
                    extraction="native",
                    ocr_text="",
                    words=[],
                    tables=[],
                )
                if request.ocr == "always" or (request.ocr == "auto" and needs_ocr):
                    try:
                        recognized = _ocr(
                            path,
                            number,
                            max(250, request.dpi),
                            request.crop,
                            request.languages,
                        )
                        entry["ocr_text"] = recognized["text"]
                        entry["words"] = recognized["words"]
                        entry["tables"] = recognized["tables"]
                        entry["extraction"] = (
                            "native+ocr" if native_text.strip() else "ocr"
                        )
                        if not native_text.strip():
                            entry["text"] = recognized["text"]
                            entry["ocr_text"] = ""
                        entry["ocr_status"] = "completed"
                    except InterruptedError:
                        raise
                    except (
                        OSError,
                        RuntimeError,
                        ValueError,
                        subprocess.TimeoutExpired,
                    ) as exc:
                        entry["ocr_status"] = "unavailable"
                        result.warnings.append(
                            f"Page {number}: OCR failed: {_pdf_text(str(exc))}; "
                            "view the page before concluding it is empty."
                        )
                elif needs_ocr:
                    entry["ocr_status"] = "skipped"
                    result.warnings.append(
                        f"Page {number}: image or incomplete text layer; "
                        "OCR was disabled."
                    )
                if request.action == "read":
                    entry["layout_text"] = _pdf_text(
                        page.extract_text(layout=True) or ""
                    ).strip("\n")
                    if not entry["words"]:
                        entry["words"] = [
                            {
                                "text": _pdf_text(word["text"]),
                                "bbox": [
                                    word[k] for k in ("x0", "top", "x1", "bottom")
                                ],
                                "confidence": None,
                            }
                            for word in page.extract_words()
                        ]
                    settings = {
                        "vertical_strategy": request.table_strategy,
                        "horizontal_strategy": request.table_strategy,
                    }
                    for table in page.find_tables(settings):
                        entry["tables"].append(
                            {
                                "bbox": list(table.bbox),
                                "rows": _table_rows(table),
                                "method": request.table_strategy,
                            }
                        )
                    result.pages.append(PdfPage.model_validate(entry))
                else:
                    texts = [entry["text"], entry["ocr_text"]]
                    page_matches = []
                    for origin, text in zip(("text", "ocr_text"), texts, strict=True):
                        # Match phrases across PDF line wraps while retaining
                        # offsets into the original extracted text.
                        for match in re.finditer(
                            r"\s+".join(
                                re.escape(word)
                                for word in (request.query or "").split()
                            ),
                            text,
                            re.IGNORECASE,
                        ):
                            start, stop = (
                                max(0, match.start() - 180),
                                min(len(text), match.end() + 180),
                            )
                            page_matches.append(
                                PdfMatch(
                                    page=number,
                                    label=entry["label"],
                                    origin=origin,
                                    extraction=entry["extraction"],
                                    offset=match.start(),
                                    text=text[start:stop],
                                )
                            )
                    # Stop only at page boundaries so continuation never drops
                    # matches from the last included page.
                    result.matches.extend(page_matches)
                    if len(result.matches) >= request.max_matches:
                        result.next_page = (
                            number + 1 if number < end else result.next_page
                        )
                        full_page.close()
                        break
                full_page.close()
    return result.model_dump(mode="json")
