from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.application.services.suggestion_facts import (
    research_facts,
    select_fact_combinations,
)


def fact(index, text="A recorded event"):
    return {"id": f"f{index}", "label": text, "evidence_ids": [f"ev{index}"]}


def answer(choice):
    return SimpleNamespace(answers={"next": SimpleNamespace(choice=choice)})


@pytest.mark.asyncio
async def test_jev_selects_source_combinations_before_any_question_exists():
    facts = [fact(i) for i in range(6)]
    client = SimpleNamespace(
        evaluate=AsyncMock(
            side_effect=[
                answer("f2"),
                answer("f0"),
                answer("f4"),
                answer("none"),
                answer("f1"),
                answer("f5"),
                answer("none"),
                answer("none"),
            ]
        )
    )
    result = await select_fact_combinations(
        facts, path="life", as_of="2026-09-29", model="jev-test", client=client
    )
    assert result == [[facts[2], facts[0], facts[4]], [facts[1], facts[5]]]
    calls = client.evaluate.call_args_list
    assert calls[0].kwargs["state"]["combination"] == []
    assert calls[1].kwargs["state"]["combination"] == [facts[2]]
    assert all(call.kwargs["scenario"] == "chat_suggestion_facts" for call in calls)
    assert all("prompt" not in call.kwargs["state"] for call in calls)


@pytest.mark.asyncio
async def test_no_connection_is_not_replaced_by_a_fabricated_pair():
    client = SimpleNamespace(
        evaluate=AsyncMock(
            side_effect=[
                answer("f0"),
                answer("none"),
                answer("none"),
            ]
        )
    )
    assert (
        await select_fact_combinations(
            [fact(0), fact(1)],
            path="professional",
            as_of="2026-09-29",
            model="jev-test",
            client=client,
        )
        == []
    )


@pytest.mark.asyncio
async def test_all_fact_pages_participate_in_selection():
    facts = [fact(i, "x" * 7000) for i in range(3)]

    async def choose(**kwargs):
        candidates = kwargs["questions"]["next"].criteria
        selected = kwargs["state"]["combination"]
        return answer("none" if selected else next(iter(candidates)))

    client = SimpleNamespace(evaluate=AsyncMock(side_effect=choose))
    await select_fact_combinations(
        facts, path="life", as_of="2026-09-29", model="jev-test", client=client
    )
    seen = set().union(
        *(
            call.kwargs["questions"]["next"].criteria.keys() - {"none"}
            for call in client.evaluate.call_args_list
        )
    )
    assert seen == {"f0", "f1", "f2"}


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
