"""Source dependencies shared by import, answer projection and verification."""


class EvidenceDependencies:
    def __init__(self, evidence, formulas):
        self.evidence = {item.evidence_id: item for item in evidence}
        self.formulas = {formula.output_evidence_id: formula for formula in formulas}
        self.by_locator = {
            (item.origin_run_id, item.origin_call_id, item.locator): item.evidence_id
            for item in evidence
        }

    def closure(self, evidence_ids):
        """Keep requested order, then append each transitive input once."""
        ordered = list(dict.fromkeys(evidence_ids))
        seen = set(ordered)
        index = 0
        while index < len(ordered):
            for identity in self.inputs(ordered[index]):
                if identity not in seen:
                    ordered.append(identity)
                    seen.add(identity)
            index += 1
        return tuple(ordered)

    def inputs(self, evidence_id):
        yield from self.source_inputs(evidence_id)
        if formula := self.formulas.get(evidence_id):
            yield from formula.input_evidence_ids

    def source_inputs(self, evidence_id):
        for identity, locator in self.references(self.evidence[evidence_id]):
            if identity := identity or self.by_locator.get(locator):
                yield identity

    @staticmethod
    def references(item):
        """Dependencies in their canonical ID or producer-owned coordinate form."""
        for path in item.metadata.get("state_input_locators", ()):
            # Null state inputs live in the captured record; typed inputs have
            # their own evidence identities and must survive graph projection.
            yield None, (item.origin_run_id, item.origin_call_id, path)
        if manifest := item.metadata.get("vql_result"):
            bindings = manifest.get("evidence_bindings", {})
            paths = [
                item.locator.rsplit(".", 1)[0] + ".row_count",
                *(path for row in manifest["rows"] for path in row["cells"].values()),
            ]
            for path in paths:
                yield (
                    bindings.get(path),
                    (item.origin_run_id, item.origin_call_id, path),
                )


def replay_record_ordinals(snapshot, evidence_ids):
    """Select the same proof closure as import, retaining persisted ordinals."""
    selected = set(
        EvidenceDependencies(snapshot.evidence, snapshot.formulas).closure(evidence_ids)
    )
    span_ids = {
        span_id
        for item in snapshot.evidence
        if item.evidence_id in selected
        for span_id in item.source_span_ids
    }
    source_ids = {
        span.source_id for span in snapshot.evidence_spans if span.span_id in span_ids
    }
    return {
        "sources": tuple(
            i for i, row in enumerate(snapshot.sources) if row.source_id in source_ids
        ),
        "evidence": tuple(
            i for i, row in enumerate(snapshot.evidence) if row.evidence_id in selected
        ),
        "evidence_spans": tuple(
            i
            for i, row in enumerate(snapshot.evidence_spans)
            if row.span_id in span_ids
        ),
        "handles": tuple(
            i for i, row in enumerate(snapshot.handles) if row.evidence_id in selected
        ),
        "formulas": tuple(
            i
            for i, row in enumerate(snapshot.formulas)
            if row.output_evidence_id in selected
        ),
    }
