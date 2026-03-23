"""Tests for FactCollector and per-family fact extractors (tool-output paths, not markdown)."""

from __future__ import annotations

import importlib
import importlib.util
import sys
import types
from datetime import datetime
from pathlib import Path

import vestry

_root = Path(vestry.__file__).resolve().parent
_presentation = _root / "presentation"
_schemas = _presentation / "schemas"
_application = _root / "application"
_application_services = _application / "services"
if "vestry.presentation" not in sys.modules:
    _vp = types.ModuleType("vestry.presentation")
    _vp.__path__ = [str(_presentation)]
    sys.modules["vestry.presentation"] = _vp
if "vestry.presentation.schemas" not in sys.modules:
    _vs = types.ModuleType("vestry.presentation.schemas")
    _vs.__path__ = [str(_schemas)]
    sys.modules["vestry.presentation.schemas"] = _vs
if "vestry.application" not in sys.modules:
    _va = types.ModuleType("vestry.application")
    _va.__path__ = [str(_application)]
    sys.modules["vestry.application"] = _va
if "vestry.application.services" not in sys.modules:
    _vas = types.ModuleType("vestry.application.services")
    _vas.__path__ = [str(_application_services)]
    sys.modules["vestry.application.services"] = _vas


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# File-based loads avoid `vestry.agents.quant` and `vestry.application` package inits.
_fact_collector_mod = _load_module(
    "_test_vestry_application_services_facts",
    _root / "application" / "services" / "facts.py",
)
FactCollector = _fact_collector_mod.FactCollector

_quant_facts_mod = _load_module(
    "_test_vestry_agents_quant_facts",
    _root / "agents" / "quant" / "facts.py",
)
extract_quant_facts = _quant_facts_mod.extract_quant_facts


def test_fact_collector_assigns_opaque_ids_and_display_order() -> None:
    collector = FactCollector()
    collector.add(
        source="quant",
        kind="metric",
        label="Net Worth",
        display_value="HKD 1.00",
        fact_scope="user_financial",
        field_path="metrics.net_worth.net_worth",
    )
    collector.add(
        source="calc",
        kind="ratio",
        label="Runway",
        display_value="6.0 months",
        fact_scope="derived",
        field_path="metrics.survival_runway.months",
    )
    facts = collector.get_facts()
    assert len(facts) == 2
    assert facts[0].id == "fact_0001"
    assert facts[1].id == "fact_0002"
    assert facts[0].display_order == 1
    assert facts[1].display_order == 2
    assert facts[0].query_timestamp
    assert facts[1].query_timestamp
    # ISO-like timestamps assigned on add
    datetime.fromisoformat(facts[0].query_timestamp.replace("Z", "+00:00"))


def test_extract_quant_facts_emits_runway_and_net_worth() -> None:
    payload = {
        "metrics": {
            "net_worth": {
                "total_assets": 5_000_000.0,
                "total_liabilities": 1_000_000.0,
                "net_worth": 4_000_000.0,
                "base_currency": "HKD",
                "assets_breakdown": [],
            },
            "survival_runway": {
                "months": 6.2,
                "status": "Warning",
                "recommendation": "Reduce burn",
            },
        },
    }
    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}
    assert "Net Worth" in labels
    assert "Runway" in labels
    nw = next(r for r in rows if r["label"] == "Net Worth")
    assert nw["source"] == "quant"
    assert nw["field_path"] == "metrics.net_worth.net_worth"
    assert nw["numeric_value"] == 4_000_000.0
    rw = next(r for r in rows if r["label"] == "Runway")
    assert rw["source"] == "calc"
    assert rw["numeric_value"] == 6.2
    assert rw["unit"] == "months"


def test_extract_quant_facts_normalizes_market_under_quant_payload() -> None:
    payload = {
        "metrics": {},
        "market_data": {
            "AAPL": {
                "price": 182.5,
                "currency": "USD",
                "source_url": "https://finance.yahoo.com/quote/AAPL",
            },
        },
    }
    rows = extract_quant_facts(payload)
    apple = [r for r in rows if r.get("label") == "AAPL Price"]
    assert len(apple) == 1
    row = apple[0]
    assert row["source"] == "quant"
    assert row["kind"] == "price"
    assert row["fact_scope"] == "external_market"
    assert row["field_path"] == "market_data.AAPL.price"
    assert row["numeric_value"] == 182.5
    assert row["currency"] == "USD"
    assert "182.5" in row["display_value"] or "182.50" in row["display_value"]


def test_extract_quant_facts_handles_string_price() -> None:
    payload = {
        "market_data": {"BTC": {"price": "98000", "currency": "USD"}},
    }
    rows = extract_quant_facts(payload)
    btc = next(r for r in rows if "BTC" in r["label"])
    assert btc["numeric_value"] == 98000.0


def test_extract_quant_facts_market_field_path_uses_current_price_when_price_absent() -> None:
    payload = {
        "market_data": {
            "MSFT": {"current_price": 310.25, "currency": "USD"},
        },
    }
    rows = extract_quant_facts(payload)
    row = next(r for r in rows if r.get("label") == "MSFT Price")
    assert row["field_path"] == "market_data.MSFT.current_price"
    assert row["numeric_value"] == 310.25


def test_data_references_from_facts_preserves_order_label_source_value() -> None:
    """Legacy DataReference rows must be derived from FactRow (single extraction path)."""
    ref_mod = importlib.import_module("vestry.application.services.references")
    data_references_from_facts = ref_mod.data_references_from_facts

    collector = FactCollector()
    payload = {
        "metrics": {
            "net_worth": {
                "total_assets": 5_000_000.0,
                "total_liabilities": 1_000_000.0,
                "net_worth": 4_000_000.0,
                "base_currency": "HKD",
                "assets_breakdown": [],
            },
            "survival_runway": {
                "months": 6.2,
                "status": "Warning",
                "recommendation": "",
            },
        },
        "market_data": {
            "AAPL": {"price": 100.0, "currency": "USD"},
        },
    }
    for kw in extract_quant_facts(payload):
        collector.add(**kw)
    facts = collector.get_facts()
    refs = data_references_from_facts(facts)

    assert len(refs) == len(facts)
    for i, (ref, fact) in enumerate(zip(refs, facts, strict=True), start=1):
        assert ref.id == i
        assert ref.label == fact.label
        assert ref.source == fact.source
        assert ref.value == fact.display_value
        assert ref.api_endpoint == fact.api_endpoint
        assert ref.query_timestamp == fact.query_timestamp
        assert ref.calculation_method == fact.calculation_method
        assert ref.raw_fields == fact.raw_fields
        assert ref.url == fact.url
        assert ref.confidence == fact.confidence
