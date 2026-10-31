"""Check native table bindings against their immutable result manifests."""


def walk_blocks(blocks):
    for block in blocks:
        yield block
        yield from walk_blocks(block.get("blocks", ()))
        for item in block.get("items", ()):
            yield from walk_blocks(item.get("blocks", ()))


def citation_coverage(document, graph):
    verifiable = {
        c["claim_id"] for c in graph["claims"] if c["verifiability"] == "verifiable"
    }
    bound = {e["claim_id"] for e in graph["edges"] if e["bindings"]}
    native_cells = {
        cell["cell_id"]
        for table in walk_blocks(document["blocks"])
        if table.get("result_evidence_id")
        for row in table["rows"]
        for cell in row
    }
    native = {
        span["claim_id"]
        for span in graph["answer_spans"]
        if span["start"]["container_id"] in native_cells
    }
    verified = {
        a["claim_id"]
        for a in graph["assessments"]
        if a["status"] in {"verified_direct", "verified_derived"}
    }
    return {
        "verifiable_claims": len(verifiable),
        "bound_claims": len(verifiable & bound),
        "native_claims": len(native & verifiable),
        "model_authored_claims": len(verifiable - native),
        "bound_model_authored_claims": len((verifiable - native) & bound),
        "verified_claims": len(verified & verifiable),
    }


def check_native_tables(document, graph):
    evidence = {item["evidence_id"]: item for item in graph["evidence"]}
    edges = {edge["edge_id"]: edge for edge in graph["edges"]}
    claims_by_cell = {}
    for span in graph["answer_spans"]:
        claims_by_cell.setdefault(span["start"]["container_id"], set()).add(span["claim_id"])
    edges_by_claim = {}
    for edge in edges.values():
        edges_by_claim.setdefault(edge["claim_id"], []).append(edge)
    table_rows = []
    bound_fields = 0
    empty_fields = 0
    for table in walk_blocks(document["blocks"]):
        root_id = table.get("result_evidence_id")
        if not root_id:
            continue
        root = evidence[root_id]
        manifest = root["metadata"]["vql_result"]
        by_locator = {
            item["locator"]: item
            for item in evidence.values()
            if (item["origin_run_id"], item["origin_call_id"])
            == (root["origin_run_id"], root["origin_call_id"])
        }
        bindings_by_locator = manifest.get("evidence_bindings", {})
        assert len(table["rows"]) == len(manifest["rows"])
        table_rows.append(len(table["rows"]))
        for row, source_row in zip(table["rows"], manifest["rows"], strict=True):
            assert len(row) == len(table["result_columns"])
            for cell, column in zip(row, table["result_columns"], strict=True):
                locator = source_row["cells"].get(column)
                if locator is None:
                    assert all(i.get("text") == "—" for i in cell["inlines"])
                    empty_fields += 1
                    continue
                expected = (
                    evidence[bindings_by_locator[locator]]
                    if locator in bindings_by_locator
                    else by_locator[locator]
                )
                values = [i for i in cell["inlines"] if i["type"] == "evidence_value"]
                if expected.get("quantity") is not None or expected["source"] == "web":
                    assert len(values) == 1, (cell["cell_id"], column)
                    bindings = edges[values[0]["edge_id"]]["bindings"]
                else:
                    assert not values, (cell["cell_id"], column)
                    assert all(i["type"] == "text" for i in cell["inlines"])
                    assert "".join(i["text"] for i in cell["inlines"]) == expected["display_value"]
                    bindings = [
                        binding
                        for claim in claims_by_cell[cell["cell_id"]]
                        for edge in edges_by_claim[claim]
                        for binding in edge["bindings"]
                    ]
                assert {b["evidence_id"] for b in bindings} == {expected["evidence_id"]}
                bound_fields += 1
    return {
        "table_rows": table_rows,
        "bound_fields": bound_fields,
        "empty_fields": empty_fields,
    }
