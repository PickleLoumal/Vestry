import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from vestry.application.services import suggestion_facts
from vestry.application.services.suggestion_facts import (
    research_facts,
    select_fact_combinations,
)
from vestry.infrastructure.clients import typesafe
from vestry.runtime.provider_credentials import provider_credentials_scope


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


@pytest.mark.asyncio
async def test_native_budget_and_batching_preserve_fact_coverage_and_provenance(
    monkeypatch,
):
    facts = [fact(i, '"' * 1800) for i in range(100)]
    requests = []
    active = peak = 0

    async def handle(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0)
            payload = json.loads(request.content)
            requests.append(payload)
            state_bytes = len(json.dumps(payload["state"], ensure_ascii=False).encode())
            sizes = [
                len(json.dumps(q, ensure_ascii=False).encode())
                for q in payload["questions"].values()
            ]
            assert state_bytes + max(sizes) <= 30_000
            assert state_bytes + sum(sizes) <= 60_000
            answers = {}
            for name, question in payload["questions"].items():
                options = question["criteria"]
                assert all(
                    isinstance(value, dict)
                    for key, value in options.items()
                    if key != "none"
                )
                choice = (
                    "none"
                    if len(payload["state"]["combination"]) >= 2
                    else next(key for key in options if key != "none")
                )
                answers[name] = {
                    "type": "choice",
                    "choice": choice,
                    "probabilities": {key: float(key == choice) for key in options},
                    "confidence": 1.0,
                }
            return httpx.Response(
                200,
                json={
                    "model": "jev-test",
                    "answers": answers,
                    "usage": {"input_tokens": 30, "output_tokens": 10},
                },
            )
        finally:
            active -= 1

    monkeypatch.setattr(typesafe, "record_ai_usage", AsyncMock())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        with provider_credentials_scope({"typesafe": "test-key"}):
            result = await select_fact_combinations(
                facts,
                path="life",
                as_of="2026-10-03",
                model="jev-test",
                client=typesafe.TypeSafeClient(http=http),
            )
        assert not http.is_closed
    assert result == [facts[start : start + 2] for start in range(0, 10, 2)]
    seen = {
        key
        for payload in requests
        for question in payload["questions"].values()
        for key in question["criteria"]
        if key != "none"
    }
    assert seen == {item["id"] for item in facts}
    assert any(len(payload["questions"]) > 1 for payload in requests)
    assert peak <= 4
    assert typesafe.record_ai_usage.await_count == len(requests)


@pytest.mark.asyncio
async def test_unfit_fact_is_rejected_before_any_page_is_sent():
    client = SimpleNamespace(evaluate=AsyncMock())
    with pytest.raises(typesafe.TypeSafeError, match="Source fact exceeds"):
        await select_fact_combinations(
            [fact(0), fact(1, '"' * 20000)],
            path="life",
            as_of="2026-10-03",
            model="jev-test",
            client=client,
        )
    client.evaluate.assert_not_awaited()


@pytest.mark.asyncio
async def test_selection_reuses_one_pool_and_closes_it_after_all_choices(monkeypatch):
    pools = []
    requests = []

    async def handle(request):
        requests.append(request)
        payload = json.loads(request.content)
        choices = payload["questions"]["next"]["criteria"]
        selected = payload["state"]["combination"]
        choice = "none" if len(selected) >= 2 else next(iter(choices))
        return httpx.Response(
            200,
            json={
                "model": "jev-test",
                "answers": {
                    "next": {
                        "type": "choice",
                        "choice": choice,
                        "probabilities": {key: float(key == choice) for key in choices},
                        "confidence": 1.0,
                    }
                },
                "usage": {"input_tokens": 30, "output_tokens": 10},
            },
        )

    create_pool = httpx.AsyncClient

    def pool(**kwargs):
        result = create_pool(**kwargs, transport=httpx.MockTransport(handle))
        pools.append(result)
        return result

    monkeypatch.setattr(suggestion_facts.httpx, "AsyncClient", pool)
    usage = AsyncMock()
    monkeypatch.setattr(typesafe, "record_ai_usage", usage)
    facts = [fact(i) for i in range(4)]
    with provider_credentials_scope({"typesafe": "test-key"}):
        result = await select_fact_combinations(
            facts, path="life", as_of="2026-10-03", model="jev-test"
        )
    assert result == [facts[:2], facts[2:]]
    assert len(requests) == usage.await_count == 5
    assert all(
        request.headers["authorization"] == "Bearer test-key" for request in requests
    )
    assert len(pools) == 1 and pools[0].is_closed


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout", "cancelled"])
async def test_failed_selection_settles_all_pages_before_closing_pool(
    monkeypatch, failure
):
    pools = []
    started = 0
    settled = 0
    both_started = asyncio.Event()

    async def handle(request):
        nonlocal started, settled
        started += 1
        if started == 2:
            both_started.set()
        try:
            await both_started.wait()
            if failure == "timeout" and any(
                "f0" in question["criteria"]
                for question in json.loads(request.content)["questions"].values()
            ):
                raise httpx.ReadTimeout("Synthetic timeout")
            await asyncio.Future()
        finally:
            assert not pools[0].is_closed
            settled += 1

    create_pool = httpx.AsyncClient

    def pool(**kwargs):
        result = create_pool(**kwargs, transport=httpx.MockTransport(handle))
        pools.append(result)
        return result

    monkeypatch.setattr(suggestion_facts.httpx, "AsyncClient", pool)
    with provider_credentials_scope({"typesafe": "test-key"}):
        task = asyncio.create_task(
            select_fact_combinations(
                [fact(i, "x" * 7000) for i in range(9)],
                path="life",
                as_of="2026-10-03",
                model="jev-test",
            )
        )
        await asyncio.wait_for(both_started.wait(), 1)
        if failure == "cancelled":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        else:
            with pytest.raises(ExceptionGroup) as exc:
                await asyncio.wait_for(task, 1)
            assert isinstance(exc.value.exceptions[0], typesafe.TypeSafeError)
    assert started == settled == 2
    assert len(pools) == 1 and pools[0].is_closed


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
