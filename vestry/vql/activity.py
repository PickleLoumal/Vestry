"""Native result handles for model and UI, with data retained by their owner."""


def project_result_activity(payload):
    return {
        "protocol": "vql/1",
        "items": {
            name: {
                **{
                    key: value
                    for key, value in item.items()
                    if key
                    not in {"columns", "rows", "evidence", "row_evidence", "cell_evidence"}
                },
                **({"fields": list(item["columns"])} if "columns" in item else {}),
            }
            for name, item in payload["items"].items()
        },
        **({"committed": payload["committed"]} if "committed" in payload else {}),
    }
