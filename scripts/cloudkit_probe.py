"""Run with python -m scripts.cloudkit_probe; never touches the ledger."""

import argparse
import json
import os
from uuid import uuid4

from vestry.infrastructure.clients.cloudkit import CloudKitError, CloudKitPrivateClient


def roundtrip(client: CloudKitPrivateClient) -> None:
    name, payload = f"vestry-probe-{uuid4()}", str(uuid4())
    print(json.dumps({"stage": "creating", "record_name": name}), flush=True)
    created = client.create_probe(name, payload)
    tag = created.get("recordChangeTag")
    if not tag:
        raise CloudKitError("MISSING_CHANGE_TAG")
    try:
        fetched = client.fetch_probe(name)
        tag = fetched.get("recordChangeTag") or tag
        if fetched.get("fields", {}).get("payload", {}).get("value") != payload:
            raise CloudKitError("READBACK_MISMATCH")
    finally:
        try:
            client.delete_probe(name, tag)
        except CloudKitError as exc:
            print(
                json.dumps(
                    {"stage": "cleanup_failed", "record_name": name, "code": exc.code}
                )
            )
            raise
    print(json.dumps({"stage": "roundtrip", "readback_matched": True, "deleted": True}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["status", "roundtrip"])
    args = parser.parse_args()
    keys = (
        "VESTRY_CLOUDKIT_CONTAINER",
        "VESTRY_CLOUDKIT_API_TOKEN",
        "VESTRY_CLOUDKIT_WEB_AUTH_TOKEN",
    )
    missing = [key for key in keys if not os.environ.get(key)]
    if missing:
        print(json.dumps({"ok": False, "missing_environment": missing}))
        return 2
    try:
        client = CloudKitPrivateClient(*(os.environ[key] for key in keys))
        if not client.account_available():
            raise CloudKitError("ACCOUNT_UNAVAILABLE")
        if args.mode == "roundtrip":
            roundtrip(client)
        print(json.dumps({"ok": True, "mode": args.mode}))
        return 0
    except (CloudKitError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
