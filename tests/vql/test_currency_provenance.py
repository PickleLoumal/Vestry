"""Native and reporting amounts retain distinct currency source coordinates."""

from copy import deepcopy

import pytest

from tests.support.vql_database import relational_session
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.agents.quant.models import NetWorthPosition
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.data_contract import columns_for_model
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.orchestrator.tool_runtime_handlers import _materialize_attributed_output
from vestry.vql.catalog import Catalog, Relation
from vestry.vql.coordinates import result_reference
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.parameters import Parameters
from vestry.vql.results import result_observations


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        (None, "SOURCE_CURRENCY_BOUND"),
        ("USD", "SOURCE_CURRENCY_MISMATCH"),
        ("missing", "SOURCE_CURRENCY_UNRESOLVED"),
    ],
)
async def test_currency_field_binding_survives_coding_transport_and_reuse(
    mutation,
    expected,
):
    async def read(_):
        return {
            "balance": {
                "currency": "HKD",
                "positions": [
                    {
                        "position_id": "account:a1",
                        "position_kind": "asset_balance",
                        "account_id": "a1",
                        "installment_id": None,
                        "name": "Cash",
                        "account_type": "asset",
                        "source_currency": "CNY",
                        "source_contribution": 100,
                        "currency": "HKD",
                        "asset_amount": 110,
                        "liability_amount": 0,
                        "net_worth_contribution": 110,
                        "is_liquid": True,
                        "debt_class": None,
                        "included_in_liquid_assets": True,
                    }
                ],
            },
        }

    service = DomainQueryEngine(
        Catalog(
            [
                Relation(
                    domain="financial",
                    view="positions",
                    producer="quant.balance",
                    parameters=Parameters,
                    execute=read,
                    extractors=(extract_balance_evidence,),
                    rows="balance.positions",
                    keys=("position_id",),
                    meaning="Balance positions",
                    columns=columns_for_model(NetWorthPosition),
                    default_columns=("name", "asset_amount"),
                )
            ]
        ),
        session_scope=relational_session,
    )
    bundle = await service.execute(
        {"queries": [{"name": "positions", "domain": "financial", "view": "positions"}]}
    )
    # Apply a different projection by reusing immutable source nodes.
    from vestry.vql.contracts import Program

    reused = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {
                    "reuse": [
                        {
                            "name": "previous",
                            "result_id": bundle["items"]["positions"]["result_id"],
                        }
                    ],
                    "views": [
                        {
                            "name": "currencies",
                            "source": "previous",
                            "columns": [
                                "source_contribution",
                                "asset_amount",
                            ],
                        }
                    ],
                }
            ),
            reused={"previous": (bundle, "positions")},
        )
    )
    captured = materialize_tool_evidence(
        "vql",
        reused,
        ToolEvidenceSpec(
            extractors=(result_observations,),
        ),
    )
    run = AttributionRun.open(run_id="currency-test", session_id="currency-session")
    _materialize_attributed_output(
        attribution_run=run,
        call_id="query",
        tool_name="vql",
        output=captured.payload,
        drafts=captured.drafts,
    )
    root = next(e for e in run.freeze().evidence if e.metadata.get("vql_result"))
    answer = AnswerAttributor.compile_results(
        references=(result_reference(root.metadata["vql_result"]["presentation_id"]),),
        evidence=run.freeze(),
    )
    # The answer was published from the original source. Verify it against a
    # changed persisted proof; removing a locator before publication would
    # instead test the producer's source-existence contract.
    payload = deepcopy(reused)
    source = payload["sources"][0]["data"]["balance"]["positions"][0]
    if mutation == "missing":
        del source["source_currency"]
    elif mutation is not None:
        source["source_currency"] = mutation
    proof = ToolResultSnapshot.capture(
        interaction_id=run.run_id,
        run_id=run.run_id,
        session_id=run.session_id,
        user_id="u",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=payload,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id=run.run_id, source_snapshots=(proof,)
    )
    native = next(
        e for e in run.freeze().evidence if e.label == "Cash source contribution"
    )
    native_result = next(
        e for e in checked.evidence if e.evidence_id == native.evidence_id
    )
    assert expected in {check.code for check in native_result.checks}
    assert checked.status == ("passed" if mutation is None else "failed")
    assert native.quantity.currency == "CNY"
    converted = next(e for e in run.freeze().evidence if e.label == "Cash asset amount")
    assert converted.quantity.currency == "HKD"


@pytest.mark.asyncio
async def test_position_subjects_remain_distinct_from_owner_and_related_account():
    """Equal positions on one card are different subjects, not ledger totals."""
    from tests.support.vql_publication import NativeRuntime, returned_item

    subjects = ("account:card", "installment:first", "installment:second")

    async def read(_):
        return {
            "query_scope": {
                "ledger_id": "ledger-owner",
                "entity_scope": "ledger:ledger-owner",
                "as_of": "2026-10-25",
            },
            "balance": {
                "currency": "HKD",
                "positions": [
                    {
                        "position_id": subject,
                        "position_kind": "card_debt"
                        if subject.startswith("account:")
                        else "installment_commitment",
                        "account_id": "card",
                        "installment_id": None
                        if subject.startswith("account:")
                        else subject.split(":", 1)[1],
                        "name": subject,
                        "account_type": "credit_card",
                        "source_currency": "CNY",
                        "source_contribution": -100,
                        "currency": "HKD",
                        "asset_amount": 0,
                        "liability_amount": 110,
                        "net_worth_contribution": -110,
                        "is_liquid": False,
                        "debt_class": None,
                        "included_in_liquid_assets": False,
                    }
                    for subject in subjects
                ],
            },
        }

    native = NativeRuntime(
        DomainQueryEngine(
            Catalog(
                [
                    Relation(
                        domain="financial",
                        view="positions",
                        producer="quant.balance",
                        parameters=Parameters,
                        execute=read,
                        extractors=(extract_balance_evidence,),
                        rows="balance.positions",
                        keys=("position_id",),
                        meaning="Balance positions",
                        columns=columns_for_model(NetWorthPosition),
                        default_columns=("name", "liability_amount"),
                    )
                ]
            ),
            session_scope=relational_session,
        )
    )
    publication = await native.query(
        {"queries": [{"name": "p", "domain": "financial", "view": "positions"}]}
    )
    index = native.run.reference_index()
    for row in returned_item(publication, "p")["rows"]:
        subject = row["position_id"]["value"]
        for field in (
            "source_contribution",
            "asset_amount",
            "liability_amount",
            "net_worth_contribution",
        ):
            source = index.evidence_for_reference(row[field]["ref"])
            assert source.quantity.entity_scope == subject
            assert source.quantity.semantic_key.entity_id == subject
            assert source.metadata["account_id"] == "card"
            assert source.metadata["scope_payload"]["ledger_id"] == "ledger-owner"
    assert len(native.proofs) == 1
