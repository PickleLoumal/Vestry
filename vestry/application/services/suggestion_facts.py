"""Preserve attributed research evidence for personalized question generation."""

from __future__ import annotations

import json
from typing import Any

DECISION_EVIDENCE_VERSION = "question-evidence-groups@4"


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
