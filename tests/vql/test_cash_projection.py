"""Counterexamples from the December capability audit, through native VQL."""

from datetime import date
from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.application.services.vql import build_catalog
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.domain.cash_projection import (
    CashEvent,
    Projection,
    ProjectionBasis,
    project,
)
from vestry.orchestrator.tool_contract import ToolInputRepairError
from vestry.orchestrator.tools.vql import make_vql_read_tools
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.loop.source_evidence import (
    TurnEvidenceReview,
    current_turn_evidence_sources,
    persist_and_ingest_current_turn_evidence,
)


def scenario():
    return {
        "start_date": "2026-12-01",
        "as_of": "2026-12-12",
        "end_date": "2026-12-31",
        "currency": "HKD",
        "opening": {"opening_cash": "8000", "realized_net": "10000"},
        "events": [
            {
                "name": name,
                "kind": kind,
                "amount": amount,
                "posting_date": f"2026-12-{day}",
                "cash_date": f"2026-12-{day}",
            }
            for name, kind, amount, day in [
                ("salary", "income", 3000, 28),
                ("debt", "principal", 2000, 29),
                ("streaming", "expense", 300, 21),
            ]
        ],
        "daily": [
            {"name": "home", "rate": 200},
            {
                "name": "travel",
                "rate": 600,
                "start_date": "2026-12-20",
                "end_date": "2026-12-24",
            },
        ],
        "included": ["streaming"],
    }


def runtime():
    service, _ = engine()
    service.catalog = build_catalog(None)
    return NativeRuntime(service)


async def call(n, **args):
    tool, _ = make_vql_read_tools(n.engine, None)
    prepared = tool.runtime.prepare_arguments(args, n.context)
    return await tool.handler(prepared.handler_arguments)


def report(**overrides):
    plan = Projection.model_validate({**scenario(), **overrides})
    return project(
        plan,
        ProjectionBasis(
            currency=plan.currency, query_scope={}, **plan.opening.model_dump()
        ),
    )


@pytest.mark.parametrize(
    "rate,principal,day,low",
    [
        (600, 4000, 19, -1000),
        (600, 4000, 29, 1200),
        (600, 3000, 19, 0),
        (600, 3001, 19, -1),
        (400, 4000, 19, 0),
        (401, 4000, 19, -5),
    ],
)
def test_separate_cash_and_recognition_follow_an_independent_calendar(
    rate, principal, day, low
):
    data = scenario()
    data["daily"][1]["rate"] = rate
    data["events"][1].update(
        amount=principal, cash_date=f"2026-12-{day}", posting_date=f"2026-12-{day}"
    )
    result = report(**data)
    cash = 8000
    net = 10000
    assert len(result.days) == 19
    for i, row in enumerate(result.days, 13):
        assert row.date == date(2026, 12, i)
        flow = (3000 if i == 28 else 0) - (rate if 20 <= i <= 24 else 200)
        net += flow
        cash += flow - (principal if i == day else 0)
        assert row.surplus == net and row.cash_balance == cash
    assert result.summary.ending_cash == cash
    assert result.summary.ending_surplus == net
    assert result.summary.minimum_cash == low
    assert result.summary.minimum_date == date(2026, 12, 27 if day == 19 else 31)
    if low == 0:
        assert result.summary.first_shortfall is None
    if low == -1000:
        assert result.summary.first_shortfall == date(2026, 12, 24)


def test_dated_expenses_replace_discretionary_spending_without_moving_the_debit():
    data = scenario()
    data["events"][2].update(posting_date="2026-12-13", cash_date="2026-12-28")
    result = report(**data)
    assert [d.uncommitted_spend for d in result.days[:3]] == [0, 100, 200]
    assert result.days[0].net_change == -300 and result.days[0].cash_change == 0
    assert result.days[15].cash_change == 2500
    assert result.summary.ending_cash == 3200
    data.update(included=[], additional=["streaming"])
    assert report(**data).summary.ending_cash == 2900
    data["events"][2].update(exclude_from_ei=True)
    assert report(**data).summary.ending_surplus == 7200
    data["events"][2].update(cash_date=None)
    result = report(**data)
    assert result.summary.ending_surplus == 7200 and result.summary.ending_cash is None
    assert result.summary.first_shortfall is None and result.summary.issues
    data["settlements"] = [{"occurrence_key": "streaming", "cash_date": "2027-01-01"}]
    assert report(**data).summary.ending_cash == 3200


def test_conflicting_or_incomplete_coverage_never_becomes_a_prediction():
    data = scenario()
    with pytest.raises(ValueError, match="Overlapping"):
        report(daily=[*data["daily"], {**data["daily"][1], "name": "another"}])
    with pytest.raises(ValueError, match="cover every"):
        report(daily=data["daily"][1:])
    with pytest.raises(ValueError, match="membership"):
        report(additional=["streaming"])
    with pytest.raises(ValueError, match=r"Missing: .*streaming.*Remove: .*home"):
        report(included=[], additional=["home"])
    with pytest.raises(ValueError, match=r"Missing: .*streaming"):
        report(included=[])
    with pytest.raises(ValueError, match="unique name"):
        report(events=[*data["events"], data["events"][2]])
    with pytest.raises(ValueError, match="realized_net"):
        report(opening={"opening_cash": 10000})
    with pytest.raises(ValueError, match="outside future"):
        report(events=[{**data["events"][0], "posting_date": "2026-12-12"}])
    with pytest.raises(ValueError, match="outstanding"):
        report(settlements=[{"occurrence_key": "gone", "cash_date": "2026-12-23"}])


def test_one_posting_supersedes_duplicate_views_and_retains_distinct_equal_amounts():
    e = CashEvent(
        occurrence_key="s:12",
        kind="expense",
        amount="15",
        cash_date="2026-12-30",
        posting_date="2026-12-30",
        source="subscription",
        source_id="s",
    )
    actual = e.model_copy(
        update={
            "posted": True,
            "amount": Decimal(18),
            "source": "transaction",
            "source_id": "t",
        }
    )
    other = e.model_copy(update={"occurrence_key": "s2:12", "source_id": "s2"})
    plan = Projection.model_validate(
        {**scenario(), "opening": None, "events": [], "daily": [], "included": []}
    )

    def evaluate(*events):
        return project(
            plan,
            ProjectionBasis(
                currency="HKD",
                opening_cash=0,
                realized_net=0,
                events=events,
                query_scope={},
            ),
        )

    assert evaluate(e, actual, e, other) == evaluate(other, e, actual)
    assert evaluate(e, actual, e, other).summary.ending_cash == -33
    with pytest.raises(ValueError, match="Conflicting"):
        evaluate(e, e.model_copy(update={"amount": Decimal(25)}))


def query(params):
    return {
        "queries": [
            {
                "name": "plan",
                "domain": "financial",
                "view": "projection",
                "parameters": params,
            }
        ],
        "metrics": [
            {"name": "net", "expression": "plan.ending_surplus"},
            {"name": "liquid", "expression": "plan.ending_cash"},
        ],
        "publish": {"net": "zh", "liquid": "zh"},
    }


def verify(n, draft):
    answer = _compile_answer_for_delivery(
        draft=draft, snapshot=n.run.freeze(), visibility="user"
    )
    check = verify_answer_snapshot(
        answer, interaction_id=n.run.run_id, source_snapshots=tuple(n.proofs)
    )
    assert check.status == "passed", check.model_dump_json()[:1500]
    return answer.document.plain_text


async def test_labels_and_cash_basis_are_owned_before_delivery():
    n = runtime()
    program = query(scenario())
    result = await call(n, program=program)
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        result["published_fields"]
    )
    assert verify(n, draft) == "期末结余: 7,200.00 HKD\n\n期末现金: 3,200.00 HKD"
    program["publish"] = {"net": "期末现金", "liquid": "期末结余"}
    selected = await call(n, program=program)
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        selected["published_fields"]
    )
    assert verify(n, draft) == "期末结余: 7,200.00 HKD\n\n期末现金: 3,200.00 HKD"
    program["metrics"][1]["expression"] = "plan.realized_net"
    program["publish"] = {"liquid": "期末现金"}
    program.pop("outputs", None)
    selected = await call(n, program=program)
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        selected["published_fields"]
    )
    assert verify(n, draft) == "截至观察日净收支: 10,000.00 HKD"


async def test_shared_revision_across_turns_and_views_keeps_exact_user_input():
    n = runtime()
    data = scenario()
    data["daily"][1]["rate"] = 800
    debt = data["events"].pop(1)
    result = await call(n, program=query(data))
    net, cash = [result["items"][k] for k in ("net", "liquid")]
    assert [Decimal(i["rows"][0]["value"]["value"]) for i in [net, cash]] == [
        6200,
        4200,
    ]
    current = NativeRuntime(n.engine, run_id="updated")
    snap = n.run.freeze()
    current.run.import_snapshot(
        snap, evidence_ids=tuple(e.evidence_id for e in snap.evidence)
    )
    current.proofs.extend(n.proofs)
    sources = current_turn_evidence_sources(
        query="旅行日均改为 HKD 600",
        reporting_currency="HKD",
        ledger_id=None,
        automation_trigger_evidence=(),
    )
    await persist_and_ingest_current_turn_evidence(
        attribution_run=current.run,
        user_id="user",
        ledger_id=None,
        sources=sources,
        snapshot_sink=current.persist,
    )
    fact = current.run.freeze().evidence[-1]
    ref = current.run.handle_for_id(fact.evidence_id).model_reference

    async def revise(result, **kwargs):
        response = await call(
            current, revise=dict(result_id=result["result_id"], **kwargs)
        )
        assert "published_fields" not in response
        return response["items"]["selected"]

    rate = {"name": "travel", "unit": "HKD/day"}
    with pytest.raises(ToolInputRepairError):
        await revise(net, changes=[dict(**rate, ref=ref, value=800)])
    with pytest.raises(ToolInputRepairError, match="current user"):
        await revise(net, changes=[dict(**rate, ref=cash["rows"][0]["value"]["ref"])])
    b = await revise(net, changes=[dict(**rate, ref=ref)])
    assert (
        current.proofs[-1].canonical_arguments["source_bindings"]["travel"][
            "evidence_id"
        ]
        == fact.evidence_id
    )
    with pytest.raises(ToolInputRepairError, match="Superseded"):
        await revise(cash, add_events=[debt])
    c = await revise(b, add_events=[debt])
    d = await revise(c, changes=[dict(**rate, value=800)])
    alternate = await revise(b, branch=True, add_events=[{**debt, "amount": 4000}])
    early = await revise(
        alternate, settlements=[{"occurrence_key": "debt", "cash_date": "2026-12-19"}]
    )
    for item, expected in [
        (b, (7200, 5200)),
        (c, (7200, 3200)),
        (d, (6200, 2200)),
        (early, (7200, 1200)),
    ]:
        row = item["rows"][0]
        assert (
            tuple(Decimal(row[k]["value"]) for k in ("ending_surplus", "ending_cash"))
            == expected
        )
        verify(current, item["answer_token"])
    row = early["rows"][0]
    assert row["first_shortfall"]["value"] == "2026-12-24"
    assert Decimal(row["minimum_cash"]["value"]) == -1000
    assert Decimal(alternate["rows"][0]["minimum_cash"]["value"]) == 1200


async def test_one_capture_for_three_views_and_unknown_settlement_is_partial():
    n = runtime()
    data = scenario()
    data["events"][2]["cash_date"] = None
    p = query(data)
    p["queries"] += [
        {
            "name": name,
            "domain": "financial",
            "view": f"projection_{name}",
            "parameters": data,
        }
        for name in ("events", "days")
    ]
    p["outputs"] = ["plan", "net", "liquid", "events", "days"]
    result = await call(n, program=p)
    items = result["items"]
    assert "published_fields" not in result
    assert items["plan"]["availability"] == "partial"
    assert items["liquid"]["rows"][0]["value"]["value"] is None
    assert Decimal(items["net"]["rows"][0]["value"]["value"]) == 7200
    assert len(items["days"]["rows"]) == 19
    assert len(items["events"]["rows"]) == 3
    assert (
        len(
            [
                s
                for s in n.proofs[-1].canonical_payload["sources"]
                if s["producer"] == "financial.projection"
            ]
        )
        == 1
    )
    verify(n, items["plan"]["answer_token"] + "\n\n" + items["events"]["answer_token"])


async def test_numbers_only_projection_and_comparison_survive_reuse_and_verify():
    n = runtime()
    first = scenario()
    first["events"].pop(1)
    first["daily"][1]["rate"] = 800
    a = await call(n, domain="financial", view="projection", parameters=first)
    a = a["items"]["selected"]

    async def change(item, **args):
        receipt = await call(n, revise={"result_id": item["result_id"], **args})
        return receipt["items"]["selected"]

    def rate(value):
        return [{"name": "travel", "unit": "HKD/day", "value": value}]

    b = await change(a, changes=rate(600))
    c = await change(b, add_events=[scenario()["events"][1]])
    d = await change(c, changes=rate(800))
    review = TurnEvidenceReview(n.run, None, None, n.persist)

    async def publish(item, program):
        program["reuse"] = [
            {"name": name, "result_id": result["result_id"]}
            for name, result in item.items()
        ]
        receipt = await call(n, program=program)
        draft = review.selected_answer(receipt["published_fields"])
        return verify(n, draft)

    for item, net, cash in [
        (a, 6200, 4200),
        (b, 7200, 5200),
        (c, 7200, 3200),
        (d, 6200, 2200),
    ]:
        program = query(first)
        del program["queries"]
        assert (
            await publish({"plan": item}, program)
            == f"期末结余: {net:,.2f} HKD\n\n期末现金: {cash:,.2f} HKD"
        )

    delta = {
        "metrics": [
            {"name": "delta", "expression": "new.ending_surplus - old.ending_surplus"}
        ],
        "publish": {"delta": "结余变动"},
    }
    assert await publish({"old": a, "new": b}, delta) == "结余变动: 1,000.00 HKD"
    for expression in (
        "old.ending_cash + new.realized_net",
        "old.realized_net - new.ending_cash",
    ):
        delta["metrics"][0]["expression"] = expression
        with pytest.raises(ValueError, match="Recognized flows"):
            await publish({"old": a, "new": b}, delta)


async def test_only_selected_unsourced_premises_require_explanation():
    n = runtime()
    program = query(scenario())
    program["inputs"] = [
        {
            "name": "rate",
            "label": "Rate",
            "kind": "assumption",
            "value": 600,
            "unit": "HKD/day",
            "scenario_id": "unsourced",
        }
    ]
    program["metrics"].append(
        {"name": "total", "expression": "rate * quantity(5, 'day')"}
    )
    program["outputs"] = ["total", "net", "liquid"]
    assert (await call(n, program=program))["published_fields"]
    program["publish"] = {"total": "Total"}
    result = await call(n, program=program)
    assert "published_fields" not in result
    assert Decimal(result["items"]["total"]["rows"][0]["value"]["value"]) == 3000


def test_positive_reserve_uses_first_strict_breach_and_lowest_headroom():
    result = report(reserve=3800).summary
    assert result.minimum_cash == 8000 - 10 * 200 - 5 * 600
    assert result.first_shortfall == date(2026, 12, 24)
    assert result.reserve_headroom == -800
    assert report(reserve=3000).summary.first_shortfall is None
    data = scenario()
    data["events"][0]["cash_date"] = "2026-12-20"
    with pytest.raises(ValueError, match="before posting"):
        report(**data)


async def test_membership_can_change_without_reentering_cash_events():
    n = runtime()
    initial = await call(
        n, domain="financial", view="projection", parameters=scenario()
    )
    original = initial["items"]["selected"]

    async def change(item, **kwargs):
        result = await call(n, revise={"result_id": item["result_id"], **kwargs})
        return result["items"]["selected"]

    with pytest.raises(ToolInputRepairError, match="already settles"):
        await change(
            original,
            settlements=[{"occurrence_key": "debt", "cash_date": "2026-12-29"}],
        )
    with pytest.raises(ToolInputRepairError, match="already classified"):
        await change(original, included=["streaming"])
    outside = await change(original, additional=["streaming"])
    restored = await change(outside, included=["streaming"])
    for item, expected in [(original, 3200), (outside, 2900), (restored, 3200)]:
        assert Decimal(item["rows"][0]["ending_cash"]["value"]) == expected
        verify(n, item["answer_token"])


async def test_reused_selection_keeps_original_field_labels():
    n = runtime()
    initial = await call(n, program=query(scenario()))
    item = initial["items"]["net"]
    program = {
        "reuse": [{"name": "prior", "result_id": item["result_id"]}],
        "metrics": [{"name": "amount", "expression": "prior.value"}],
        "publish": {"amount": "期末现金"},
    }
    selected = await call(n, program=program)
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        selected["published_fields"]
    )
    assert verify(n, draft) == "期末结余: 7,200.00 HKD"
    program["publish"]["amount"] = "en"
    result = await call(n, program=program)
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        result["published_fields"]
    )
    assert verify(n, draft) == "Period surplus: 7,200.00 HKD"


async def test_projection_replay_rejects_altered_rate():
    import json

    from vestry.attribution.validation import validate_attribution

    n = runtime()
    receipt = await call(n, program=query(scenario()))
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        receipt["published_fields"]
    )
    answer = _compile_answer_for_delivery(
        draft=draft, snapshot=n.run.freeze(), visibility="user"
    )
    evidence = list(answer.attribution.evidence)
    i = next(
        i
        for i, e in enumerate(evidence)
        if e.structured and "arguments" in e.structured
    )
    altered = json.loads(json.dumps(evidence[i].structured))
    altered["arguments"]["plan"]["daily"][1]["rate"] = "800"
    evidence[i] = evidence[i].model_copy(update={"structured": altered})
    check = validate_attribution(
        document=answer.document,
        attribution=answer.attribution.model_copy(update={"evidence": tuple(evidence)}),
    )
    assert any(issue.code == "FORMULA_RESULT_MISMATCH" for issue in check.issues)


async def test_long_summary_only_binds_requested_evidence():
    from vestry.vql.results import CapturedSource

    relation = build_catalog(None).resolve("financial", "projection")
    plan = Projection.model_validate({**scenario(), "end_date": "2036-12-12"})
    data = await relation.execute(plan)
    captured = CapturedSource.capture(relation, plan.model_dump(mode="json"), data)
    observations = {}
    captured.bind(("financial", "projection"), relation, 0, observations)
    assert len(observations) == len(relation.columns) + 1
    assert len(data["days"]) > 3650


async def test_extra_payment_capacity_is_a_tight_bound_on_every_future_close():
    data = scenario()
    data["events"].pop(1)
    n = runtime()
    result = await call(n, domain="financial", view="projection_days", parameters=data)
    item = result["items"]["selected"]
    verify(n, item["answer_token"])
    for row in item["rows"]:
        day = row["date"]["value"]
        limit = int(Decimal(row["payment_capacity"]["value"]))
        assert limit == (3000 if day < "2026-12-28" else 5200)
        assert row["binding_date"]["value"] == (
            "2026-12-27" if day < "2026-12-28" else "2026-12-31"
        )
        for extra in (0, 1):
            debit = {
                "name": "extra",
                "kind": "principal",
                "amount": limit + extra,
                "posting_date": day,
                "cash_date": day,
            }
            trial = report(**{**data, "events": [*data["events"], debit]})
            assert trial.summary.minimum_cash == -extra
            if extra:
                assert all(
                    d.payment_capacity is d.binding_date is None for d in trial.days
                )
            else:
                assert trial.days[0].payment_capacity == 0
    assert report(**data, reserve=500).days[0].payment_capacity == 2500


async def test_version_identity_and_latest_selection_across_independent_reads():
    n = runtime()
    data = scenario()
    daily = data.pop("daily")
    data.pop("included")
    delivery = {"fields": ["ending_surplus", "ending_cash"], "language": "zh"}
    for view in ("projection_events", "projection", "projection_days"):
        await call(n, domain="financial", view=view, parameters=data)
    b = await call(
        n, revise={"daily": daily, "included": ["streaming"]}, deliver=delivery
    )
    selected = b["items"]["plan"]
    assert selected["scope"]["parent_result_id"]
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        b["published_fields"]
    )
    assert verify(n, draft) == "期末结余: 7,200.00 HKD\n\n期末现金: 3,200.00 HKD"
    c = await call(n, revise={"additional": ["streaming"]}, deliver=delivery)
    assert c["items"]["plan"]["scope"]["parent_result_id"] == selected["result_id"]
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        c["published_fields"]
    )
    assert verify(n, draft) == "期末结余: 6,900.00 HKD\n\n期末现金: 2,900.00 HKD"
    with pytest.raises(ToolInputRepairError, match="Superseded"):
        await call(
            n,
            revise={
                "result_id": b["items"]["plan"]["result_id"],
                "additional": ["streaming"],
            },
        )
    edit = {"changes": [{"name": "travel", "unit": "HKD/day", "value": 800}]}
    await call(n, revise={"result_id": selected["result_id"], "branch": True, **edit})
    with pytest.raises(ToolInputRepairError, match="one current"):
        await call(n, revise=edit)


async def test_delivery_validates_all_fields_and_never_inherits_a_selection():
    n = runtime()
    args = {"domain": "financial", "view": "projection", "parameters": scenario()}
    for fields in ([], ["ending_cash", "unknown_date"], ["ending_cash"] * 2):
        with pytest.raises(ToolInputRepairError):
            await call(n, **args, deliver={"fields": fields, "language": "zh"})
    assert not n.proofs
    await call(n, **args, deliver={"fields": ["ending_cash"], "language": "en"})
    result = await call(n, revise={"additional": ["streaming"]})
    assert "published_fields" not in result


async def test_reference_input_cannot_relabel_a_projection_amount():
    n = runtime()
    first = await call(n, domain="financial", view="projection", parameters=scenario())
    ref = first["items"]["selected"]["rows"][0]["ending_cash"]["ref"]
    result = await call(
        n,
        program={
            "inputs": [{"kind": "reference", "ref": ref, "name": "amount"}],
            "metrics": [{"name": "net", "expression": "amount"}],
            "publish": {"net": "期末结余"},
        },
    )
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        result["published_fields"]
    )
    assert verify(n, draft) == "期末现金: 3,200.00 HKD"


async def test_arithmetic_literals_are_exploratory_even_after_reuse():
    n = runtime()
    initial = await call(
        n,
        program={
            "metrics": [
                {
                    "name": "amount",
                    "expression": "quantity(10000, 'HKD') - quantity(2000, 'HKD')",
                }
            ],
            "publish": {"amount": "期末结余"},
        },
    )
    assert "published_fields" not in initial
    item = initial["items"]["amount"]
    assert "fact_token" not in item
    result = await call(
        n,
        program={
            "reuse": [{"name": "prior", "result_id": item["result_id"]}],
            "queries": query(scenario())["queries"],
            "metrics": [
                {"name": "total", "expression": "prior.value + plan.ending_surplus"}
            ],
            "publish": {"total": "期末结余"},
        },
    )
    assert "published_fields" not in result


def test_binding_close_is_forward_looking_with_earliest_tie_and_no_feasible_zero():
    data = scenario()
    data.update(daily=[], included=[], events=[data["events"][0]])
    path = report(**data, reserve=8000).days
    assert path[0].payment_capacity == 0
    assert path[0].binding_date == date(2026, 12, 13)
    assert path[-2].payment_capacity == 3000
    assert path[-2].binding_date == date(2026, 12, 30)
    # The pre-payment breach cannot be repaired by a later debit.
    failed = report(**data, reserve=8001).days
    assert all(d.payment_capacity is d.binding_date is None for d in failed)


async def test_observed_operand_does_not_authorize_embedded_hypothetical_money():
    n = runtime()
    program = query(scenario())
    program["metrics"] = [
        {
            "name": "adjusted",
            "expression": "plan.ending_surplus - quantity(2000, 'HKD')",
        },
        {"name": "copy", "expression": "adjusted * 1"},
    ]
    program["publish"] = {"copy": "结余"}
    result = await call(n, program=program)
    assert "published_fields" not in result
    assert "fact_token" not in result["items"]["copy"]
    assert Decimal(result["items"]["copy"]["rows"][0]["value"]["value"]) == 5200


async def test_native_delivery_is_atomic_and_uses_original_cells():
    n = runtime()
    args = {"domain": "financial", "view": "projection", "parameters": scenario()}
    result = await call(
        n,
        **args,
        deliver={
            "fields": ["ending_surplus", "ending_cash"],
            "language": "zh",
            "include_events": True,
        },
    )
    assert list(result["items"]) == ["plan", "plan_events"]
    assert len(n.proofs[-1].canonical_payload["sources"]) == 1
    review = TurnEvidenceReview(n.run, None, None, n.persist)
    fields = result["published_fields"]
    assert not review.selected_answer(fields[:-1])
    assert not review.selected_answer(fields[::-1])
    text = verify(n, review.selected_answer(fields))
    assert "期末结余: 7,200.00 HKD" in text
    assert "本金: 2,000.00 HKD" in text
    assert "2026-12-29" in text


async def test_comparison_publishes_complete_dates_including_verified_no_breach():
    n = runtime()
    queries = []
    for name, day in (("repay_19", "19"), ("repay_29", "29")):
        data = scenario()
        data["events"][1].update(
            amount=4000, posting_date=f"2026-12-{day}", cash_date=f"2026-12-{day}"
        )
        queries.append(
            {
                "name": name,
                "domain": "financial",
                "view": "projection",
                "parameters": data,
            }
        )
    result = await call(
        n,
        program={
            "queries": queries,
            "deliver": {
                "fields": [
                    "ending_cash",
                    "minimum_cash",
                    "minimum_date",
                    "first_shortfall",
                ],
                "language": "zh",
            },
        },
    )
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        result["published_fields"]
    )
    assert draft
    text = verify(n, draft)
    assert "2026-12-19" in text and "2026-12-29" in text
    assert "2026-12-24" in text and "2026-12-27" in text and "2026-12-31" in text
    assert "首次低于储备的日期: 无" in text and "null" not in text
    assert text.count("期末现金: 1,200.00 HKD") == 2


async def test_payment_test_replays_the_same_day_and_a_distinct_first_breach():
    data = scenario()
    data["events"].pop(1)
    data.update(reserve=500, payment_test={"payment_date": "2026-12-19", "excess": 1})
    n = runtime()
    result = await call(
        n,
        domain="financial",
        view="projection",
        parameters=data,
        deliver={
            "fields": [
                "payment_capacity",
                "binding_date",
                "minimum_at_capacity",
                "tested_payment",
                "tested_minimum",
                "tested_shortfall",
            ],
            "language": "zh",
        },
    )
    draft = TurnEvidenceReview(n.run, None, None, n.persist).selected_answer(
        result["published_fields"]
    )
    text = verify(n, draft)
    assert "2,500.00 HKD" in text and "2,501.00 HKD" in text and "499.00 HKD" in text
    assert "按上限支付后最低日末现金: 500.00 HKD" in text
    assert text.count("2026-12-27") == 2
    data["payment_test"]["excess"] = 350
    summary = report(**data).summary
    assert summary.tested_shortfall == date(2026, 12, 26)
    assert summary.binding_date == date(2026, 12, 27)
    assert summary.ending_cash == 5200


async def test_different_start_date_is_a_new_period_without_refresh():
    prior = runtime()
    data = scenario()
    await call(prior, domain="financial", view="projection", parameters=data)
    current = NativeRuntime(prior.engine, run_id="next")
    snapshot = prior.run.freeze()
    current.run.import_snapshot(
        snapshot, evidence_ids=tuple(e.evidence_id for e in snapshot.evidence)
    )
    current.proofs.extend(prior.proofs)
    data["start_date"] = "2026-12-05"
    selected = await call(
        current, domain="financial", view="projection", parameters=data
    )
    scope = selected["items"]["selected"]["scope"]
    assert scope["start_date"] == data["start_date"]
    assert not scope.get("parent_result_id")


async def test_later_turn_requires_explicit_fresh_basis_across_every_query_form():
    prior = runtime()
    data = scenario()
    original = await call(prior, domain="financial", view="projection", parameters=data)
    current = NativeRuntime(prior.engine, run_id="next")
    snapshot = prior.run.freeze()
    current.run.import_snapshot(
        snapshot, evidence_ids=tuple(e.evidence_id for e in snapshot.evidence)
    )
    current.proofs.extend(prior.proofs)
    data["daily"][1]["rate"] = 900
    for view in ("projection", "projection_days", "projection_events"):
        args = {"domain": "financial", "view": view, "parameters": data}
        for form in (args, {"program": {"queries": [dict(name="again", **args)]}}):
            with pytest.raises(ToolInputRepairError, match="fresh=true"):
                await call(current, **form)
    assert len(current.proofs) == 1
    changed = await call(
        current,
        revise={"changes": [{"name": "travel", "value": 900, "unit": "HKD/day"}]},
    )
    assert (
        changed["items"]["selected"]["scope"]["parent_result_id"]
        == original["items"]["selected"]["result_id"]
    )
    separate = await call(
        current,
        domain="financial",
        view="projection",
        parameters=scenario(),
        fresh=True,
    )
    assert not separate["items"]["selected"]["scope"].get("parent_result_id")


@pytest.mark.parametrize(
    "day,last",
    [("2024-02-05", 29), ("2026-02-10", 28), ("2026-12-12", 31), ("2026-04-29", 30)],
)
def test_calendar_month_owns_inclusive_boundaries(day, last):
    plan = Projection(as_of=day, currency="HKD")
    assert plan.start_date == date.fromisoformat(day).replace(day=1)
    assert plan.end_date == date.fromisoformat(day).replace(day=last)
    assert len(plan.calendar()) == last - plan.as_of.day
    assert Projection.model_validate(plan.model_dump(mode="json")) == plan
    with pytest.raises(ValueError, match="both inclusive"):
        Projection(as_of=day, currency="HKD", end_date=plan.end_date)


@pytest.mark.parametrize("graph", [False, True])
async def test_event_view_binds_only_the_authored_parameters(graph):
    n = runtime()
    request = {
        "domain": "financial",
        "view": "projection",
        "parameters": {"currency": "HKD", "as_of": "2026-12-12", "events": True},
    }
    delivery = {"fields": ["opening_cash"], "language": "zh", "include_events": True}
    args = (
        {"program": {"queries": [{"name": "current", **request}], "deliver": delivery}}
        if graph
        else {**request, "deliver": delivery}
    )
    with pytest.raises(ToolInputRepairError) as exc:
        await call(n, **args)
    prefix = ("program", "queries", 0) if graph else ()
    assert [e["loc"] for e in exc.value.details["errors"]] == [
        (*prefix, "parameters", "events")
    ]
    assert not n.proofs


async def test_unavailable_payment_test_cannot_publish_partial_results():
    n = runtime()
    result = await call(
        n,
        domain="financial",
        view="projection",
        parameters=scenario(),
        deliver={"fields": ["ending_cash", "payment_capacity"], "language": "zh"},
    )
    assert "published_fields" not in result


def test_capacity_and_above_limit_trial_are_distinct():
    data = scenario()
    data["events"].pop(1)
    data.update(reserve=500, payment_test={"payment_date": "2026-12-19"})
    summary = report(**data).summary
    assert summary.payment_capacity == 2500
    assert summary.minimum_at_capacity == 500
    assert (
        summary.tested_payment
        is summary.tested_minimum
        is summary.tested_shortfall
        is None
    )
    for excess in (0, -1):
        data["payment_test"]["excess"] = excess
        with pytest.raises(ValueError, match="excess"):
            report(**data)
    for excess in (Decimal("0.01"), Decimal(1), Decimal(350), Decimal(7000)):
        data["payment_test"]["excess"] = excess
        predicted = report(**data).summary
        booked = scenario()
        booked["events"][1].update(
            amount=2500 + excess, posting_date="2026-12-19", cash_date="2026-12-19"
        )
        actual = report(**booked, reserve=500).summary
        assert predicted.tested_minimum == actual.minimum_cash
        assert predicted.tested_shortfall == actual.first_shortfall
