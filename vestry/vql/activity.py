"""Native identities for UI activity, with data retained by their source owner."""


def project_result_activity(payload):
    return {
        "protocol": "vql/1",
        "items": {
            name: {
                key: value
                for key, value in item.items()
                if key
                not in {"columns", "rows", "evidence", "row_evidence", "cell_evidence"}
            }
            for name, item in payload["items"].items()
        },
        **({"committed": payload["committed"]} if "committed" in payload else {}),
    }
