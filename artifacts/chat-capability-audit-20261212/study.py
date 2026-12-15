"""Offline diagnostic on synthetic inputs. Run from the repo root in venv with
VESTRY_TEST_POSTGRES_DSN pointing to an isolated test DB with migration 0130.
The programs are hand authored. No provider, user data or real ledger is used.
"""

import asyncio
import json
from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.verification import check_citation_draft
from vestry.orchestrator.tools.vql import native_vql_model_output, native_vql_preview
from vestry.runtime.loop.evidence_catalog import project_evidence_catalog
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.loop.source_evidence import TurnEvidenceReview
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program


# Opening cash is the balance at close on Dec 12.
# All remaining income and spending settle in cash this month. No fees or interest.
def exact_integer(raw):
    value = Decimal(raw)
    assert value == int(value)
    return int(value)


def schedule(rate, principal, due=29):
    balances = {}
    surplus, cash = 10000, 8000
    for i in range(1, 20):
        day = date(2026, 12, 12) + timedelta(days=i)
        flow = (3000 if day.day == 28 else 0) - (rate if 20 <= day.day <= 24 else 200)
        surplus += flow
        cash += flow - (principal if day.day == due else 0)
        balances[day.isoformat()] = cash
    return {
        "surplus": surplus,
        "cash": cash,
        "minimum": min(balances.values()),
        "low_date": min(balances, key=balances.get),
        "first_shortfall": next((d for d, v in balances.items() if v < 0), None),
    }


def oracle(rate, principal):
    result = schedule(rate, principal)
    return {k: result[k] for k in ("surplus", "cash")}


def revise(previous, changes):
    # Offline substitution for assumption-only programs.
    plan = Program.model_validate(previous.proofs[-1].canonical_payload["plan"])
    assert not (plan.queries or plan.reuse)
    assert all(x.kind == "assumption" for x in plan.inputs)
    assert changes.keys() <= {x.name for x in plan.inputs}
    return variant(plan.model_dump(mode="json"), changes)


def input_node(name, value, unit="HKD"):
    return {
        "name": name,
        "kind": "assumption",
        "value": str(value),
        "unit": unit,
        "label": name,
        "scenario_id": "example",
    }


def program(rate, principal):
    return {
        "inputs": [
            input_node("mtd", 10000),
            input_node("liquid", 8000),
            input_node("pay", 3000),
            input_node("away", 5, "day"),
            input_node("home", 14, "day"),
            input_node("daily", 200, "HKD/day"),
            input_node("travel", rate, "HKD/day"),
            input_node("principal", principal),
        ],
        "metrics": [
            {"name": "spend", "expression": "home * daily + away * travel"},
            {"name": "surplus", "expression": "mtd + pay - spend"},
            {"name": "cash", "expression": "liquid + pay - spend - principal"},
        ],
        "publish": {"surplus": "月末结余", "cash": "月末现金"},
    }


def variant(program, changes):
    p = deepcopy(program)
    for node in p["inputs"]:
        if node["name"] in changes:
            node["value"] = str(changes[node["name"]])
    return p


async def check(name, p, expected, prior=None):
    n = NativeRuntime(engine()[0], run_id=name)
    if prior:
        snapshot = prior.run.freeze()
        n.run.import_snapshot(
            snapshot, evidence_ids=tuple(e.evidence_id for e in snapshot.evidence)
        )
        n.proofs.extend(prior.proofs)
    published = await n.query(p)
    items = published.result["items"]
    actual = {
        k: exact_integer(v["rows"][0]["value"]["value"]) for k, v in items.items()
    }
    review = TurnEvidenceReview(n.run, None, None, n.persist)
    md = review.selected_answer()
    answer = (
        _compile_answer_for_delivery(
            draft=md, snapshot=n.run.freeze(), visibility="user"
        )
        if md
        else None
    )
    record = {
        "case": name,
        "expected": expected,
        "actual": actual,
        "selected": bool(md),
        "visible": answer.document.plain_text if md else None,
        "citation": check_citation_draft(md, n.run.freeze())["status"] if md else None,
        "proof": verify_answer_snapshot(
            answer, interaction_id=name, source_snapshots=tuple(n.proofs)
        ).status
        if md
        else None,
    }
    labels = {"surplus": "月末结余", "cash": "月末现金", "increase": "结余变动"}
    expected_lines = [
        f"{labels[k]}: {amount:,.2f} HKD" for k, amount in expected.items()
    ]
    record["correct"] = (
        actual == expected
        and bool(md)
        and sorted(answer.document.plain_text.split("\n\n")) == sorted(expected_lines)
    )
    print(record)
    return record, n, published


async def liquidity(due, rate=600, principal=4000):
    # Synthetic daily net events. ISO date is the fixture row identity.
    service, _ = engine()
    source = service.catalog.resolve("transaction")
    flows = dict.fromkeys(range(13, 32), -200)
    flows[12] = 8000
    flows.update(dict.fromkeys(range(20, 25), -rate))
    flows[due] -= principal
    flows[28] += 3000

    async def read(_):
        return {
            "query_scope": {"ledger_id": "L1", "as_of": "2026-12-12"},
            "items": [
                {
                    "transaction_id": f"2026-12-{d}",
                    "amount": str(amt),
                    "currency": "HKD",
                    "description": "net",
                    "account_id": "a1",
                }
                for d, amt in sorted(flows.items(), reverse=True)
            ],
        }

    service.catalog = Catalog([replace(source, execute=read)])
    native = NativeRuntime(service)
    receipt = await native.query(
        {
            "queries": [{"name": "flows", "domain": "transaction"}],
            "windows": [
                {
                    "name": "path",
                    "source": "flows",
                    "order_by": [{"field": "transaction_id"}],
                    "functions": [{"name": "balance", "op": "sum", "field": "amount"}],
                }
            ],
            "views": [
                {
                    "name": "days",
                    "source": "path",
                    "columns": ["transaction_id", "balance"],
                    "where": [
                        {"field": "transaction_id", "op": "gt", "value": "2026-12-12"}
                    ],
                }
            ],
        }
    )
    table = receipt.result["items"]["days"]
    balances = {
        r["transaction_id"]["value"]: exact_integer(r["balance"]["value"])
        for r in table["rows"]
    }
    expected = schedule(rate, principal, due)
    assert len(balances) == 19
    assert min(balances.values()) == expected["minimum"]
    assert balances["2026-12-31"] == expected["cash"]
    assert min(balances, key=balances.get) == expected["low_date"]
    assert (
        min((d for d, v in balances.items() if v < 0), default=None)
        == expected["first_shortfall"]
    )
    return dict(sorted(balances.items()))


async def main():
    results = []
    base = program(800, 0)
    first, prior, original = await check("A", base, oracle(800, 0))
    results.append(first)
    # Use the previous proof and replace one parameter.
    revised = revise(prior, {"travel": 600})
    second, current, newer = await check("B", revised, oracle(600, 0), prior)
    results.append(second)
    paid = revise(current, {"principal": 2000})
    third, after, latest = await check("C", paid, oracle(600, 2000), current)
    results.append(third)
    results.append(
        (await check("D", revise(after, {"travel": 800}), oracle(800, 2000), after))[0]
    )
    # Reuse two immutable results in a later run without re-keying either amount.
    delta = {
        "reuse": [
            {"name": k, "result_id": r.result["items"]["surplus"]["result_id"]}
            for k, r in [("old", original), ("new", newer)]
        ],
        "metrics": [{"name": "increase", "expression": "new - old"}],
        "publish": {"increase": "结余变动"},
    }
    results.append((await check("compare", delta, {"increase": 1000}, after))[0])
    for name, p in [
        ("stale_rate", variant(paid, {"travel": 800})),
        ("overlap", variant(paid, {"home": 19})),
        ("principal_as_expense", deepcopy(paid)),
        ("duplicate_subscription", deepcopy(paid)),
        ("wrong_cash_basis", deepcopy(paid)),
        ("swapped_labels", deepcopy(paid)),
    ]:
        if name == "principal_as_expense":
            p["metrics"][1]["expression"] += " - principal"
        if name == "duplicate_subscription":
            p["metrics"][0]["expression"] += " + quantity(300,'HKD')"
        if name == "wrong_cash_basis":
            p["metrics"][2]["expression"] = "mtd + pay - spend - principal"
        if name == "swapped_labels":
            p["publish"] = {"surplus": "月末现金", "cash": "月末结余"}
        record, _, _ = await check(name, p, oracle(600, 2000), current)
        results.append(record)
    # Same physical receipt, two projection sizes. Inspect semantic qualifiers.
    wire = native_vql_model_output(latest.result)
    mini = native_vql_preview(wire, 1600)
    cells = [x["rows"][0]["value"]["ref"] for x in mini["items"].values()]
    ids = [
        after.run.reference_index().evidence_for_reference(ref).evidence_id
        for ref in cells
    ]
    history = [
        {"type": "function_call", "name": "vql_query", "call_id": "read"},
        {"type": "function_call_output", "call_id": "read", "output": json.dumps(mini)},
    ]

    def projection(h):
        return project_evidence_catalog(
            after.run.freeze(), evidence_ids=ids, provider_input=h
        ).text

    catalog = {"before": projection([]), "after": projection(history), "preview": mini}
    assert all(x["correct"] for x in results[:5])
    assert not any(x["correct"] for x in results[5:])
    timing = {str(day): schedule(600, 4000, day) for day in (19, 29)}
    assert timing["19"]["cash"] == timing["29"]["cash"] == 1200
    assert timing["19"]["minimum"] == -1000 and timing["29"]["minimum"] == 1200
    boundary = []
    for rate, principal, expected_low in [
        (600, 3000, 0),
        (600, 3001, -1),
        (400, 4000, 0),
        (401, 4000, -5),
    ]:
        path = await liquidity(19, rate, principal)
        low = min(path.values())
        assert low == expected_low
        boundary.append({"travel": rate, "principal": principal, "minimum": low})
    data = {
        "boundary": boundary,
        "timing": timing,
        "vql_daily_cash": {str(day): await liquidity(day) for day in (19, 29)},
        "results": results,
        "program_C": paid,
        "catalog": catalog,
        "plan_in_private_proof": "plan" in after.proofs[-1].canonical_payload,
        "plan_in_public_receipt": "plan" in wire,
    }
    Path(__file__).with_name("results.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
