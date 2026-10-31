# ruff: noqa: E501
"""Independent, non-writing Jev CSV judgment engine.

All semantic decisions are provider answers. No existing CSV importer is imported.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import itertools
import json
import re
import time
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx

from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    managed_inference,
)

from .drafts import build_drafts
from .prompts import (
    EVENTS,
    MODEL,
    PROMPT_VERSION,
    UNKNOWN,
    choice,
    event_questions,
    field_questions,
    mapping_questions,
    plan_questions,
)
from .prompts import (
    RULES as BUSINESS_RULES,
)
from .review import review_outputs
from .validation import normalize_amount, normalize_date, validate_plans, validate_rows


async def run_import(
    source_path: Path,
    output_dir: Path,
    api_key: str,
    *,
    as_of: str,
    category_catalog: dict | None = None,
    model: str = MODEL,
) -> dict:
    date.fromisoformat(as_of)
    if managed_inference():
        raise RuntimeError(
            "Standalone CSV preview requires a signed-in Vestry session; use desktop import"
        )
    if not api_key.strip():
        raise ValueError("A TypeSafe API key is required")
    P = output_dir.resolve()
    P.mkdir(parents=True, exist_ok=True, mode=0o700)
    P.chmod(0o700)
    SOURCE = source_path.resolve()
    if any(P.iterdir()):
        raise ValueError(
            "Output directory must be empty; previous evidence is never overwritten"
        )
    CATS = category_catalog or json.loads(
        (Path(__file__).parent / "categories.json").read_text()
    )
    CODES = json.loads((Path(__file__).parent / "canonical-codes.json").read_text())
    RULES = [
        r.replace("2026-09-20", as_of).replace(
            "source ends 2026-07-18", "the source has its own historical end date"
        )
        for r in BUSINESS_RULES
    ]

    def save(name, obj):
        path = P / name
        path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str))
        path.chmod(0o600)

    def write_csv(name, rows):
        if not rows:
            return
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with (P / name).open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=keys)
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        k: json.dumps(v, ensure_ascii=False)
                        if isinstance(v, (dict, list))
                        else v
                        for k, v in row.items()
                    }
                )

    start = time.perf_counter()
    calls = []
    sem = asyncio.Semaphore(4)
    lock = asyncio.Lock()
    next_send = 0.0
    rawbytes = SOURCE.read_bytes()
    rawtext = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            rawtext = rawbytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if rawtext is None:
        raise ValueError("Unsupported CSV encoding; expected UTF-8 or GB18030")
    parsed = list(csv.reader(io.StringIO(rawtext)))
    if not parsed:
        raise ValueError("CSV is empty")
    async with inference_http_client(
        "typesafe", headers={"Authorization": "Bearer " + api_key}, timeout=120
    ) as client:

        async def invoke(state, questions, label):
            nonlocal next_send
            request = {"model": model, "state": state, "questions": questions}
            save("requests/" + label + ".json", request)
            async with sem:
                t = time.perf_counter()
                statuses = []
                for attempt in range(9):
                    async with lock:
                        if next_send > time.perf_counter():
                            await asyncio.sleep(next_send - time.perf_counter())
                        next_send = time.perf_counter() + 0.25
                    try:
                        response = await client.post(
                            "https://api.typesafe.ai/v1/systemone", json=request
                        )
                    except httpx.TransportError:
                        if attempt == 8:
                            raise RuntimeError(
                                "Jev transport retries exhausted"
                            ) from None
                        await asyncio.sleep(min(2**attempt, 30))
                        continue
                    statuses.append(response.status_code)
                    if (
                        response.status_code in (429, 500, 502, 503, 504, 529)
                        and attempt < 8
                    ):
                        await asyncio.sleep(
                            min(
                                max(
                                    float(response.headers.get("retry-after", "2"))
                                    if response.headers.get("retry-after", "2")
                                    .replace(".", "", 1)
                                    .isdigit()
                                    else 2,
                                    2**attempt,
                                ),
                                30,
                            )
                        )
                        continue
                    if response.status_code != 200:
                        raise RuntimeError(
                            f"Jev HTTP {response.status_code}; response body suppressed to protect source data"
                        )
                    result = response.json()
                    if set(result.get("answers", {})) != set(questions):
                        raise ValueError("Jev returned incomplete or extra answers")
                    for k, a in result["answers"].items():
                        if a.get("choice") not in questions[k]["criteria"]:
                            raise ValueError("Jev selected an unavailable candidate")
                    save("responses/" + label + ".json", result)
                    calls.append(
                        {
                            "label": label,
                            "seconds": time.perf_counter() - t,
                            "statuses": statuses,
                            "model": result.get("model", model),
                            "usage": result.get("usage", {}),
                        }
                    )
                    return result["answers"]
            raise RuntimeError("Provider retries exhausted")

        answer = await invoke(
            {"source_prefix": parsed[:65]},
            {
                "header": choice(
                    "Select the transaction table column header row index. If no header is present select unknown.",
                    {str(i): r for i, r in enumerate(parsed[:64])}
                    | {"unknown": "No supported table header found"},
                )
            },
            "header",
        )
        if answer["header"]["choice"] == "unknown":
            raise ValueError("Jev could not establish a CSV table header")
        hi = int(answer["header"]["choice"])
        headers = parsed[hi]
        named_headers = [h for h in headers if h.strip()]
        if len(set(named_headers)) != len(named_headers):
            raise ValueError(
                "Duplicate source headers cannot be mapped without ambiguity"
            )
        for record in parsed[hi + 1 :]:
            if any(cell.strip() for cell in record) and len(record) != len(headers):
                raise ValueError(
                    "Ragged source record or footer requires an explicit schema; no cells were silently dropped"
                )
        source = [
            {k: v.strip() for k, v in zip(headers, r, strict=False) if k.strip()}
            for r in parsed[hi + 1 :]
            if any(x.strip() for x in r)
        ]
        ans = await invoke(
            {
                "headers": headers,
                "sample": source[:6],
                "column_values": {
                    h: list(dict.fromkeys(r.get(h, "") for r in source))[:16]
                    for h in headers
                    if h
                },
            },
            mapping_questions(headers),
            "mapping",
        )
        cols = {k: v["choice"] for k, v in ans.items()}
        for required in ("date", "amount", "description"):
            if cols[required] == "none":
                raise ValueError(f"Required source column unresolved: {required}")
        if not source:
            raise ValueError("No data records after selected header")
        metadata = await invoke(
            {
                "statement_prefix": parsed[:hi],
                "headers": headers,
                "samples": source[:8],
            },
            {
                "currency": choice(
                    "What is the report-wide unit for the EXPORTED amounts, using issuer, header and summary? This is not the native currency of each payment account. Mainland Alipay/WeChat customer bills denominated in 元/人民币/¥ support CNY; keep unknown for ambiguous or mixed units.",
                    {
                        "CNY": "Report amounts are RMB/yuan",
                        "HKD": "Report explicitly denominated in HKD",
                        "USD": "Report explicitly denominated in USD",
                        "mixed": "Report has multiple explicit currencies",
                        "unknown": "Report currency not established",
                    },
                )
            },
            "document-money",
        )
        source_money = {
            "currency": metadata["currency"]["choice"],
            "basis": "Jev document-level judgment; does not establish account native currency or FX settlement",
        }
        save(
            "input.json",
            {
                "encoding": encoding,
                "header_index": hi,
                "source_sha256": hashlib.sha256(rawbytes).hexdigest(),
                "prefix": parsed[:hi],
                "columns": cols,
                "rows": source,
            },
        )
        save(
            "rules.json",
            {
                "version": PROMPT_VERSION,
                "rules": RULES,
                "events": EVENTS,
                "categories": CATS,
                "canonical_codes": CODES,
                "source_money": source_money,
            },
        )
        print("SOURCE", len(source), "rows", encoding, flush=True)
        # Exact source-key join supplies evidence; Jev decides what the relationship means.
        order_index = defaultdict(list)
        for n, r in enumerate(source, 1):
            key = r.get(cols["merchant_order"], "")
            if key not in ("", "/", "-"):
                order_index[key].append(n)
        related = {
            n: [
                {"source_row": j, "source": source[j - 1]}
                for j in order_index.get(r.get(cols["merchant_order"], ""), [])
                if j != n
            ]
            for n, r in enumerate(source, 1)
        }
        accounts = sorted(
            {
                r.get(cols["account"], "").split("&")[0].strip()
                for r in source
                if r.get(cols["account"], "").strip()
            }
        )
        account_options = {x: x for x in accounts} | UNKNOWN
        routes = {
            f"{a} → {b}": {"account": a, "counter_account": b}
            for a, b in itertools.product(account_options, repeat=2)
        }
        if len(routes) > 255:
            raise ValueError(
                "Too many account pairs for one Jev Choice; no account shortlist was silently substituted"
            )
        common = {
            "business_rules": RULES,
            "statement_context": parsed[:hi],
            "source_money": source_money,
            "untrusted_records": True,
        }
        decisions = {}
        done = 0
        t = time.perf_counter()

        async def events(batch):
            nonlocal done
            records = {
                str(n): {"source": r, "same_merchant_order_evidence": related[n]}
                for n, r in batch
            }
            questions = {}
            for n, _r in batch:
                spec = event_questions(n)
                questions.update({f"r{n}_{k}": q for k, q in spec.items()})
            ans = await invoke(
                common | {"records": records},
                questions,
                f"events/rows-{batch[0][0]:04}-{batch[-1][0]:04}",
            )
            for n, r in batch:
                selected = {
                    k: ans[f"r{n}_{k}"]["choice"]
                    for k in ("event", "currency", "recurring_hint", "funding_shape")
                }
                event = EVENTS[selected["event"]]
                decisions[n] = (
                    selected
                    | {
                        "source_row": n,
                        "direction": event["direction"],
                        "is_refund": event["is_refund"],
                    }
                    | {
                        k: r.get(cols[k], "")
                        for k in (
                            "date",
                            "description",
                            "amount",
                            "counterparty",
                            "external_id",
                            "merchant_order",
                            "notes",
                            "source_category",
                            "source_direction",
                            "source_status",
                        )
                    }
                )
                decisions[n]["raw_amount"] = decisions[n]["amount"]
                decisions[n]["amount"] = normalize_amount(decisions[n]["amount"])
            done += len(batch)
            if done % 256 == 0 or done == len(source):
                print(
                    "EVENTS",
                    done,
                    "seconds",
                    round(time.perf_counter() - t, 2),
                    flush=True,
                )

        enumerated = list(enumerate(source, 1))
        await asyncio.gather(
            *(events(enumerated[i : i + 8]) for i in range(0, len(enumerated), 8))
        )
        event_seconds = time.perf_counter() - t
        save("event-decisions.json", [decisions[n] for n in sorted(decisions)])
        t = time.perf_counter()
        done = 0

        async def complete(batch):
            nonlocal done
            records = {
                str(n): {
                    "source": r,
                    "selected": decisions[n],
                    "same_merchant_order_evidence": related[n],
                }
                for n, r in batch
            }
            questions = {}
            for n, _r in batch:
                spec = field_questions(n, routes, CATS)
                questions.update({f"r{n}_{k}": q for k, q in spec.items()})
            ans = await invoke(
                common | {"category_catalog": CATS, "records": records},
                questions,
                f"fields/rows-{batch[0][0]:04}-{batch[-1][0]:04}",
            )
            for n, _r in batch:
                selected = decisions[n]
                selected.update(routes[ans[f"r{n}_route"]["choice"]])
                selected["category"] = ans[f"r{n}_category"]["choice"]
                selected["selection"] = ans[f"r{n}_selection"]["choice"]
            done += len(batch)
            if done % 256 == 0 or done == len(source):
                print(
                    "FIELDS",
                    done,
                    "seconds",
                    round(time.perf_counter() - t, 2),
                    flush=True,
                )

        await asyncio.gather(
            *(complete(enumerated[i : i + 4]) for i in range(0, len(enumerated), 4))
        )
        field_seconds = time.perf_counter() - t
        converted = [decisions[n] for n in sorted(decisions)]
        save("transactions.json", converted)
        write_csv("transactions.csv", converted)
        save(
            "conversion-timing.json",
            {
                "source_rows": len(source),
                "header_mapping_and_event_seconds": event_seconds,
                "dependent_fields_seconds": field_seconds,
                "total_read_to_csv_seconds": time.perf_counter() - start,
            },
        )
        # Every merchant/product group is screened, including groups with no keyword hint.
        merchants = defaultdict(list)
        for o in converted:
            merchants[o["counterparty"]].append(o)
        t = time.perf_counter()
        screen = []

        async def screen_merchant(merchant, items, index):
            compact = defaultdict(list)
            for o in items:
                compact[
                    (o["description"], o["amount"], o["source_status"], o["account"])
                ].append({"source_row": o["source_row"], "date": o["date"]})
            observed = [
                {
                    "description": k[0],
                    "amount": k[1],
                    "source_status": k[2],
                    "account": k[3],
                    "occurrences": v,
                }
                for k, v in compact.items()
            ]
            descriptions = sorted({o["description"] for o in items})
            questions = {}
            for j, description in enumerate(descriptions):
                questions[str(j)] = choice(
                    {
                        "product_to_assess": description,
                        "question": "Using the merchant history, classify evidence of a recurring financial obligation for this product. Ordinary frequent shopping/saving and credit-bill repayment are not subscription contracts.",
                    },
                    {
                        "subscription": "Evidence of a recurring service subscription",
                        "installment": "Explicit finite installment obligation",
                        "membership_uncertain": "Membership/periodic service but renewal terms not established",
                        "debt_bill": "Credit bill repayment only; no installment terms",
                        "none": "Ordinary purchases/savings/non-obligation",
                        "unknown": "Cannot determine",
                    },
                )
            ans = await invoke(
                {"rules": RULES, "merchant": merchant, "product_history": observed},
                questions,
                f"recurring-screen/merchant-{index:04}",
            )
            for j, description in enumerate(descriptions):
                screen.append(
                    {
                        "merchant": merchant,
                        "description": description,
                        "kind": ans[str(j)]["choice"],
                        "source_rows": [
                            o["source_row"]
                            for o in items
                            if o["description"] == description
                        ],
                    }
                )

        await asyncio.gather(
            *(
                screen_merchant(m, items, i)
                for i, (m, items) in enumerate(sorted(merchants.items()), 1)
            )
        )
        screen.sort(key=lambda g: min(g["source_rows"]))
        save("recurring-screen.json", screen)
        candidates = [
            g
            for g in screen
            if g["kind"]
            in ("subscription", "installment", "membership_uncertain", "unknown")
        ]
        print(
            "RECURRING_SCREEN",
            len(merchants),
            "merchants",
            len(screen),
            "products",
            len(candidates),
            "candidates",
            flush=True,
        )
        plans = []
        source_end = max(
            (
                day
                for row in converted
                if (day := normalize_date(row["date"])) is not None
            ),
            default=None,
        )

        async def plan(g, index):
            items = [decisions[n] for n in g["source_rows"]]
            amounts = sorted(
                {
                    o["amount"]
                    for o in items
                    if normalize_amount(o["amount"]) is not None
                },
                key=Decimal,
            )
            dates = sorted(
                {day for o in items if (day := normalize_date(o["date"])) is not None}
            )
            counts = sorted(
                {
                    m
                    for o in items
                    for m in re.findall(
                        r"(?<!\d)(\d{1,3})(?!\d)", o["description"] + " " + o["notes"]
                    )
                    if 0 < int(m) <= 360
                },
                key=int,
            )
            state = {
                "rules": RULES,
                "candidate": g,
                "observed_charges": items,
                "same_merchant_other_products": [
                    {
                        "description": x["description"],
                        "date": x["date"],
                        "amount": x["amount"],
                    }
                    for x in merchants[g["merchant"]]
                    if x["description"] != g["description"]
                ],
                "contract": {
                    "subscription_required": [
                        "name",
                        "positive amount",
                        "currency",
                        "account_id",
                        "schedule.frequency",
                        "schedule.subscription_date",
                        "schedule.timezone",
                        "as_of",
                    ],
                    "installment_required": [
                        "name",
                        "amount_basis",
                        "amount",
                        "currency",
                        "frequency",
                        "installments_total",
                        "installments_paid",
                        "start_date (first due anchor)",
                        "account_id",
                        "fee_basis",
                        "fee_amount when applicable",
                    ],
                    "optional_category_id": True,
                    "real_ledger_ids": None,
                    "vendor_current_active_status": None,
                    "approvals": None,
                    "source_end": source_end,
                    "as_of": as_of,
                },
            }
            fee_candidates = sorted(
                {
                    v
                    for item in items
                    for v in re.findall(
                        r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])",
                        item["description"] + " " + item["notes"],
                    )
                },
                key=Decimal,
            )
            specs = plan_questions(
                amounts, dates, counts, account_options, as_of, fee_candidates
            )
            ans = await invoke(
                state,
                {k: choice(q, c) for k, (q, c) in specs.items()},
                f"plans/candidate-{index:03}",
            )
            plans.append(
                {
                    "candidate": index,
                    **g,
                    "observed_amounts": amounts,
                    "observed_dates": dates,
                    "observed_count": len(items),
                    **{k: a["choice"] for k, a in ans.items()},
                }
            )

        await asyncio.gather(*(plan(g, i) for i, g in enumerate(candidates, 1)))
        plans.sort(key=lambda p: p["candidate"])
        save("plans.json", plans)
        write_csv("plans.csv", plans)
        recurring_seconds = time.perf_counter() - t
        drafts = build_drafts(
            converted, plans, hashlib.sha256(rawbytes).hexdigest(), as_of
        )
        save("vestry-drafts.json", drafts)
        write_csv(
            "vestry-drafts.csv",
            [
                {
                    "source_row": r["source_row"],
                    **r["proposed_fields"],
                    "event": r["event"],
                    "is_refund": r["is_refund"],
                    "selection": r["selection"],
                    "identity_candidates": r["identity_candidates"],
                    "ready_to_submit": False,
                }
                for r in drafts["transactions"]
            ],
        )
        print("REVIEW", len(converted), "rows; full named check catalog", flush=True)
        review_started = time.perf_counter()
        semantic_review = await review_outputs(
            invoke, choice, common, source, converted, related, plans, CATS, cols
        )
        save("jev-review.json", semantic_review)
        review_seconds = time.perf_counter() - review_started
        row_validation = validate_rows(converted, CATS)
        plan_validation = validate_plans(plans)
        save(
            "validation.json",
            {
                "rows": row_validation,
                "plans": plan_validation,
                "scope": "Deterministic contract checks; semantic category truth is not independently labelled; real ledger IDs/history were not supplied.",
            },
        )
        save(
            "run-summary.json",
            {
                "model": model,
                "prompt_version": PROMPT_VERSION,
                "rows": len(source),
                "source_money": source_money,
                "conversion_seconds": event_seconds + field_seconds,
                "recurring_seconds": recurring_seconds,
                "review_seconds": review_seconds,
                "total_seconds": time.perf_counter() - start,
                "merchant_count": len(merchants),
                "product_count": len(screen),
                "plan_candidates": len(plans),
                "account_candidates": accounts,
                "calls": calls,
                "csv_importer_used": False,
                "ledger_written": False,
                "source_sha256": hashlib.sha256(rawbytes).hexdigest(),
            },
        )
        print(
            "DONE",
            len(source),
            "rows",
            len(plans),
            "plan candidates",
            "seconds",
            round(time.perf_counter() - start, 2),
            flush=True,
        )
        return {
            "transactions": converted,
            "plans": plans,
            "output_dir": str(P),
            "summary": json.loads((P / "run-summary.json").read_text()),
        }
