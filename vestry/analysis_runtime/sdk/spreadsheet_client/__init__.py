"""LibreOffice file conversion for generated spreadsheet programs.

Author with openpyxl or xlsxwriter; these helpers do not implement formulas.
The analysis process owns cancellation, filesystem access and network policy.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def native_root():
    """Resolve a configured/bundled LibreOffice installation, then local desktop."""
    if configured := os.environ.get("VESTRY_SPREADSHEET_RUNTIME"):
        return Path(configured).expanduser().resolve(strict=True)
    bundled = Path(sys.executable).resolve().parents[2] / "spreadsheets/LibreOffice.app"
    if bundled.is_dir():
        return bundled
    installed = Path("/Applications/LibreOffice.app")
    if sys.platform == "darwin" and installed.is_dir():
        return installed
    if located := shutil.which("libreoffice") or shutil.which("soffice"):
        executable = Path(located).resolve()
        return executable.parent.parent
    return None


def executable():
    root = native_root()
    if root is not None:
        for relative in ("Contents/MacOS/soffice", "program/soffice", "bin/soffice"):
            candidate = root / relative
            if candidate.is_file():
                return candidate
    raise RuntimeError(
        "LibreOffice is unavailable. Install LibreOffice or configure "
        "VESTRY_SPREADSHEET_RUNTIME; formula caches are not recalculation."
    )


def _headless_services(office, profile):
    if sys.platform != "darwin":
        return []
    services = office.parent.parent / "Resources/services"
    registry = ET.parse(services / "services.rdb")
    # Chart text initializes MacSpellChecker -> NSApplicationLoad even with SVP.
    # Exclude that GUI-only implementation in this process's registry copy;
    # keep the installed application and all other service definitions intact.
    for component in list(registry.getroot()):
        for implementation in list(component):
            if implementation.get("name") == "org.openoffice.lingu.MacOSXSpellChecker":
                component.remove(implementation)
        if not len(component):
            registry.getroot().remove(component)
    isolated = profile / "services.rdb"
    ET.register_namespace("", "http://openoffice.org/2010/uno-components")
    registry.write(
        isolated,
        encoding="utf-8",
        xml_declaration=True,
    )
    urls = [
        isolated.as_uri(),
        *(
            p.as_uri()
            for p in sorted(services.glob("*.rdb"))
            if p.name != "services.rdb"
        ),
    ]
    return ["-env:URE_MORE_SERVICES=" + " ".join(urls)]


def _convert(source, output_dir, *, format, suffix, timeout):
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() not in {".xlsx", ".xls", ".ods"}:
        raise ValueError("Convert xlsx/xls/ods workbooks; macros are not supported")
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / (source.stem + suffix)
    if target.exists():
        raise FileExistsError(
            f"Use an empty output directory; refusing to overwrite {target}"
        )
    # A private profile isolates this command from the user's interactive Calc.
    with tempfile.TemporaryDirectory(prefix="vestry-calc-") as directory:
        profile = Path(directory)
        (profile / "user").mkdir()
        (profile / "user/registrymodifications.xcu").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
            '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
            '<prop oor:name="DisableMacrosExecution" oor:op="fuse">'
            "<value>true</value></prop></item></oor:items>"
        )
        office = executable()
        result = subprocess.run(
            [
                str(office),
                *_headless_services(office, profile),
                f"-env:UserInstallation={profile.as_uri()}",
                # Relative IPC paths avoid Unix socket limits in long workspace paths.
                "-env:OSL_SOCKET_PATH=.",
                "--headless",
                "--nologo",
                "--nodefault",
                "--norestore",
                "--convert-to",
                format,
                "--outdir",
                str(output_dir),
                str(source),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=profile,
            env={**os.environ, "SAL_USE_VCLPLUGIN": "svp"},
        )
        # LibreOffice can exit zero on a failed conversion. Require the new file.
        if result.returncode or not target.is_file() or not target.stat().st_size:
            raise RuntimeError(
                f"LibreOffice conversion failed ({result.returncode}): "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
    return target


def recalculate(source, output_dir, *, timeout=120):
    """Recalculate a copy with Calc and return its XLSX path; never edit the input.

    Inspect formulas and cached values in the returned file. Calc is not Excel:
    verify required native features and representative input changes separately.
    """
    return _convert(
        source,
        output_dir,
        format="xlsx:Calc MS Excel 2007 XML",
        suffix=".xlsx",
        timeout=timeout,
    )


def render_pdf(source, output_dir, *, timeout=120):
    """Render using the workbook's print areas/layout; inspect all intended pages.

    Register the PDF as an analysis artifact, then use pdf_read(action='view')
    for actual model vision. This does not replace the editable XLSX deliverable.
    """
    return _convert(
        source, output_dir, format="pdf:calc_pdf_Export", suffix=".pdf", timeout=timeout
    )
