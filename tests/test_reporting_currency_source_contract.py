"""Regression contracts for Settings as the sole reporting-currency source."""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _runtime_frontend_files() -> list[Path]:
    source_root = ROOT / "frontend" / "src"
    excluded_parts = {
        "generated",
        "landing",
        "ChangelogPage",
    }
    return [
        path
        for path in source_root.rglob("*")
        if path.suffix in {".ts", ".tsx"}
        and not any(part in excluded_parts for part in path.parts)
        and ".test." not in path.name
        and ".stories." not in path.name
        and ".storybook." not in path.name
        and path.name not in {"fixtures.ts", "storyMocks.tsx", "suggestedTasks.ts"}
    ]


def test_frontend_has_no_silent_hkd_reporting_fallback() -> None:
    forbidden = ("?? 'HKD'", '?? "HKD"', "|| 'HKD'", '|| "HKD"')
    violations = []
    for path in _runtime_frontend_files():
        text = path.read_text(encoding="utf-8")
        if any(token in text for token in forbidden):
            violations.append(str(path.relative_to(ROOT)))

    assert violations == [], (
        "Reporting-currency fallbacks must use useReportingCurrency(), not HKD: "
        f"{violations}"
    )


def test_financial_agents_have_no_hardcoded_hkd_default() -> None:
    roots = (
        ROOT / "vestry" / "agents" / "ledger",
        ROOT / "vestry" / "agents" / "quant",
        ROOT / "vestry" / "agents" / "travel",
    )
    forbidden = re.compile(r"\bor\s+['\"]HKD['\"]|(?<![=!<>])=\s*['\"]HKD['\"]")
    violations = []
    for source_root in roots:
        for path in source_root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if forbidden.search(text):
                violations.append(str(path.relative_to(ROOT)))

    assert violations == [], (
        "Financial agents must resolve reporting currency from the canonical ledger: "
        f"{violations}"
    )


def test_tool_schemas_do_not_advertise_hkd_as_a_currency_default() -> None:
    spec = (ROOT / "vestry" / "orchestrator" / "tools" / "spec.py").read_text(
        encoding="utf-8"
    )
    assert '"default": "HKD"' not in spec


def test_cli_has_no_hkd_currency_fallback() -> None:
    forbidden = ("?? 'HKD'", '?? "HKD"', "|| 'HKD'", '|| "HKD"')
    violations = []
    for path in (ROOT / "packages" / "cli" / "src").rglob("*"):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8")
        if any(token in text for token in forbidden):
            violations.append(str(path.relative_to(ROOT)))

    assert violations == [], (
        f"CLI defaults must use the selected ledger Settings currency: {violations}"
    )
