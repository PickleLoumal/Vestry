"""Bind an explicit answer selection to immutable VQL coordinates."""

from vestry.attribution.anchors import citation_anchor, fact_anchor, value_anchor
from vestry.vql.coordinates import field_reference, result_reference
from vestry.vql.projection import complete_metric


def selection(bundle):
    """Store the ordered selection with each result root for checkpoint replay."""
    plan = bundle.get("plan") or {}
    if delivery := plan.get("deliver"):
        names = bundle["outputs"]
    elif publish := plan.get("publish"):
        names = list(publish)
    else:
        return None
    return {
        "results": [
            {"name": name, "id": bundle["items"][name]["result_id"]} for name in names
        ],
        "delivery": delivery,
    }


def coordinates(spec, lookup, datatype):
    """One incomplete result invalidates the entire requested vector."""
    if not spec:
        return ()
    refs = []
    for target in spec["results"]:
        rid = target["id"]
        item = lookup(target)
        if (
            not item
            or item["coverage"] != "complete"
            or item["availability"] != "available"
        ):
            return ()
        if not (delivery := spec["delivery"]):
            if not complete_metric(item) or datatype(target, "value") != "decimal":
                return ()
            refs.append(field_reference(rid, 0, "value"))
        elif item["relation"]["view"] == "projection_events":
            if not item["rows"] or item.get("rows_previewed") is not None:
                return ()
            for i in range(len(item["rows"])):
                refs.extend(
                    field_reference(rid, i, k)
                    for k in (
                        "occurrence_key",
                        "source",
                        "kind",
                        "posting_date",
                        "cash_date",
                        "amount",
                    )
                )
        else:
            if len(item["rows"]) != 1:
                return ()
            for field in delivery["fields"]:
                kind = datatype(target, field)
                # Only a complete path proves absence of a reserve breach.
                if kind == "null" and field != "first_shortfall":
                    return ()
                if kind in (None, "missing"):
                    return ()
                refs.append(field_reference(rid, 0, field))
    return tuple(refs)


def publication_draft(refs, index):
    """Render only the exact selection authorized by the sealed plan."""
    first = index.result_roots[refs[0].partition("#")[0]]
    spec = first.metadata["vql_result"].get("publication")

    def manifest(target):
        root = index.result_roots.get(result_reference(target["id"]))
        if root and root.metadata["vql_result"].get("publication") == spec:
            return root.metadata["vql_result"]
        return None

    def datatype(target, field):
        cell = index.evidence_for_reference(field_reference(target["id"], 0, field))
        if cell and cell.quantity:
            return "decimal"
        return cell.literal.datatype if cell and cell.literal else None

    if tuple(refs) != coordinates(spec, manifest, datatype):
        return ""
    cells = {ref: index.evidence_for_reference(ref) for ref in refs}
    if not all(cells.values()):
        return ""
    if not (delivery := spec["delivery"]):
        return "\n\n".join(fact_anchor(ref) for ref in refs)

    zh = delivery["language"] == "zh"
    groups = [
        t for t in spec["results"] if manifest(t)["relation"]["view"] == "projection"
    ]
    grouped = len(groups) > 1
    # Compare declared occurrences by identity and full value. The heading
    # comes from the dated source cells, never a date parsed from a query name.
    common = None
    if grouped:
        for group in groups:
            events = manifest(group)["scope"]["assumptions"]["events"]
            current = {event["name"]: event for event in events}
            common = (
                current
                if common is None
                else {
                    name: event
                    for name, event in common.items()
                    if current.get(name) == event
                }
            )
    blocks = []
    events = {
        manifest(target)["scope"]["projection_id"]: target
        for target in spec["results"]
        if manifest(target)["relation"]["view"] == "projection_events"
    }
    for target in groups:
        item = manifest(target)
        rid = target["id"]
        details = []
        if event := events.get(item["scope"]["projection_id"]):
            eid = event["id"]
            for row in range(len(manifest(event)["rows"])):
                if grouped:
                    key = cells[
                        field_reference(eid, row, "occurrence_key")
                    ].display_value
                    source = cells[field_reference(eid, row, "source")].display_value
                    if key in common or source != "assumption":
                        continue
                line = _event_line(cells, eid, row, zh)
                if not line:
                    return ""
                details.append(line)
        if grouped:
            heading = " · ".join(details) or target["name"].replace("_", " ")
            blocks.append("**" + heading + "**")
        for field in delivery["fields"]:
            ref = field_reference(rid, 0, field)
            column = item["columns"][field]
            label = column["labels"]["zh"] if zh else column["label"]
            cell = cells[ref]
            if cell.literal and cell.literal.datatype == "null":
                value = ("无" if zh else "None") + citation_anchor((ref,))
            else:
                value = value_anchor(ref)
            blocks.append(f"{label}: {value}")
        if not grouped:
            blocks.extend(details)
    return "\n\n".join(blocks)


def _event_line(cells, rid, row, zh):
    def ref(key):
        return field_reference(rid, row, key)

    kind = cells[ref("kind")].display_value
    source = cells[ref("source")].display_value
    if source == "subscription" and kind == "expense":
        kind = "subscription"
    labels = {
        "income": ("收入", "Income"),
        "expense": ("支出", "Expense"),
        "principal": ("本金", "Principal"),
        "subscription": ("订阅支出", "Subscription expense"),
        "transfer": ("内部转账", "Internal transfer"),
        "transfer_in": ("转入", "Transfer in"),
        "transfer_out": ("转出", "Transfer out"),
    }
    if kind not in labels:
        return ""
    label = labels[kind][0 if zh else 1]
    text = (
        f"{label}: {value_anchor(ref('amount'))} · {value_anchor(ref('posting_date'))}"
    )
    settlement = cells[ref("cash_date")].literal
    if (
        settlement.datatype != "null"
        and settlement.lexical_value != cells[ref("posting_date")].literal.lexical_value
    ):
        text += (" · 结算日 " if zh else ", settled ") + value_anchor(ref("cash_date"))
    return text
