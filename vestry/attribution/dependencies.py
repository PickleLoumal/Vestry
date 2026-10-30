"""Source dependencies shared by import, answer projection and verification."""


class EvidenceDependencies:
    def __init__(self, evidence, formulas):
        self.evidence = {item.evidence_id: item for item in evidence}
        self.formulas = {formula.output_evidence_id: formula for formula in formulas}
        self.by_locator = {
            (item.origin_run_id, item.origin_call_id, item.locator): item.evidence_id
            for item in evidence
        }

    def inputs(self, evidence_id):
        item = self.evidence[evidence_id]
        for path in item.metadata.get("state_input_locators", ()):
            # Null state inputs live in the captured record; typed inputs have
            # their own evidence identities and must survive graph projection.
            if identity := self.by_locator.get(
                (item.origin_run_id, item.origin_call_id, path)
            ):
                yield identity
        if manifest := item.metadata.get("vql_result"):
            bindings = manifest.get("evidence_bindings", {})
            paths = [
                item.locator.rsplit(".", 1)[0] + ".row_count",
                *(path for row in manifest["rows"] for path in row["cells"].values()),
            ]
            for path in paths:
                if identity := bindings.get(path) or self.by_locator.get(
                    (item.origin_run_id, item.origin_call_id, path)
                ):
                    yield identity
        if formula := self.formulas.get(evidence_id):
            yield from formula.input_evidence_ids
