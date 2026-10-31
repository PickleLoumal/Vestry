"""Acceptance-only native execution trace, independent of shell exit status.

Installed by the isolated headless harness, never imported by the product.
Spans retain every attempted operation, including errors caught by user code,
source reads cancelled by a sibling, and SQL that failed before a result proof.
No credentials, row payloads or SQL parameters are recorded here.
"""

import asyncio
import json
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from functools import wraps
from itertools import count
from threading import Lock
from unittest.mock import patch


@contextmanager
def capture_runtime(directory):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.orchestrator.tool_runtime_context import (
        get_active_tool_invocation_context,
    )
    from vestry.vql.engine import DomainQueryEngine
    from vestry.vql.native_plan import NativePlan

    directory.mkdir(parents=True, exist_ok=True)
    parent = ContextVar("vql_acceptance_span", default=None)
    serial = count(1)
    lock = Lock()
    sql_identities = {}

    def append(record):
        context = get_active_tool_invocation_context()
        run = record.get("run_id") or (context.run_id if context else "unscoped")
        record = {
            "run_id": run,
            "call_id": context.canonical_call_id if context else None,
            "provider_call_id": context.provider_call_id if context else None,
            "time_ns": time.time_ns(),
            **record,
        }
        path = directory / f"{run}.jsonl"
        with lock:
            with path.open("a") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            path.chmod(0o600)

    def begin(stage, details):
        span = {"span_id": next(serial), "parent_id": parent.get(), "stage": stage}
        if "run_id" in details:
            span["run_id"] = details["run_id"]
        append({**span, "event": "start", **details})
        return span, time.perf_counter_ns()

    def end(span, started, status, **details):
        append(
            {
                **span,
                "event": "end",
                "status": status,
                "elapsed_ms": (time.perf_counter_ns() - started) / 1_000_000,
                **details,
            }
        )

    def decorate(function, stage, details):
        @wraps(function)
        async def traced(*args, **kwargs):
            span, started = begin(stage, details(*args, **kwargs))
            token = parent.set(span["span_id"])
            try:
                result = await function(*args, **kwargs)
            except BaseException as exc:
                end(
                    span,
                    started,
                    "cancelled" if isinstance(exc, asyncio.CancelledError) else "error",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
                raise
            else:
                end(span, started, "success")
                return result
            finally:
                parent.reset(token)

        return traced

    def decorate_sync(function, stage):
        @wraps(function)
        def traced(*args, **kwargs):
            if stage == "evidence_bind":
                details = {"run_id": kwargs["attribution_run"].run_id}
            elif stage == "evidence_extract":
                owner = getattr(kwargs.get("evidence_id_for_source"), "__self__", None)
                details = {"run_id": owner.run_id} if owner is not None else {}
            elif stage == "evidence_event_decode":
                details = {"run_id": args[0].run_id}
            else:
                details = {}
            span, started = begin(stage, details)
            try:
                result = function(*args, **kwargs)
            except BaseException as exc:
                end(span, started, "error", error_type=type(exc).__name__)
                raise
            end(span, started, "success")
            return result

        return traced

    original_init = LedgerExecutionBridge.__init__

    def bridge_init(
        self, *, domain_write=None, domain_query=None, domain_catalog=None, **options
    ):
        def catalog(**kwargs):
            span, started = begin("catalog", kwargs)
            try:
                result = domain_catalog(**kwargs)
            except BaseException as exc:
                end(
                    span,
                    started,
                    "error",
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
                raise
            end(span, started, "success")
            return result

        original_init(
            self,
            domain_query=decorate(
                domain_query, "query", lambda program: {"program": program}
            )
            if domain_query
            else None,
            domain_write=decorate(
                domain_write, "write", lambda program: {"program": program}
            )
            if domain_write
            else None,
            domain_catalog=catalog if domain_catalog else None,
            **options,
        )

    def sql_start(_conn, _cursor, statement, parameters, context, executemany):
        if parent.get() is not None:
            invocation = get_active_tool_invocation_context()
            run = invocation.run_id if invocation else "unscoped"
            # Compare driver-bound values inside this research process only.
            # The saved trace carries a run-local ordinal, never a parameter
            # value, digest, credential or a new production cache.
            with lock:
                identities = sql_identities.setdefault(run, {})
                identity = identities.setdefault(
                    (statement, repr(parameters), executemany), len(identities) + 1
                )
            context._vql_acceptance_timing = begin(
                "sql",
                {
                    "statement": statement,
                    "executemany": executemany,
                    "execution_identity": identity,
                },
            )

    def sql_end(_conn, cursor, _statement, _parameters, context, _executemany):
        if timing := getattr(context, "_vql_acceptance_timing", None):
            end(*timing, "success", rowcount=cursor.rowcount)
            del context._vql_acceptance_timing

    def sql_error(error):
        context = error.execution_context
        if timing := getattr(context, "_vql_acceptance_timing", None):
            # SQLAlchemy's exception string may include bind parameters.
            end(*timing, "error", error_type=type(error.original_exception).__name__)
            del context._vql_acceptance_timing

    with ExitStack() as stack:
        from vestry.infrastructure.runtime_store.store import RuntimeStore
        from vestry.orchestrator import tool_runtime_handlers
        from vestry.presentation.dependencies import providers
        from vestry.runtime.durable_intent import DurableIntentCheckpointStore
        from vestry.runtime.loop import execution

        stack.enter_context(
            patch.object(
                providers,
                "_get_tool_definition_registry",
                decorate_sync(providers._get_tool_definition_registry, "tool_registry"),
            )
        )

        def preparation_context(_self, context, **_kwargs):
            return {"run_id": context.request.run_id}

        stack.enter_context(
            patch.object(
                execution.AgentTurnExecutor,
                "prepare_tool_pool",
                decorate(
                    execution.AgentTurnExecutor.prepare_tool_pool,
                    "prepare_tool_pool",
                    lambda _self, request, _provider: {"run_id": request.run_id},
                ),
            )
        )

        for name in (
            "_prepare_admitted_turn",
            "_prepare_dependencies",
            "_prepare_attribution",
            "_prepare_attribution_run",
            "_build_system_prompt",
        ):
            owner = execution.AgentTurnExecutor
            stack.enter_context(
                patch.object(
                    owner,
                    name,
                    decorate(
                        getattr(owner, name),
                        name.removeprefix("_"),
                        preparation_context,
                    ),
                )
            )

        for owner, name, stage in (
            (tool_runtime_handlers, "materialize_tool_evidence", "evidence_extract"),
            (tool_runtime_handlers, "_materialize_attributed_output", "evidence_bind"),
            (
                execution,
                "_materialized_evidence_from_run",
                "evidence_event_decode",
            ),
        ):
            stack.enter_context(
                patch.object(owner, name, decorate_sync(getattr(owner, name), stage))
            )
        stack.enter_context(
            patch.object(
                DurableIntentCheckpointStore,
                "save",
                decorate(
                    DurableIntentCheckpointStore.save,
                    "checkpoint_save",
                    lambda _self, checkpoint, **_kwargs: {"run_id": checkpoint.run_id},
                ),
            )
        )
        stack.enter_context(
            patch.object(
                RuntimeStore,
                "save_tool_result_snapshot",
                decorate(
                    RuntimeStore.save_tool_result_snapshot,
                    "proof_save",
                    lambda _self, snapshot: {"run_id": snapshot.run_id},
                ),
            )
        )
        stack.enter_context(
            patch.object(LedgerExecutionBridge, "__init__", bridge_init)
        )
        stack.enter_context(
            patch.object(
                NativePlan,
                "execute",
                decorate(
                    NativePlan.execute,
                    "native_sql",
                    lambda _self, _session, outputs: {"outputs": list(outputs)},
                ),
            )
        )
        stack.enter_context(
            patch.object(
                NativePlan,
                "bind",
                decorate(
                    NativePlan.bind,
                    "native_evidence_bind",
                    lambda *_args, **_kwargs: {},
                ),
            )
        )
        stack.enter_context(
            patch.object(
                DomainQueryEngine,
                "_capture",
                staticmethod(
                    decorate(
                        DomainQueryEngine._capture,
                        "source",
                        lambda read,
                        _parameters,
                        arguments,
                        where=(),
                        fields=frozenset(): {
                            "producer": read.producer,
                            "fields": sorted(fields),
                            "parameters": arguments,
                            "where": [
                                predicate.model_dump(mode="json") for predicate in where
                            ],
                        },
                    )
                ),
            )
        )
        for name, listener in (
            ("before_cursor_execute", sql_start),
            ("after_cursor_execute", sql_end),
            ("handle_error", sql_error),
        ):
            event.listen(Engine, name, listener)
            stack.callback(event.remove, Engine, name, listener)
        yield


def summarize_trace(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    starts = {r["span_id"]: r for r in records if r["event"] == "start"}
    ends = {r["span_id"]: r for r in records if r["event"] == "end"}
    stages = {}
    for span_id, start in starts.items():
        end = ends.get(span_id)
        status = end["status"] if end else "unfinished"
        stage = stages.setdefault(start["stage"], {})
        stage[status] = stage.get(status, 0) + 1
    sql = [start for start in starts.values() if start["stage"] == "sql"]
    sql_counts = Counter(
        start["execution_identity"] for start in sql if "execution_identity" in start
    )
    # Transaction-local identity setup must run for each new transaction. Report
    # it separately; producer reuse alone cannot establish SQL read reuse.
    identity_setup, data_reads = [], []
    for item in sql:
        target = (
            identity_setup
            if item["statement"].startswith("SELECT set_config('app.current_user_id'")
            else data_reads
        )
        target.append(item)
    data_counts = Counter(
        item["execution_identity"]
        for item in data_reads
        if "execution_identity" in item
    )
    return {
        "path": str(path),
        "stages": stages,
        "failures": [
            {**start, **ends.get(span_id, {"status": "unfinished"})}
            for span_id, start in starts.items()
            if ends.get(span_id, {}).get("status") != "success"
        ],
        "physical_source_executions": [
            {**start, **ends.get(span_id, {"status": "unfinished"})}
            for span_id, start in starts.items()
            if start["stage"] == "source"
        ],
        "repeated_sql": {
            "observed_executions": len(sql),
            "transaction_identity_setup_executions": len(identity_setup),
            "data_executions": len(data_reads),
            "distinct_data_statements": len(data_counts),
            "repeated_data_executions": sum(n - 1 for n in data_counts.values()),
            "identified_executions": sum(sql_counts.values()),
            "distinct_bound_statements": len(sql_counts),
            "repeated_executions": sum(n - 1 for n in sql_counts.values()),
            "groups": [
                {
                    "execution_identity": identity,
                    "count": count,
                    "statement": next(
                        r["statement"]
                        for r in sql
                        if r.get("execution_identity") == identity
                    ),
                }
                for identity, count in sql_counts.most_common()
                if count > 1
            ],
        },
        "timing_note": (
            "Nested spans overlap. Do not sum parent and child elapsed times."
        ),
    }
