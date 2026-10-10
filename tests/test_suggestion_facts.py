import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.application.services import suggestion_facts
from vestry.application.services.suggestion_facts import (
    compact_decision_view,
    decision_evidence_groups,
    decision_selection_view,
    research_facts,
    select_decision_groups,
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
    from vestry.agents.quant.evidence import extract_goal_evidence
    from vestry.attribution.contracts import DecimalExpressionFormulaRecord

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

    def ev(eid, label, value, metadata, kind="fact"):
        return SimpleNamespace(
            evidence_id=eid,
            tool_name="analysis_exec",
            kind=kind,
            label=label,
            display_value=value,
            metadata=metadata,
            quantity=None,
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
            {"analysis_value_kind": "simulation", "is_partial": True},
            "calculation",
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
    assert monthly["analysis_value_kind"] == "simulation"
    assert monthly["is_partial"] is True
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
        decision_selection_view(groups[0])["decision_context"]["goals"][0]["funding"]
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
    assumption = evidence_fact("assumed", analysis_value_kind="simulation")
    groups = decision_evidence_groups({"life": [root, assumption]})
    assert len(groups) == 1
    assert groups[0]["facts"][1]["analysis_value_kind"] == "simulation"


def test_compaction_preserves_every_observation_and_shared_scope():
    repeated = {"window": "current_partial", "original": "原始😀" * 40}
    view = {
        "observations": [
            {
                "value": str(i),
                "scope": repeated,
                "quantity": {
                    "decimal_value": str(i),
                    "measure": "cash",
                    "metric_id": "cash",
                    "currency": "HKD",
                    "canonical_unit": "HKD",
                },
            }
            for i in range(50)
        ],
        "scopes": {"s0": repeated},
    }
    packed = compact_decision_view(view)

    def expand(x):
        if isinstance(x, list):
            return [expand(v) for v in x]
        if not isinstance(x, dict):
            return x
        if set(x) == {"$ref"}:
            return expand(packed["shared"][x["$ref"]])
        return {k: expand(v) for k, v in x.items()}

    restored = expand(packed["data"])
    decoded = []
    for row in restored["observation_rows"]:
        item = dict(zip(restored["observation_columns"], row, strict=True))
        if item.get("quantity"):
            quantity = dict(
                zip(
                    restored["quantity_columns"],
                    restored["quantity_rows"][item["quantity"]["quantity_row"]],
                    strict=True,
                )
            )
            quantity.update(
                {
                    k: quantity.get(v)
                    for k, v in restored["quantity_column_aliases"].items()
                }
            )
            item["quantity"] = quantity
        decoded.append(item)
    assert decoded == view["observations"]
    assert restored["scopes"] == view["scopes"]
    assert len(json.dumps(packed)) < len(json.dumps(view))


@pytest.mark.asyncio
async def test_selection_assesses_whole_groups_once_and_ranks_globally():
    from vestry.infrastructure.clients.typesafe import ChoiceAnswer

    groups = decision_evidence_groups(
        {
            "life": [evidence_fact("a", {"goal_id": "g1"})],
            "professional": [evidence_fact("b", {"goal_id": "g2"})],
        }
    )
    calls = []

    async def evaluate(**kw):
        calls.append(kw)
        return SimpleNamespace(
            answers={
                key: ChoiceAnswer(
                    type="choice",
                    choice="high" if key == groups[1]["id"] else "worthwhile",
                    probabilities={
                        "high": 0.9 if key == groups[1]["id"] else 0.1,
                        "worthwhile": 0.1 if key == groups[1]["id"] else 0.9,
                        "none": 0.0,
                    },
                    confidence=0.9,
                )
                for key in kw["questions"]
            }
        )

    selected, judgments = await select_decision_groups(
        groups,
        as_of="2026-10-10",
        model="test",
        recently_sent_prompts=[],
        client=SimpleNamespace(evaluate=evaluate),
    )
    assert selected == [groups[1], groups[0]]
    assert len(calls) == 1
    assert set(calls[0]["state"]["decision_groups"]) == {g["id"] for g in groups}
    assert judgments[groups[1]["id"]]["choice"] == "high"


@pytest.mark.asyncio
async def test_overflow_is_explicit_and_never_sends_partial_group():
    groups = decision_evidence_groups(
        {"life": [evidence_fact("a", {"goal_id": "g"}, value="x" * 40000)]}
    )
    client = SimpleNamespace(evaluate=AsyncMock())
    with pytest.raises(suggestion_facts.TypeSafeError, match="Complete decision group"):
        await select_decision_groups(
            groups,
            as_of="2026-10-10",
            model="test",
            recently_sent_prompts=[],
            client=client,
        )
    client.evaluate.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_page_settles_sibling_before_return(monkeypatch):
    monkeypatch.setattr(suggestion_facts, "MAX_QUESTION_CONTEXT_BYTES", 10000)
    groups = decision_evidence_groups(
        {
            "life": [
                evidence_fact(str(i), {"goal_id": str(i)}, value="x" * 6000)
                for i in range(2)
            ]
        }
    )
    started, settled = asyncio.Event(), asyncio.Event()

    async def evaluate(**kw):
        if groups[0]["id"] in kw["questions"]:
            await started.wait()
            raise RuntimeError("offline")
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            settled.set()

    with pytest.raises(ExceptionGroup):
        await select_decision_groups(
            groups,
            as_of="2026-10-10",
            model="test",
            recently_sent_prompts=[],
            client=SimpleNamespace(evaluate=evaluate),
        )
    assert settled.is_set()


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
        analysis_value_kind="simulation",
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
    assert decision_selection_view(group)["decision_context"]["records"] == [context]


@pytest.mark.asyncio
async def test_group_budget_reserves_all_pages_before_provider_calls(monkeypatch):
    monkeypatch.setattr(suggestion_facts, "MAX_SELECTION_REQUESTS", 1)
    monkeypatch.setattr(suggestion_facts, "MAX_QUESTION_CONTEXT_BYTES", 10000)
    groups = decision_evidence_groups(
        {
            "life": [
                evidence_fact(str(i), {"goal_id": str(i)}, value="x" * 6000)
                for i in range(2)
            ]
        }
    )
    client = SimpleNamespace(evaluate=AsyncMock())
    with pytest.raises(suggestion_facts.TypeSafeError, match="request budget"):
        await select_decision_groups(
            groups,
            as_of="2026-10-10",
            model="test",
            recently_sent_prompts=[],
            client=client,
        )
    client.evaluate.assert_not_awaited()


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
