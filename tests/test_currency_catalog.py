from __future__ import annotations

import json
from pathlib import Path

from vestry.ledger import currencies


def test_currency_catalog_is_self_contained_and_matches_the_frontend() -> None:
    backend_catalog = Path(currencies.__file__).with_name("currency-codes.json")
    frontend_catalog = (
        Path(__file__).resolve().parents[1]
        / "frontend"
        / "src"
        / "shared"
        / "currency-codes.json"
    )

    assert backend_catalog.is_file()
    assert json.loads(backend_catalog.read_text(encoding="utf-8")) == json.loads(
        frontend_catalog.read_text(encoding="utf-8")
    )
    assert "HKD" in currencies.supported_currency_codes()
