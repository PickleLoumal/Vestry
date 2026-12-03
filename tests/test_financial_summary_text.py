"""Financial source summaries remain qualitative when quantities are published as evidence."""

import pytest

from vestry.application.services.financial_analysis import _SUMMARY_TEXT_BASE
from vestry.attribution.quantity_parser import parse_visible_quantities


@pytest.mark.parametrize("summary", _SUMMARY_TEXT_BASE.values(), ids=_SUMMARY_TEXT_BASE)
def test_financial_summary_is_number_free(summary):
    assert summary.strip()
    assert not parse_visible_quantities(summary)
