"""Jev selects source facts to combine; the author subsequently writes prompts."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from vestry.infrastructure.clients.typesafe import (
    MAX_QUESTION_CONTEXT_BYTES,
    MAX_REQUEST_CONTEXT_BYTES,
    ChoiceQuestion,
    TypeSafeClient,
    TypeSafeError,
    context_bytes,
)

# Limit total downstream work, not only concurrent connections. This optional
# stage can return fewer complete combinations; it must never invent a pair.
MAX_SELECTION_REQUESTS = 24
DECISION_EVIDENCE_VERSION = "decision-evidence-groups@3"


class SelectionInputError(TypeSafeError):
    """The complete evidence cannot fit; unchanged input must not be retried."""


SELECTION_INSTRUCTION = """Assess this complete decision evidence group as a next
conversation for the person. Consider its practical consequence, timeliness,
personal interest and the payoff from answering it. Recently sent prompts provide
conversation history. Return the priority that best describes this opportunity."""


def research_facts(output: Any) -> list[dict]:
    """Project original evidence, never the researcher's prose or conclusions."""
    evidence_by_id = {item.evidence_id: item for item in output.attribution.evidence}
    formulas = {
        item.output_evidence_id: item
        for item in getattr(output.attribution, "formulas", ())
    }

    def semantics(evidence):
        metadata = evidence.metadata
        result = {
            key: metadata[key]
            for key in (
                "analysis_value_kind",
                "is_partial",
                "availability",
                "period_state",
                "special_state",
                "unavailable_reason",
            )
            if metadata.get(key) is not None
        }
        if evidence.quantity is not None:
            result["quantity"] = {
                key: value
                for key, value in evidence.quantity.model_dump(mode="json").items()
                if key
                in (
                    "decimal_value",
                    "canonical_unit",
                    "currency",
                    "per_unit",
                    "temporal_scope",
                    "scenario_id",
                    "semantic_role",
                    "measure",
                    "semantic_key",
                    "entity_scope",
                )
                and value is not None
            }
        if metadata.get("entity_type"):
            result["record_context"] = {
                key: metadata[key]
                for key in (
                    "entity_type",
                    "source_record_key",
                    "name",
                    "account_id",
                    "status",
                    "frequency",
                    "progress_basis",
                    "ledger_id",
                    "source_id",
                    "source_status",
                    "source_type",
                    "due_date",
                    "payment_effect",
                    "account_type",
                    "projected_payment_due_date",
                    "projected_statement_date",
                    "amount_kind",
                    "is_confirmed",
                )
                if key in metadata
            }
        literal = getattr(evidence, "literal", None)
        if literal is not None:
            result["literal"] = literal.model_dump(mode="json")
        if metadata.get("goal_context") is not None:
            result["goal"] = metadata["goal_context"]
        return result

    def calculation_context(root):
        visited = set()
        dependencies, records = [], []
        goals = {}
        scopes = {}
        scope_ids = {}

        def visit(eid):
            if eid in visited:
                return
            visited.add(eid)
            item = evidence_by_id[eid]
            semantic = semantics(item)
            if goal := semantic.get("goal"):
                goals[goal["goal_id"]] = goal
            if eid != root:
                source_scope = item.metadata.get("scope_payload") or {}
                scope_key = json.dumps(source_scope, sort_keys=True, default=str)
                scope_id = scope_ids.setdefault(scope_key, f"s{len(scope_ids)}")
                scopes[scope_id] = source_scope
                if goal:
                    semantic = {**semantic, "goal_id": goal["goal_id"]}
                    semantic.pop("goal")
                dependencies.append(
                    {
                        "evidence_id": eid,
                        "label": item.label,
                        "value": item.display_value,
                        "source": item.tool_name,
                        "scope_ref": scope_id,
                        **semantic,
                    }
                )
            if formula := formulas.get(eid):
                records.append(formula.model_dump(mode="json"))
                for input_id in formula.input_evidence_ids:
                    visit(input_id)

        visit(root)
        return {
            "root_evidence_id": root,
            "formulas": records,
            "inputs": dependencies,
            "scopes": scopes,
        }, list(goals.values())

    facts: dict[str, dict] = {}
    for evidence in output.attribution.evidence:
        raw = evidence.metadata.get("raw_fields") or {}
        if not isinstance(raw, dict):
            raw = {}
        record = {
            key: raw[key]
            for key in (
                "transaction_id",
                "transaction_date",
                "description",
                "amount",
                "currency",
                "category",
                "account_name",
                "transaction_type",
                "entry_kind",
                "installment_kind",
                "installment_plan_id",
                "installment_source_plan_ids",
                "installment_payment_number",
                "installment_payments_total",
                "subscription_id",
                "subscription_name",
            )
            if raw.get(key) is not None
        }
        # A derived metric is distinct from any transaction used to compute it.
        identity = str(
            (record.get("transaction_id") if evidence.kind != "calculation" else None)
            or evidence.evidence_id
        )
        if identity in facts:
            facts[identity]["evidence_ids"].append(evidence.evidence_id)
            continue
        scope = evidence.metadata.get("scope_payload") or {}
        facts[identity] = {
            "id": f"f{len(facts)}",
            "evidence_ids": [evidence.evidence_id],
            "source": evidence.tool_name,
            "kind": evidence.kind,
            "label": evidence.label,
            "value": evidence.display_value,
            "period": (evidence.quantity.temporal_scope if evidence.quantity else None)
            or {
                key: scope[key]
                for key in ("as_of", "start_date", "end_date")
                if scope.get(key) is not None
            },
            **({"record": record} if record else {"scope": scope}),
            **semantics(evidence),
        }
        if evidence.evidence_id in formulas:
            calculation, goals = calculation_context(evidence.evidence_id)
            facts[identity]["calculation"] = calculation
            if goals:
                facts[identity]["goals"] = goals
    return list(facts.values())


def decision_evidence_groups(paths: dict[str, list[dict]]) -> list[dict]:
    """Assemble canonical subjects across research paths before topic selection.

    A Goal owns all its health, funding and derived observations. A financed
    purchase owns its source and settlement rows. Query evidence forms one
    context when no domain subject exists. No source observation is discarded.
    """
    import hashlib

    def stable(value):
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, default=str).encode()
        ).hexdigest()

    groups = {}
    # Assumptions/inputs belong to the decision whose calculation consumes them.
    dependency_goals = {}
    for path, facts in paths.items():
        for fact in facts:
            owners = {g["goal_id"]: g for g in fact.get("goals", [])}
            if fact.get("goal"):
                owners[fact["goal"]["goal_id"]] = fact["goal"]
            for dep in fact.get("calculation", {}).get("inputs", []):
                dependency_goals.setdefault((path, dep["evidence_id"]), {}).update(
                    owners
                )
    for path, facts in paths.items():
        for fact in facts:
            goals = {g["goal_id"]: g for g in fact.get("goals", [])}
            if fact.get("goal"):
                goals[fact["goal"]["goal_id"]] = fact["goal"]
            if not goals and not fact.get("record_context"):
                for eid in fact["evidence_ids"]:
                    goals.update(dependency_goals.get((path, eid), {}))
            record = fact.get("record", {})
            plans = set(record.get("installment_source_plan_ids", []))
            if record.get("installment_plan_id"):
                plans.add(record["installment_plan_id"])
            if goals:
                subjects = {f"goal:{key}" for key in goals}
            elif fact.get("record_context", {}).get("source_record_key"):
                context = fact["record_context"]
                source_id = context.get("source_id") or context["source_record_key"]
                subjects = {f"{context['entity_type']}:{source_id}"}
            elif plans:
                subjects = {f"installment:{key}" for key in plans}
            elif record.get("subscription_id"):
                subjects = {f"subscription:{record['subscription_id']}"}
            elif record.get("transaction_id"):
                subjects = {f"transaction:{record['transaction_id']}"}
            else:
                scope = fact.get("scope", {})
                # Keep comparable query observations together, including periods.
                # Exact scopes remain on the source facts and calculations.
                entity = fact.get("quantity", {}).get("entity_scope")
                subjects = {
                    "query:"
                    + stable(
                        {
                            "source": fact.get("source"),
                            "entity": None
                            if fact.get("source") == "analysis_exec"
                            else entity,
                            "ledger": scope.get("ledger_id"),
                            "scope": scope.get("scope"),
                            "arguments": scope.get("arguments"),
                        }
                    )
                }
            key = tuple(sorted(subjects))
            group = groups.setdefault(
                key, {"subjects": list(key), "paths": [], "goals": {}, "facts": []}
            )
            if path not in group["paths"]:
                group["paths"].append(path)
            group["goals"].update(goals)
            group["facts"].append({**fact, "id": f"{path}:{fact['id']}"})

    # A comparison touching two domain subjects joins their evidence atomically.
    merged = []
    for group in groups.values():
        overlaps = [g for g in merged if set(g["subjects"]) & set(group["subjects"])]
        for other in overlaps:
            group["subjects"] = sorted(set(group["subjects"]) | set(other["subjects"]))
            group["paths"] = sorted(set(group["paths"]) | set(other["paths"]))
            group["goals"].update(other["goals"])
            group["facts"].extend(other["facts"])
            merged.remove(other)
        merged.append(group)
    entity_facts = {}
    for group in merged:
        for fact in group["facts"]:
            context = fact.get("record_context") or {}
            if context.get("source_record_key"):
                key = (
                    context["entity_type"],
                    context.get("source_id") or context["source_record_key"],
                )
                entity_facts.setdefault(key, []).append(fact)
    result = []
    for group in merged:
        group["root_fact_ids"] = [fact["id"] for fact in group["facts"]]
        contexts = []
        for fact in group["facts"]:
            contexts.append(fact.get("record_context") or {})
            contexts.extend(
                dep.get("record_context") or {}
                for dep in fact.get("calculation", {}).get("inputs", [])
            )
        present = {f["id"] for f in group["facts"]}
        for context in contexts:
            key = (
                context.get("entity_type"),
                context.get("source_id") or context.get("source_record_key"),
            )
            for fact in entity_facts.get(key, []):
                if fact["id"] not in present:
                    group["facts"].append(fact)
                    present.add(fact["id"])

        group["id"] = "d_" + stable(group["subjects"])[:20]
        group["goals"] = list(group["goals"].values())
        result.append(group)

    # A derived decision already owns its input decisions. Fold strict source
    # subgroups into that owner before ranking, rather than authoring both the
    # total cash plan and each of the same payment subtotals independently.
    def evidence_ids(group):
        return {eid for fact in group["facts"] for eid in fact["evidence_ids"]} | {
            dep["evidence_id"]
            for fact in group["facts"]
            for dep in fact.get("calculation", {}).get("inputs", [])
        }

    changed = True
    while changed:
        changed = False
        for child in list(result):
            child_ids = evidence_ids(child)
            parent = next(
                (
                    other
                    for other in result
                    if other is not child and child_ids < evidence_ids(other)
                ),
                None,
            )
            if parent is None:
                continue
            parent["subjects"] = sorted(
                set(parent["subjects"]) | set(child["subjects"])
            )
            parent["paths"] = sorted(set(parent["paths"]) | set(child["paths"]))
            parent["goals"] = list(
                {g["goal_id"]: g for g in [*child["goals"], *parent["goals"]]}.values()
            )
            known = {f["id"] for f in parent["facts"]}
            parent["facts"].extend(f for f in child["facts"] if f["id"] not in known)
            parent["id"] = "d_" + stable(parent["subjects"])[:20]
            result.remove(child)
            changed = True
            break
    return result


def decision_selection_view(group: dict) -> dict:
    """A semantic index for ranking; original proofs remain in the evidence group.

    Domain values and their scope are indexed once across both paths. Full
    document bodies are supporting sources, referenced by evidence ID rather
    than competing with household decisions as standalone webpage excerpts.
    """
    observations, scopes, scope_ids = {}, {}, {}

    def index(item):
        if item.get("quantity"):
            quantity = dict(item["quantity"])
            semantic = quantity.pop("semantic_key", {}) or {}
            quantity.update(
                {k: semantic[k] for k in ("metric_id", "entity_id") if k in semantic}
            )
            item["quantity"] = quantity
            if "period" in item and item["period"] == quantity.get("temporal_scope"):
                item.pop("period")
        scope = item.pop("scope", {})
        key = json.dumps(scope, sort_keys=True, default=str)
        scope_id = scope_ids.setdefault(key, f"s{len(scope_ids)}")
        scopes[scope_id] = scope
        item["scope_ref"] = scope_id
        identity = {
            k: v
            for k, v in item.items()
            if k not in {"label", "kind", "source", "goal_id"}
        }
        observations.setdefault(json.dumps(identity, sort_keys=True, default=str), item)

    roots = set(group["root_fact_ids"])
    for fact in group["facts"]:
        if fact["id"] not in roots:
            continue
        value = {
            k: v
            for k, v in fact.items()
            if k not in {"id", "evidence_ids", "goal", "goals", "calculation"}
        }
        if fact.get("source") in {"web_fetch", "web_search"}:
            value = {
                "source": fact["source"],
                "label": fact["label"],
                "scope": fact.get("scope", {}),
                "document_evidence_ids": fact["evidence_ids"],
            }
        index(value)
    # Ranking uses decision drivers and the COMPLETE contract/coverage context;
    # it does not re-prove arithmetic. Full dependency graphs and source rows
    # are retained on the chosen group and delivered to the author.
    context = decision_authoring_view(group)["decision_context"]
    return {
        "subject_types": sorted({key.split(":", 1)[0] for key in group["subjects"]}),
        "paths": group["paths"],
        "decision_context": context,
        "observations": list(observations.values()),
        "scopes": scopes,
    }


def decision_authoring_view(group: dict) -> dict:
    """One context per subject and one node per evidence ID, with full formulas."""
    nodes, formulas, scopes, scope_ids = {}, {}, {}, {}
    roots = []
    contexts = {}
    coverage = {}

    def node(eid, data, scope):
        key = json.dumps(scope, sort_keys=True, default=str)
        scope_id = scope_ids.setdefault(key, f"s{len(scope_ids)}")
        scopes[scope_id] = scope
        if not scope and eid in nodes:
            scope_id = nodes[eid]["scope_ref"]
        nodes[eid] = {**nodes.get(eid, {}), **data, "scope_ref": scope_id}
        if data.get("record_context"):
            ctx = data["record_context"]
            contexts[json.dumps(ctx, sort_keys=True)] = ctx
        if data.get("period_state"):
            item = {
                "label": data["label"],
                "period": data.get("period")
                or data.get("quantity", {}).get("temporal_scope"),
                "period_state": data["period_state"],
            }
            coverage[json.dumps(item, sort_keys=True)] = item

    for fact in group["facts"]:
        calculation = fact.get("calculation")
        if calculation:
            for dep in calculation["inputs"]:
                node(
                    dep["evidence_id"],
                    {
                        k: v
                        for k, v in dep.items()
                        if k not in {"evidence_id", "scope_ref"}
                    },
                    calculation["scopes"][dep["scope_ref"]],
                )
            for formula in calculation["formulas"]:
                formulas[formula["formula_id"]] = formula
        for eid in fact["evidence_ids"]:
            roots.append(eid)
            node(
                eid,
                {
                    k: v
                    for k, v in fact.items()
                    if k
                    not in {
                        "id",
                        "evidence_ids",
                        "goal",
                        "goals",
                        "calculation",
                        "scope",
                    }
                },
                fact.get("scope", {}),
            )
    return {
        "id": group["id"],
        "subjects": group["subjects"],
        "paths": group["paths"],
        "decision_context": {
            "goals": group["goals"],
            "decision_modes": [
                {
                    "goal_id": goal["goal_id"],
                    "mode": {
                        "active": "funding_plan",
                        "paused": "resume_or_defer",
                        "archived": "historical_review",
                        "draft": "define_goal",
                    }.get(goal.get("lifecycle_state"), "goal_review"),
                }
                for goal in group["goals"]
            ],
            "records": list(contexts.values()),
            "period_coverage": list(coverage.values()),
        },
        "root_evidence_ids": roots,
        "evidence": nodes,
        "formulas": list(formulas.values()),
        "scopes": scopes,
    }


def compact_decision_view(view: dict) -> dict:
    """Intern repeated JSON objects losslessly; each group stays one choice."""
    from collections import Counter

    counts = Counter()

    def count(value):
        if isinstance(value, dict):
            counts[json.dumps(value, sort_keys=True)] += 1
            for child in value.values():
                count(child)
        elif isinstance(value, list):
            for child in value:
                count(child)
        elif isinstance(value, str):
            counts[json.dumps(value)] += 1

    # Columnar observations avoid repeating the same field names for every row.
    view = dict(view)
    if view.get("decision_context"):
        context = dict(view["decision_context"])
        records = context.pop("records")
        columns = sorted({key for record in records for key in record})
        context["record_columns"] = columns
        context["record_rows"] = [
            [record.get(key) for key in columns] for record in records
        ]
        view["decision_context"] = context
    rows = [dict(row) for row in view.pop("observations")]
    quantities = [row["quantity"] for row in rows if row.get("quantity")]
    quantity_columns = sorted({key for quantity in quantities for key in quantity})
    aliases = {}
    for key, target in (
        ("measure", "metric_id"),
        ("currency", "canonical_unit"),
        ("entity_scope", "entity_id"),
    ):
        if (
            key in quantity_columns
            and target in quantity_columns
            and all(q.get(key) == q.get(target) for q in quantities)
        ):
            aliases[key] = target
            if key in quantity_columns:
                quantity_columns.remove(key)
    view["quantity_column_aliases"] = aliases
    view["quantity_columns"] = quantity_columns
    view["quantity_rows"] = []
    for row in rows:
        if quantity := row.get("quantity"):
            row["quantity"] = {"quantity_row": len(view["quantity_rows"])}
            view["quantity_rows"].append(
                [quantity.get(key) for key in quantity_columns]
            )
    columns = sorted({key for row in rows for key in row})
    view["observation_columns"] = columns
    view["observation_rows"] = [[row.get(key) for key in columns] for row in rows]
    count(view)
    names, shared = {}, {}

    def encode(value):
        if isinstance(value, list):
            return [encode(child) for child in value]
        if isinstance(value, str) and len(value) > 30:
            key = json.dumps(value)
            if counts[key] > 1:
                if key not in names:
                    name = f"v{len(names)}"
                    names[key] = name
                    shared[name] = value
                return {"$ref": names[key]}
        if not isinstance(value, dict):
            return value
        key = json.dumps(value, sort_keys=True)
        if counts[key] > 1 and len(key) > 100:
            if key not in names:
                name = f"v{len(names)}"
                names[key] = name
                shared[name] = {k: encode(v) for k, v in value.items()}
            return {"$ref": names[key]}
        return {k: encode(v) for k, v in value.items()}

    data = encode(view)
    return {"data": data, "shared": shared}


async def select_decision_groups(
    groups: list[dict],
    *,
    as_of: str,
    model: str,
    recently_sent_prompts: list[dict],
    client: TypeSafeClient | None = None,
) -> tuple[list[dict], dict]:
    """Assess whole groups, then rank once across both research paths.

    Native questions assess each decision index independently. Shared ordinal
    criteria rank the groups without a tournament that splits their proofs.
    """
    http = (
        httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5))
        if client is None
        else None
    )
    client = client or TypeSafeClient(http=http)
    shared = {
        "as_of": as_of,
        "recently_sent_prompts": [{"title": p["title"]} for p in recently_sent_prompts],
    }
    batches = []
    views, questions = {}, {}

    def fits(candidate_views, candidate_questions):
        state_size = context_bytes({**shared, "decision_groups": candidate_views})
        sizes = [
            context_bytes(q.model_dump(mode="json"))
            for q in candidate_questions.values()
        ]
        return (
            state_size + max(sizes) <= MAX_QUESTION_CONTEXT_BYTES
            and state_size + sum(sizes) <= MAX_REQUEST_CONTEXT_BYTES
        )

    for group in groups:
        key = group["id"]
        view = compact_decision_view(decision_selection_view(group))
        question = ChoiceQuestion(
            instructions=SELECTION_INSTRUCTION + f"\nGroup: {key}",
            criteria={
                "high": "A consequential and timely decision or personal opportunity.",
                "worthwhile": "A useful distinct conversation with a clear payoff.",
                "none": "Little new value relative to the person's existing requests.",
            },
        )
        if views and not fits({**views, key: view}, {**questions, key: question}):
            batches.append((views, questions))
            views, questions = {}, {}
        views[key], questions[key] = view, question
        if not fits(views, questions):
            if http is not None:
                await http.aclose()
            raise SelectionInputError(
                f"Complete decision group exceeds selection context: {key}"
            )
    if views:
        batches.append((views, questions))
    if len(batches) > MAX_SELECTION_REQUESTS:
        if http is not None:
            await http.aclose()
        raise SelectionInputError("Complete decision assessment exceeds request budget")
    semaphore = asyncio.Semaphore(4)

    async def assess(views, questions):
        async with semaphore:
            return await client.evaluate(
                model=model,
                state={**shared, "decision_groups": views},
                questions=questions,
                scenario="chat_suggestion_facts",
            )

    try:
        async with asyncio.TaskGroup() as tasks:
            pending = [tasks.create_task(assess(v, q)) for v, q in batches]
        judgments = {
            key: answer.model_dump(mode="json")
            for task in pending
            for key, answer in task.result().answers.items()
        }
        # Probabilities break ties within the native priority band; they are
        # model ranking signals, not estimates of financial benefit.
        candidates = [g for g in groups if judgments[g["id"]]["choice"] != "none"]
        candidates.sort(
            key=lambda g: (
                {"high": 0, "worthwhile": 1}[judgments[g["id"]]["choice"]],
                -judgments[g["id"]]["probabilities"][judgments[g["id"]]["choice"]],
                g["id"],
            )
        )
        return candidates[:5], judgments
    finally:
        if http is not None:
            await http.aclose()
