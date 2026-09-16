"""Splitting a valid calculation must preserve ledger-independent source proof."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.attribution.test_formula_subscription_contract import _runtime_tool_def
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import (
    canonical_scope_payload,
    formula_evidence_scope_payload,
    formula_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.handlers.quant import build_quant_handlers


class _Repo:
    async def resolved_ledger_id(self):
        return "ledger-composition"

    async def get_reporting_currency(self):
        return "HKD"


def _runtime(*, authority, role):
    run = AttributionRun.open(run_id="compose", session_id="compose-session")
    scope = scope_payload_with_fingerprint({"ledger_id": "ledger-composition"})

    def draft(
        value,
        label,
        *,
        metadata=None,
        source_authority=None,
        semantic_role="observation",
    ):
        return EvidenceDraft(
            source="quant",
            source_authority=source_authority,
            kind="fact",
            label=label,
            display_value=f"HKD {value}",
            quantity={
                "decimal_value": Decimal(value),
                "dimension": "currency",
                "canonical_unit": "HKD",
                "currency": "HKD",
                "measure": "cash_flow_amount",
                "semantic_role": semantic_role,
            },
            source_revision="source-v1",
            locator=label,
            metadata=metadata or {},
        )

    (housing,) = run.ingest_tool_result(
        call_id="ledger",
        tool_name="quant_get_expenses",
        drafts=[
            draft(
                "9207.15",
                "housing",
                metadata={
                    "scope_payload": canonical_scope_payload(scope),
                    "scope_fingerprint": scope["scope_fingerprint"],
                },
            )
        ],
    )
    (book,) = run.ingest_tool_result(
        call_id="source",
        tool_name="source_fixture",
        drafts=[draft("5200", "book", source_authority=authority, semantic_role=role)],
    )
    refs = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            "quant_eval_formula": build_quant_handlers(
                SimpleNamespace(sql_repo=_Repo())
            )["quant_eval_formula"],
        },
        tool_defs=(_runtime_tool_def("quant_eval_formula"),),
        attribution_run=run,
    )
    return (
        run,
        runtime["quant_eval_formula"],
        {
            "housing": {
                "evidence_ref": refs.reference_for_evidence_id(housing.evidence_id)
            },
            "book": {"evidence_ref": refs.reference_for_evidence_id(book.evidence_id)},
        },
    )


async def _calculate(handler, formula, inputs, call_id):
    outcome = await handler(
        {
            "formulas": [{"formula": formula, "unit": "currency", "currency": "HKD"}],
            "extra_context": inputs,
        },
        call_id=call_id,
    )
    output = outcome.public_payload()
    assert "results" in output, output
    return output


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authority", "role"),
    [
        ("historical_profile", "observation"),
        ("user_current_turn", "observation"),
        ("current_run_live", "policy_threshold"),
    ],
)
async def test_trusted_unscoped_formula_remains_composable_when_split(authority, role):
    _, handler, inputs = _runtime(authority=authority, role=role)
    direct = await _calculate(handler, "housing-book-book", inputs, "direct")
    assert direct["results"][0]["ok"] is True
    intermediate = await _calculate(
        handler, "book+book", {"book": inputs["book"]}, "double"
    )
    assert intermediate["results"][0]["ok"] is True
    derived = next(
        item
        for item in intermediate["evidence"]
        if item["item"]["kind"] == "calculation"
    )
    chained = await _calculate(
        handler,
        "housing-doubled",
        {
            "housing": inputs["housing"],
            "doubled": {"evidence_ref": derived["model_ref"]},
        },
        "chained",
    )
    assert chained["results"][0]["ok"] is True, chained["results"][0]
    assert (
        chained["results"][0]["computed"]
        == direct["results"][0]["computed"]
        == "-1192.85"
    )
    assert chained["results"][0]["derived_scope"]["ledger_id"] == "ledger-composition"


@pytest.mark.asyncio
async def test_untrusted_observation_cannot_gain_authority_through_derivation():
    _, handler, inputs = _runtime(authority="current_run_live", role="observation")
    direct = await _calculate(handler, "housing-book", inputs, "direct")
    assert direct["results"][0]["error_code"] == "formula_scope_mismatch"
    intermediate = await _calculate(
        handler, "book+book", {"book": inputs["book"]}, "double"
    )
    if intermediate["results"][0]["ok"] is not True:
        assert intermediate["results"][0]["error_code"] == "formula_scope_mismatch"
        return
    derived = next(
        item
        for item in intermediate["evidence"]
        if item["item"]["kind"] == "calculation"
    )
    chained = await _calculate(
        handler,
        "housing-doubled",
        {
            "housing": inputs["housing"],
            "doubled": {"evidence_ref": derived["model_ref"]},
        },
        "chained",
    )
    assert chained["results"][0]["error_code"] == "formula_scope_mismatch"


@pytest.mark.parametrize(
    "unscoped_payload",
    [
        {
            "scope_kind": "formula_composition",
            "input_scopes": [],
            "unscoped_authorities": ["current_run_derivation"],
        },
        {
            "scope_kind": "formula_composition",
            "input_scopes": [],
            "unscoped_parameters": ["observation"],
        },
        {
            "scope_kind": "formula_composition",
            "input_scopes": [{"ledger_id": "foreign-ledger"}],
            "unscoped_authorities": ["historical_profile"],
        },
        {
            "scope_kind": "formula_composition",
            "input_scopes": [],
        },
    ],
    ids=["untrusted-authority", "ordinary-observation", "hidden-ledger", "no-proof"],
)
def test_unscoped_composition_cannot_claim_unproved_ledger_independence(
    unscoped_payload,
):
    ledger = scope_payload_with_fingerprint({"ledger_id": "ledger-composition"})
    unscoped = scope_payload_with_fingerprint(unscoped_payload)
    with pytest.raises(ValueError):
        formula_scope_payload([ledger, unscoped])


@pytest.mark.parametrize("ledger_ids", [(" ", "\t"), ("ledger-composition", " ")])
def test_whitespace_ledger_identity_cannot_enter_a_composition(ledger_ids):
    scopes = [
        scope_payload_with_fingerprint({"ledger_id": ledger_id, "period": str(index)})
        for index, ledger_id in enumerate(ledger_ids)
    ]
    with pytest.raises(ValueError, match="one ledger"):
        formula_scope_payload(scopes)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("authority", "role"),
    [("historical_profile", "observation"), ("current_run_live", "policy_threshold")],
)
async def test_unknown_scope_preserves_grouping_without_gaining_trust(authority, role):
    run, handler, inputs = _runtime(authority=authority, role=role)
    (unknown,) = run.ingest_tool_result(
        call_id="unscoped-source",
        tool_name="source_fixture",
        drafts=[
            EvidenceDraft(
                source="quant",
                source_authority="current_run_live",
                kind="fact",
                label="Unknown scope amount",
                display_value="HKD 100",
                quantity={
                    "decimal_value": Decimal("100"),
                    "dimension": "currency",
                    "canonical_unit": "HKD",
                    "currency": "HKD",
                    "measure": "cash_flow_amount",
                },
                source_revision="unknown-v1",
                locator="unknown",
            )
        ],
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
    unknown_ref = {
        "evidence_ref": references.reference_for_evidence_id(unknown.evidence_id)
    }
    direct = await _calculate(
        handler,
        "unknown+book+book",
        {"unknown": unknown_ref, "book": inputs["book"]},
        "direct",
    )
    assert direct["results"][0]["ok"] is True
    assert direct["results"][0]["derived_scope"] is None
    intermediate = await _calculate(
        handler, "book+book", {"book": inputs["book"]}, "double"
    )
    assert intermediate["results"][0]["ok"] is True
    derived = next(
        item
        for item in intermediate["evidence"]
        if item["item"]["kind"] == "calculation"
    )
    chained = await _calculate(
        handler,
        "unknown+doubled",
        {"unknown": unknown_ref, "doubled": {"evidence_ref": derived["model_ref"]}},
        "chained",
    )
    assert chained["results"][0]["ok"] is True, chained["results"][0]
    assert chained["results"][0]["computed"] == direct["results"][0]["computed"]
    assert chained["results"][0]["derived_scope"] is None
    total = next(
        item for item in chained["evidence"] if item["item"]["kind"] == "calculation"
    )
    mixed_ledger = await _calculate(
        handler,
        "housing-total",
        {"housing": inputs["housing"], "total": {"evidence_ref": total["model_ref"]}},
        "mixed-ledger",
    )
    assert mixed_ledger["results"][0]["error_code"] == "formula_scope_mismatch"


def test_discarding_unscoped_trust_still_authenticates_input_context():
    context = scope_payload_with_fingerprint(
        {
            "scope_kind": "formula_composition",
            "input_scopes": [],
            "unscoped_parameters": ["policy_threshold"],
        }
    )
    with pytest.raises(ValueError, match="fingerprint is invalid"):
        formula_evidence_scope_payload(
            [
                {
                    "semantic_role": "observation",
                    "source_authority": "current_run_live",
                },
                {
                    "semantic_role": "observation",
                    "source_authority": "current_run_derivation",
                    "scope_payload": canonical_scope_payload(context),
                    "scope_fingerprint": "0" * 64,
                },
            ]
        )
