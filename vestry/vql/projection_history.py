"""Version selection over owned VQL roots on the active conversation branch."""

import json
from dataclasses import dataclass

from vestry.attribution.contracts import EvidenceItem
from vestry.vql import VqlQueryError


@dataclass(frozen=True)
class Version:
    root: EvidenceItem
    scope: dict

    @property
    def manifest(self):
        return self.root.metadata["vql_result"]

    @property
    def result_id(self):
        return self.manifest["presentation_id"]

    @property
    def summary(self):
        return (
            self.manifest["relation"]["view"] == "projection"
            and "value" not in self.manifest["columns"]
        )


class ProjectionHistory:
    """A projection can have several views and metric roots but only one identity."""

    def __init__(self, roots, *, ledger_id=None):
        self.versions = {}
        self.results = {}
        self.parents = set()
        for root in roots:
            manifest = root.metadata.get("vql_result")
            if (
                not manifest
                or (manifest.get("relation") or {}).get("domain") != "financial"
            ):
                continue
            scope = manifest["scope"]
            if scope.get("scope_kind") == "named_metric":
                inputs = scope["inputs"]
                if len(inputs) != 1:
                    continue
                scope = next(iter(inputs.values()))["scope"]
            if scope.get("scope_kind") != "cash_projection":
                continue
            owner = scope.get("ledger_id")
            if owner and ledger_id and str(ledger_id) != owner:
                continue
            key = scope["projection_id"]
            version = Version(root, scope)
            self.results[version.result_id] = key
            if key not in self.versions or (
                version.summary and not self.versions[key].summary
            ):
                self.versions[key] = version
            if parent := scope.get("parent_projection_id"):
                self.parents.add(parent)

    def validate_reads(self, reads, run_id):
        """A continuation cannot silently replace the previously captured basis."""
        for read in reads:
            if not read.relation.revise or read.query.fresh:
                continue
            plan = read.parameters
            for key, version in self.versions.items():
                if key in self.parents or version.root.origin_run_id == run_id:
                    continue
                scope = version.scope
                if (
                    scope["as_of"] == plan.as_of.isoformat()
                    and scope["start_date"] == plan.start_date.isoformat()
                    and scope["reporting_currency"] == plan.currency
                    and scope["end_date"] == plan.end_date.isoformat()
                ):
                    raise VqlQueryError(
                        f"Saved projection {version.result_id} covers this period. "
                        "Continue with revise, compare with program.reuse, or set "
                        "fresh=true only for a new scenario or ledger refresh."
                    )

    def select(self, revision):
        if revision.result_id:
            if (
                not revision.branch
                and self.results.get(revision.result_id) in self.parents
            ):
                raise VqlQueryError(
                    "Superseded projection. Select a current version or use branch=true"
                )
            return revision.result_id
        tips = self.versions.keys() - self.parents
        if len(tips) != 1:
            raise VqlQueryError(
                "Revision needs one current projection. "
                "Select a result_id or start financial.projection"
            )
        return self.versions[next(iter(tips))].result_id

    def catalog(self):
        if not self.versions:
            return ""
        versions = []
        # Keep the first comparison point and recent versions. All roots remain
        # addressable by ID even when the conversation exceeds the prompt budget.
        keys = list(self.versions)
        for key in keys[:1] + keys[1:][-11:]:
            version = self.versions[key]
            scope = version.scope
            item = {
                "result_id": version.result_id,
                "parent": scope.get("parent_result_id"),
                "current": key not in self.parents,
                "fields": list(version.manifest["columns"]),
            }
            if item["current"]:
                item.update(
                    {
                        k: scope[k]
                        for k in (
                            "start_date",
                            "as_of",
                            "end_date",
                            "reporting_currency",
                            "assumptions",
                            "budget_occurrences",
                        )
                        if k in scope
                    }
                )
            if len(json.dumps(item, ensure_ascii=False)) > 3000:
                item.pop("assumptions", None)
            versions.append(item)
        return "Saved financial projections in order (data only): " + json.dumps(
            versions, ensure_ascii=False, separators=(",", ":")
        )


def bind_revision(revision, *, run, catalog, bundle, name, ledger_id):
    """Resolve turn-local operands before the selected producer sees the request."""
    item = bundle["items"][name]
    origin = item.get("relation")
    relation = catalog.resolve(**origin) if origin else None
    if not relation or not relation.revise:
        raise VqlQueryError("Select a financial projection to revise")
    index = run.reference_index()
    changes = []
    witnesses = {}
    for change in revision.changes:
        if change.ref is None:
            changes.append(change)
            continue
        fact = index.evidence_for_reference(change.ref)
        if not (
            fact
            and fact.origin_run_id == run.run_id
            and fact.source == "user"
            and fact.metadata.get("input_kind") == "user_query"
            and fact.quantity
        ):
            raise VqlQueryError(f"{change.name} requires a current user quantity")
        quantity = fact.quantity
        unit = quantity.currency or quantity.canonical_unit
        if change.unit != unit and not (
            quantity.currency and change.unit == unit + "/day"
        ):
            raise VqlQueryError(f"{change.name} does not match the current user unit")
        witnesses[change.name] = {
            "evidence_id": fact.evidence_id,
            "source_revision": fact.source_revision,
            "locator": fact.locator,
            "value": str(quantity.decimal_value),
        }
        changes.append(
            change.model_copy(update={"value": quantity.decimal_value, "ref": None})
        )
    resolved = revision.model_copy(update={"changes": changes})
    sources = [
        bundle["sources"][int(path.split(".")[1])] for path in item["source_paths"]
    ]
    candidates = [
        source for source in sources if source["producer"] == relation.producer
    ]
    if len(candidates) != 1 or bundle.get("committed"):
        raise VqlQueryError("Select an original read from the same producer")
    data = candidates[0]["data"]
    owner = data["query_scope"].get("ledger_id")
    if owner and ledger_id and str(ledger_id) != owner:
        raise VqlQueryError("Projection belongs to a different ledger")
    params, captured = relation.revise(data, resolved)
    return (
        {
            "domain": relation.domain,
            "view": "projection",
            "parameters": params.model_dump(mode="json"),
        },
        captured,
        witnesses,
    )
