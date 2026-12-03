"""Native result handles for model and UI, with data retained by their owner."""


def project_result_activity(payload):
    data_keys = {
        "rows",
        "columns",
        "evidence",
        "row_evidence",
        "cell_evidence",
        "rows_previewed",
    }
    return {
        "protocol": "vql/1",
        "items": {
            name: {
                **{key: value for key, value in item.items() if key not in data_keys},
                "columns": {
                    field: {"type": schema["type"]} if "type" in schema else {}
                    for field, schema in item["columns"].items()
                },
            }
            for name, item in payload["items"].items()
        },
        **({"committed": payload["committed"]} if "committed" in payload else {}),
    }
