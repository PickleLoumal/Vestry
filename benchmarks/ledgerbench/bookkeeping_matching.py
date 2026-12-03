"""Measure bookkeeping matching and VQL publication on a synthetic PostgreSQL ledger.

Run against a migrated disposable database with VESTRY_TEST_POSTGRES_DSN set.
Set PYTHONPATH to the checkout under measurement. Use this same runner and the
same generated fixture for both checkouts. Each seed run creates a fresh owner.

    python bookkeeping_matching.py seed /tmp/matching-fixture.json
    python bookkeeping_matching.py run /tmp/matching-fixture.json --batches 3 24

Each sample starts a fresh QuerySession. One unmeasured iteration warms the
connection pool and database pages. "query" times prepare, read, materialize,
and seal a DomainQueryEngine result. "compute" times matching and provenance
over the very same rows, preloaded before the timer. "publication" supplies
precomputed suggestions to isolate VQL overhead. The latter two are ablations.
Use one workload per process to compare peak RSS (includes imports and warm-up).
The first query includes lazy setup, on a connected database with warmed pages.
These timings exclude model inference, network round trips to an LLM, tool UI
and user approval. SQL counts are SQLAlchemy before_cursor_execute events.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import resource
import statistics
import sys
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.engine import Engine

AS_OF = date(2026, 12, 2)
DAILY = "Daily Expenses"
FIXED = "Fixed Expenses"
UNEXPECTED = "Unexpected Expenses"
PURCHASES = [
    ("7-Eleven 买酸奶", "Food", DAILY),
    ("和同伴吃汉堡晚餐", "Dining", DAILY),
    ("和同伴吃泡芙", "Dining", DAILY),
    ("Northstar bus fare", "Transit", DAILY),
    ("映月保险续费", "Bills", FIXED),
    ("青禾修理自行车", "Repairs", UNEXPECTED),
    ("海角渡轮船票", "Transit", DAILY),
    ("麒麟宽频月费", "Bills", FIXED),
    ("星居屋顶维修", "Repairs", UNEXPECTED),
    ("午后咖啡烘焙", "Food", DAILY),
    ("姊妹饺子午餐", "Dining", DAILY),
    ("Plum Creek light rail", "Transit", DAILY),
    ("Harbour electric bill", "Bills", FIXED),
    ("Maple plumbing service", "Repairs", UNEXPECTED),
    ("Birchwood fresh bread", "Food", DAILY),
    ("Sapphire noodles dinner", "Dining", DAILY),
    ("金钟接驳巴士", "Transit", DAILY),
    ("水务季费", "Bills", FIXED),
    ("蓝湾紧急兽医", "Repairs", UNEXPECTED),
    ("麦田水果采购", "Food", DAILY),
    ("松林海鲜午餐", "Dining", DAILY),
    ("Valley tram tickets", "Transit", DAILY),
    ("Fern gym membership", "Bills", FIXED),
    ("Summit tyre replacement", "Repairs", UNEXPECTED),
    ("Sunrise corner bakery", "Food", DAILY),
    ("香江私房菜晚餐", "Dining", DAILY),
    ("机场快线车票", "Transit", DAILY),
    ("银桥房租", "Bills", FIXED),
    ("小屋玻璃更换", "Repairs", UNEXPECTED),
    ("翠田鲜牛奶", "Food", DAILY),
]
DECISION = (
    "category_id",
    "category_path",
    "budget_tag",
    "top_category_confidence",
    "tag_confidence",
)


def workload(batch, pattern):
    if batch < 1:
        raise ValueError("Batch size must be positive")
    if pattern == "known":
        if batch > len(PURCHASES):
            raise ValueError(f"The fixture has {len(PURCHASES)} known descriptions")
        return PURCHASES[:batch]
    if pattern == "recurring":
        return [PURCHASES[index % 3] for index in range(batch)]
    # These purchases retain known merchants. Each wording is new to the fixture.
    details = ("早上", "下午", "晚间", "星期日", "周末", "午间", "今天", "昨日")
    if batch > len(details) * len(PURCHASES):
        raise ValueError("The novel wording workload has at most 240 distinct requests")
    rows = []
    for index in range(batch):
        name, category, tag = PURCHASES[index % len(PURCHASES)]
        detail = details[index // len(PURCHASES)]
        rows.append((f"{name} {detail}", category, tag))
    return rows


def digest(data):
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


async def seed(path, size):
    from vestry.application.services.transaction_write import LedgerTransactionModule
    from vestry.ledger.business_date import business_date_scope
    from vestry.ledger.db import session_scope
    from vestry.ledger.models import AccountModel, CategoryModel
    from vestry.ledger.repositories.ledger import LedgerRepository
    from vestry.ledger.tenancy import ledger_owner_scope

    if path.exists():
        raise ValueError("Choose a new path for the generated fixture")
    owner = str(uuid4())
    with ledger_owner_scope(owner), business_date_scope(AS_OF):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        async with session_scope() as db:
            account = AccountModel(
                ledger_id=ledger, name="Synthetic card", type="asset", currency="HKD"
            )
            categories = {
                name: CategoryModel(
                    ledger_id=ledger, name=f"Bench {name}", type="expense"
                )
                for name in dict.fromkeys(category for _, category, _ in PURCHASES)
            }
            db.add_all([account, *categories.values()])
            await db.flush()
            rows = []
            for index in range(size):
                merchant, category, tag = PURCHASES[index % len(PURCHASES)]
                branch = index // len(PURCHASES) % 3
                rows.append(
                    {
                        "type": "expense",
                        "amount": str(17 + index * 7 % 301),
                        "currency": "HKD",
                        "date": (AS_OF - timedelta(days=index // 10)).isoformat(),
                        "description": f"{merchant} 分店{index * 7 % 89}"
                        if branch
                        else merchant,
                        "source_account_id": str(account.id),
                        "category_id": str(categories[category].id),
                        "tags": [tag],
                    }
                )
            writer = LedgerTransactionModule(
                ledger_id=str(ledger), owner_user_id=owner, market_data_provider=None
            )
            for start in range(0, len(rows), 100):
                await writer.create_many(
                    rows[start : start + 100], session=db, ledger_id=ledger
                )
            fixture = {
                "owner": owner,
                "ledger": str(ledger),
                "rows": size,
                "categories": {name: str(row.id) for name, row in categories.items()},
            }
    path.write_text(json.dumps(fixture, indent=2))


def query_plan(purchases, shape):
    sources, views = [], []
    for index, (description, _, _) in enumerate(purchases):
        if shape == "candidates":
            selection = [
                ("category", "candidate_categories", ()),
                ("tags", "suggested_tags", ()),
            ]
        elif shape in ("split-decision", "split-raw"):
            selection = [
                ("category", "candidate_categories", ("category_id", "path")),
                ("tags", "suggested_tags", ("tag",)),
                (
                    "confidence",
                    "defaults",
                    ("top_category_confidence", "tag_confidence"),
                ),
            ]
        else:
            fields = DECISION if shape == "projected-decision" else ()
            selection = [("decision", "defaults", fields)]
        for prefix, operation, columns in selection:
            if shape == "split-raw":
                columns = ()
            name = f"{prefix}{index}"
            source = f"source_{name}" if columns else name
            sources.append(
                {
                    "name": source,
                    "domain": "transaction",
                    "view": operation,
                    "parameters": {
                        "query": description,
                        "transaction_type": "expense",
                        "as_of": AS_OF.isoformat(),
                    },
                }
            )
            if columns:
                views.append(
                    {
                        "name": name,
                        "source": source,
                        "columns": list(columns),
                        "limit": 1,
                    }
                )
    plan = {"queries": sources}
    if views:
        plan["views"] = views
        plan["outputs"] = [v["name"] for v in views]
    return plan


def decisions(bundle, batch, shape):
    from vestry.vql.observation_storage import observation_records
    from vestry.vql.results import runtime_rows

    locators = {
        loc
        for item in bundle["items"].values()
        for row in item["rows"]
        for loc in row["cells"].values()
    }
    proofs = {
        obs["locator"]: obs for obs in observation_records(bundle, locators=locators)
    }
    rows = {name: runtime_rows(item, proofs) for name, item in bundle["items"].items()}
    values = []
    for index in range(batch):
        if shape in ("decision", "projected-decision"):
            values.append(
                tuple(rows[f"decision{index}"][0][field] for field in DECISION)
            )
        else:
            top = rows[f"category{index}"][0]
            row = (top["category_id"], top["path"], rows[f"tags{index}"][0]["tag"])
            if shape in ("split-decision", "split-raw"):
                confidence = rows[f"confidence{index}"][0]
                row += (
                    confidence["top_category_confidence"],
                    confidence["tag_confidence"],
                )
            values.append(row)
    return values


@dataclass
class Timings:
    seconds: list[float] = field(default_factory=list)
    sql_counts: list[int] = field(default_factory=list)
    history_reads: list[int] = field(default_factory=list)
    results: set[str] = field(default_factory=set)

    def report(self):
        if len(self.results) != 1:
            raise AssertionError("Repeats produced different results")
        ms = [round(t * 1000, 3) for t in self.seconds]
        return {
            "median_ms": statistics.median(ms),
            "p95_ms": sorted(ms)[math.ceil(len(ms) * 0.95) - 1],
            "samples_ms": ms,
            "sql_statements": self.sql_counts,
            "history_reads": self.history_reads,
            "result_digest": next(iter(self.results)),
        }


async def measure(fixture, frozen, engine, service, purchases, shape, arm, repeats):
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository
    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )

    plan = query_plan(purchases, shape)
    expected = [(fixture["categories"][cat], tag) for _, cat, tag in purchases]
    suggest_args = [
        {"query": description, "transaction_type": "expense", "as_of": AS_OF}
        for description, _, _ in purchases
    ]
    captured = {}
    if arm == "publication":
        for args in suggest_args:
            captured[args["query"]] = await service.suggest(**args)

    async def captured_suggestion(_self, *, query, **_kwargs):
        return captured[query]

    original_get = LedgerTransactionRepository.get_all
    samples = Timings()
    for rep in range(repeats + 1):
        reads = 0
        sql = 0

        async def track_get(repo, *args, **kwargs):
            nonlocal reads
            reads += 1
            if arm == "compute":
                return frozen
            return await original_get(repo, *args, **kwargs)

        async def fixture_ledger(_repo):
            return fixture["ledger"]

        def count_sql(*_args):
            nonlocal sql
            sql += 1

        with ExitStack() as stack:
            event.listen(Engine, "before_cursor_execute", count_sql)
            stack.callback(event.remove, Engine, "before_cursor_execute", count_sql)
            stack.enter_context(
                patch.object(LedgerTransactionRepository, "get_all", track_get)
            )
            stack.enter_context(query_session_scope(QuerySession(), "synthetic-match"))
            if arm == "compute":
                stack.enter_context(
                    patch.object(
                        LedgerTransactionRepository,
                        "resolved_ledger_id",
                        fixture_ledger,
                    )
                )
                stack.enter_context(read_version_scope((fixture["ledger"], 1)))
                start = perf_counter()
                results = [await service.suggest(**args) for args in suggest_args]
                elapsed = perf_counter() - start
                chosen = [
                    (r["top_categories"][0]["id"], r["suggested_tags"][0])
                    for r in results
                ]
                result_hash = digest([r["matched_transaction_ids"] for r in results])
                if sql:
                    raise AssertionError(
                        f"Preloaded scoring issued {sql} SQL statements"
                    )
            else:
                if arm == "publication":
                    stack.enter_context(
                        patch.object(type(service), "suggest", captured_suggestion)
                    )
                start = perf_counter()
                bundle = await engine.execute(plan)
                elapsed = perf_counter() - start
                fields = decisions(bundle, len(purchases), shape)
                chosen = [(row[0], row[2]) for row in fields]
                result_hash = digest(fields)
        if chosen != expected:
            raise AssertionError(f"Wrong top category or tag for {purchases}: {chosen}")
        if not rep:
            warmup_ms = round(elapsed * 1000, 3)
        else:
            samples.seconds.append(elapsed)
            samples.sql_counts.append(sql)
            samples.history_reads.append(reads)
            samples.results.add(result_hash)
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_unit = 1024 * 1024 if sys.platform == "darwin" else 1024
    return {
        **samples.report(),
        "first_query_ms": warmup_ms,
        "process_peak_rss_mib": round(peak_rss / rss_unit, 1),
    }


async def run(options):
    from vestry.application.services.bookkeeping_defaults import (
        BookkeepingDefaultsService,
    )
    from vestry.application.services.vql import build_domain_engine
    from vestry.ledger.business_date import business_date_scope
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository
    from vestry.ledger.tenancy import ledger_owner_scope

    fixture = json.loads(options.fixture.read_text())
    with ledger_owner_scope(fixture["owner"]), business_date_scope(AS_OF):
        repository = LedgerTransactionRepository(market_data_provider=None)
        if await repository.resolved_ledger_id() != fixture["ledger"]:
            raise ValueError("Fixture owner and ledger do not match")
        frozen = await repository.get_all(
            limit=1000, max_pages=1, as_of=AS_OF, transaction_type="expense"
        )
        if len(frozen) != fixture["rows"]:
            raise ValueError("Fixture history changed")
        checksum = digest(
            [
                (r.id, r.journal_entry_id, r.description, r.category_id, r.tags)
                for r in frozen
            ]
        )
        engine = build_domain_engine(None)
        service = BookkeepingDefaultsService(market_data_provider=None)
        for batch in options.batches:
            purchases = workload(batch, options.pattern)
            if options.pattern == "novel":
                observed = {r.description for r in frozen}
                assert all(name not in observed for name, _, _ in purchases)
            for arm in options.arms:
                result = await measure(
                    fixture,
                    frozen,
                    engine,
                    service,
                    purchases,
                    options.shape,
                    arm,
                    options.repeats,
                )
                print(
                    json.dumps(
                        {
                            "history_digest": checksum,
                            "history_size": len(frozen),
                            "batch": batch,
                            "shape": options.shape,
                            "pattern": options.pattern,
                            "distinct_descriptions": len({row[0] for row in purchases}),
                            "arm": arm,
                            **result,
                        }
                    ),
                    flush=True,
                )


async def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="action", required=True)
    seed_parser = commands.add_parser(
        "seed", help="Create a new synthetic ledger for both versions"
    )
    seed_parser.add_argument("fixture", type=Path)
    seed_parser.add_argument("--rows", type=int, default=1000)
    time_parser = commands.add_parser(
        "run", help="Measure on an existing synthetic fixture"
    )
    time_parser.add_argument("fixture", type=Path)
    time_parser.add_argument("--batches", nargs="+", type=int, default=[3, 24])
    time_parser.add_argument(
        "--arms",
        nargs="+",
        choices=["query", "compute", "publication"],
        default=["query", "compute"],
    )
    time_parser.add_argument(
        "--shape",
        choices=[
            "candidates",
            "split-decision",
            "split-raw",
            "projected-decision",
            "decision",
        ],
        default="candidates",
    )
    time_parser.add_argument(
        "--pattern", choices=["known", "recurring", "novel"], default="known"
    )
    time_parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        parser.error(
            "Set VESTRY_TEST_POSTGRES_DSN to a migrated disposable PostgreSQL database"
        )
    os.environ["LEDGER_DB_MODE"] = "custom"
    os.environ["LEDGER_DB_DSN"] = dsn
    from vestry.ledger.db import close_ledger_engine

    try:
        if args.action == "seed":
            if not len(PURCHASES) <= args.rows <= 1000:
                parser.error(f"Use {len(PURCHASES)}-1000 history rows")
            await seed(args.fixture, args.rows)
        else:
            if args.repeats < 1:
                parser.error("At least one measured repetition is required")
            await run(args)
    finally:
        await close_ledger_engine()


if __name__ == "__main__":
    asyncio.run(main())
