"""Tests for the number-free qualitative summary_text helper in quant tools.

These guard the Task 2.2 citation-fix contract: every quant tool gains a
``summary_text`` key that is a SHORT, qualitative, *number-free* string. The
single source of truth for "numbers" is
``vestry.utils.number_extraction.extract_numbers`` — a string is number-free
iff it extracts to ``[]``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from vestry.utils.number_extraction import extract_numbers

_KINDS = (
    "deep_scan",
    "balance",
    "expenses",
    "income",
    "cashflow",
    "budget",
    "simulation",
)


def _load_helper():
    """Import the pure helper.

    Prefer a normal import; fall back to a file-based load if importing the
    full module pulls in heavy/DB-bound dependencies.
    """
    try:
        from vestry.agents.quant.tools import _qualitative_summary_text

        return _qualitative_summary_text
    except Exception:
        tools_path = (
            Path(__file__).resolve().parents[1]
            / "vestry"
            / "agents"
            / "quant"
            / "tools.py"
        )
        spec = importlib.util.spec_from_file_location(
            "_quant_tools_for_summary_text", tools_path
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        return module._qualitative_summary_text


def test_qualitative_summary_text_is_number_free_for_all_kinds():
    helper = _load_helper()
    for kind in _KINDS:
        text = helper(kind)
        assert isinstance(text, str)
        assert text.strip(), f"summary_text for {kind!r} must be non-empty"
        assert extract_numbers(text) == [], (
            f"summary_text for {kind!r} must be number-free, got: {text!r}"
        )


def test_qualitative_summary_text_status_clause_is_number_free():
    helper = _load_helper()
    text = helper("deep_scan", status="Warning")
    assert isinstance(text, str)
    assert text.strip()
    assert extract_numbers(text) == [], (
        f"status-clause summary_text must be number-free, got: {text!r}"
    )
