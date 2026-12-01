from types import SimpleNamespace

import pytest

from vestry.application.services.suggestion_facts import (
    decision_authoring_view,
    decision_evidence_groups,
    research_facts,
)


def test_facts_copy_source_records_with_provenance_not_researcher_interpretations():
    def evidence(eid, kind="fact"):
        return SimpleNamespace(
            kind=kind,
            evidence_id=eid,
            tool_name="ledger_transactions_query",
            label="Recorded dinner",
            display_value="100 HKD",
            quantity=None,
            metadata={
                "raw_fields": {
                    "transaction_id": "txn",
                    "description": "Dinner with friend",
                    "transaction_date": "2026-07-12",
                    "amount": "100",
                    "currency": "HKD",
                    "card_last4": "1234",
                }
            },
        )

    output = SimpleNamespace(
        document="Researcher invents a full-day outing",
        attribution=SimpleNamespace(
            evidence=[
                evidence("ev1"),
                evidence("ev2"),
                evidence("ev3", "calculation"),
            ]
        ),
    )
    projected = research_facts(output)
    assert len(projected) == 2
    assert projected[0]["evidence_ids"] == ["ev1", "ev2"]
    assert projected[0]["record"]["description"] == "Dinner with friend"
    assert "card_last4" not in projected[0]["record"]
    assert "full-day" not in str(projected)
    assert projected[1]["evidence_ids"] == ["ev3"]
    assert projected[1]["kind"] == "calculation"
    assert projected[1]["id"] != projected[0]["id"]


def test_aggregate_evidence_with_list_raw_fields_keeps_its_source_meaning():
    output = SimpleNamespace(
        attribution=SimpleNamespace(
            evidence=[
                SimpleNamespace(
                    kind="fact",
                    evidence_id="ev-total",
                    tool_name="ledger_query",
                    label="Recorded income",
                    display_value="0 HKD",
                    quantity=None,
                    metadata={
                        "raw_fields": ["total"],
                        "scope_payload": {
                            "start_date": "2026-09-01",
                            "end_date": "2026-09-29",
                            "category_range": {"include": ["Subscriptions"]},
                        },
                    },
                )
            ]
        )
    )
    projected = research_facts(output)
    assert projected[0]["label"] == "Recorded income"
    assert projected[0]["evidence_ids"] == ["ev-total"]
    assert projected[0]["period"]["start_date"] == "2026-09-01"
    assert projected[0]["scope"]["category_range"] == {"include": ["Subscriptions"]}


@pytest.mark.parametrize("state", ["active", "paused", "archived"])
def test_calculation_keeps_transitive_inputs_goal_state_and_simulation_assumptions(
    state,
):
    from decimal import Decimal

    from vestry.agents.quant.evidence import extract_goal_evidence
    from vestry.attribution.contracts import (
        CanonicalQuantity,
        DecimalExpressionFormulaRecord,
    )

    observation = extract_goal_evidence(
        {
            "goal": {
                "id": "goal-1",
                "lifecycle_state": state,
                "definition": {
                    "id": "rev-1",
                    "title": "Trip",
                    "purpose": "Travel reserve",
                    "priority": "high",
                    "factors": [],
                    "funding_plan": {
                        "currency": "HKD",
                        "target_amount": "110000",
                        "target_date": "2026-12-31",
                    },
                },
            }
        }
    )[0]

    def ev(eid, label, value, metadata, kind="fact", quantity=None):
        return SimpleNamespace(
            evidence_id=eid,
            tool_name="analysis_exec",
            kind=kind,
            label=label,
            display_value=value,
            metadata=metadata,
            quantity=quantity,
        )

    evidence = [
        ev("target", "Target", "110000 HKD", observation.metadata),
        ev(
            "assets",
            "Liquid assets",
            "102000 HKD",
            {"scope_payload": {"as_of": "2026-10-10"}},
        ),
        ev("gap", "Gap", "8000 HKD", {}, "calculation"),
        ev(
            "monthly",
            "Monthly allocation",
            "4000 HKD/month",
            {"period_is_partial": True},
            "calculation",
            quantity=CanonicalQuantity(
                decimal_value=Decimal("4000"),
                dimension="currency",
                canonical_unit="HKD",
                currency="HKD",
                per_unit="month",
                scenario_id="monthly-allocation",
            ),
        ),
    ]
    formulas = [
        DecimalExpressionFormulaRecord(
            formula_id="gap-formula",
            output_evidence_id="gap",
            input_evidence_ids=("target", "assets"),
            expression="x0 - x1",
        ),
        DecimalExpressionFormulaRecord(
            formula_id="monthly-formula",
            output_evidence_id="monthly",
            input_evidence_ids=("gap",),
            expression="x0 / 2",
        ),
    ]
    facts = research_facts(
        SimpleNamespace(
            attribution=SimpleNamespace(evidence=evidence, formulas=formulas)
        )
    )
    monthly = facts[-1]
    assert monthly["quantity"]["scenario_id"] == "monthly-allocation"
    assert monthly["period_is_partial"] is True
    assert monthly["goals"][0]["lifecycle_state"] == state
    assert monthly["goals"][0]["funding_plan"]["target_date"] == "2026-12-31"
    calculation = monthly["calculation"]
    assert [f["expression"] for f in calculation["formulas"]] == ["x0 / 2", "x0 - x1"]
    assert {v["evidence_id"]: v["value"] for v in calculation["inputs"]} == {
        "gap": "8000 HKD",
        "target": "110000 HKD",
        "assets": "102000 HKD",
    }
    assets = next(v for v in calculation["inputs"] if v["evidence_id"] == "assets")
    assert calculation["scopes"][assets["scope_ref"]] == {"as_of": "2026-10-10"}


def evidence_fact(eid, goal=None, **kwargs):
    return {
        "id": eid,
        "evidence_ids": [eid],
        "source": "goal_read",
        "label": eid,
        "value": "1000",
        **({"goal": goal} if goal else {}),
        **kwargs,
    }


def test_complete_goal_merges_paths_and_keeps_all_funding_bases():
    goal = {
        "goal_id": "g",
        "lifecycle_state": "paused",
        "funding": {
            "current_amount": "1000",
            "attributed_amount": "1000",
            "include_account_balance": False,
            "funding_account": {"current_balance": "31000"},
        },
    }
    life = [evidence_fact("balance", goal), evidence_fact("liquid", goal)]
    pro = [evidence_fact("attributed", goal), evidence_fact("threshold", goal)]
    groups = decision_evidence_groups({"life": life, "professional": pro})
    assert len(groups) == 1
    assert groups[0]["paths"] == ["life", "professional"]
    assert len(groups[0]["facts"]) == 4
    assert groups[0]["goals"] == [goal]
    assert (
        decision_authoring_view(groups[0])["decision_context"]["goals"][0]["funding"]
        == goal["funding"]
    )


def test_source_purchase_and_installment_payments_share_decision():
    source = evidence_fact(
        "source", record={"transaction_id": "t1", "installment_source_plan_ids": ["p"]}
    )
    payment = evidence_fact(
        "payment", record={"transaction_id": "t2", "installment_plan_id": "p"}
    )
    other = evidence_fact("other", record={"transaction_id": "t3"})
    groups = decision_evidence_groups(
        {"life": [source, other], "professional": [payment]}
    )
    financed = next(g for g in groups if g["subjects"] == ["installment:p"])
    assert {f["record"]["transaction_id"] for f in financed["facts"]} == {"t1", "t2"}
    assert len(groups) == 2


def test_simulation_input_is_owned_by_its_goal_decision():
    goal = {"goal_id": "g", "lifecycle_state": "active"}
    root = evidence_fact(
        "result",
        goal,
        calculation={"inputs": [{"evidence_id": "assumed"}], "formulas": []},
    )
    assumption = evidence_fact(
        "assumed", quantity={"scenario_id": "monthly-allocation"}
    )
    groups = decision_evidence_groups({"life": [root, assumption]})
    assert len(groups) == 1
    assert groups[0]["facts"][1]["quantity"]["scenario_id"] == "monthly-allocation"


def test_derived_goal_keeps_completed_contract_context_and_partial_period():
    from vestry.application.services.suggestion_facts import decision_authoring_view

    goal = {"goal_id": "g", "title": "Trip", "lifecycle_state": "paused"}
    context = {
        "entity_type": "installment",
        "source_record_key": "p",
        "status": "completed",
        "name": "Kyoto",
    }
    payment = evidence_fact("payment", record_context=context)
    status = evidence_fact("status", record_context=context, value="completed")
    projected = evidence_fact(
        "projection",
        goal,
        quantity={"scenario_id": "monthly-allocation"},
        calculation={
            "root_evidence_id": "projection",
            "formulas": [
                {
                    "formula_id": "formula",
                    "output_evidence_id": "projection",
                    "input_evidence_ids": ["payment"],
                    "expression": "x0 * 2",
                }
            ],
            "inputs": [
                {
                    "evidence_id": "payment",
                    "label": "Historical payment",
                    "value": "1000",
                    "record_context": context,
                    "period_state": "current_partial",
                    "quantity": {"temporal_scope": "2026-08-01/2026-10-10"},
                    "scope_ref": "s0",
                }
            ],
            "scopes": {"s0": {"as_of": "2026-10-10"}},
        },
    )
    groups = decision_evidence_groups({"life": [payment, status, projected]})
    group = next(g for g in groups if "goal:g" in g["subjects"])
    assert len(group["facts"]) == 3
    assert group["root_fact_ids"] == ["life:projection"]
    view = decision_authoring_view(group)
    assert view["decision_context"]["records"] == [context]
    assert view["decision_context"]["goals"][0]["lifecycle_state"] == "paused"
    assert (
        view["decision_context"]["period_coverage"][0]["period_state"]
        == "current_partial"
    )
    assert view["evidence"]["status"]["value"] == "completed"
    assert view["formulas"][0]["input_evidence_ids"] == ["payment"]
    assert decision_authoring_view(group)["decision_context"]["records"] == [context]


def test_occurrences_share_contract_but_keep_cash_and_debt_effects():
    contexts = [
        {
            "entity_type": "subscription",
            "source_record_key": f"occurrence-{i}",
            "source_id": "subscription-1",
            "due_date": date,
            "payment_effect": effect,
        }
        for i, (date, effect) in enumerate(
            [("2026-10-15", "debt_charge"), ("2026-11-15", "cash_payment")]
        )
    ]
    groups = decision_evidence_groups(
        {
            "life": [evidence_fact("a", record_context=contexts[0])],
            "professional": [evidence_fact("b", record_context=contexts[1])],
        }
    )
    assert len(groups) == 1
    assert groups[0]["subjects"] == ["subscription:subscription-1"]
    from vestry.application.services.suggestion_facts import decision_authoring_view

    assert decision_authoring_view(groups[0])["decision_context"]["records"] == contexts
