"""Read named per-user usage from Cloudflare's native request aggregates.

Uses custom metadata dimensions explicitly: User Insights' Access identity
dimensions do not automatically resolve Vestry usernames. No prompts are read.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx

QUERY = """
query Usage(
  $account: string!,
  $filter: AccountAiGatewayRequestsAdaptiveGroupsFilter_InputObject!
) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      users: aiGatewayRequestsAdaptiveGroups(limit: 10000, filter: $filter) {
        count
        dimensions {
          userId: metadataValue(key: "user_id")
          username: metadataValue(key: "username")
          sessionId: metadataValue(key: "session_id")
          sampleInterval
        }
        sum { tokensIn tokensOut cost }
      }
      total: aiGatewayRequestsAdaptiveGroups(limit: 1, filter: $filter) {
        count
        sum { tokensIn tokensOut cost }
      }
    }
  }
}
"""


def read_usage(*, token: str, account: str, gateway: str, start: str, end: str) -> dict:
    # The request dataset is minute-grained. A 10:29:32 lower bound excludes
    # requests recorded in the 10:29 minute, even if they completed after :32.
    for boundary in (start, end):
        value = datetime.fromisoformat(boundary)
        if value.tzinfo is None or value.second or value.microsecond:
            raise ValueError("Use timezone-aware, minute-aligned analytics bounds")
    response = httpx.post(
        "https://api.cloudflare.com/client/v4/graphql",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "query": QUERY,
            "variables": {
                "account": account,
                "filter": {
                    "gateway": gateway,
                    "datetime_geq": start,
                    "datetime_lt": end,
                },
            },
        },
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise RuntimeError(json.dumps(payload["errors"]))
    accounts = payload["data"]["viewer"]["accounts"]
    if len(accounts) != 1:
        raise RuntimeError("Cloudflare did not return the requested account")
    result = accounts[0]
    if len(result["users"]) >= 10000:
        raise RuntimeError("Group limit reached; query a shorter time range")
    return result


def summarize(result: dict) -> dict:
    users = {}
    unsampled = True
    for row in result["users"]:
        dimensions = row["dimensions"]
        user_id = dimensions["userId"]
        user = users.setdefault(
            user_id,
            {
                "user_id": user_id,
                "usernames": set(),
                "session_ids": set(),
                "requests": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": Decimal(0),
            },
        )
        if dimensions["username"]:
            user["usernames"].add(dimensions["username"])
        if dimensions["sessionId"]:
            user["session_ids"].add(dimensions["sessionId"])
        unsampled = unsampled and dimensions["sampleInterval"] == 1
        user["requests"] += row["count"]
        user["input_tokens"] += row["sum"]["tokensIn"]
        user["output_tokens"] += row["sum"]["tokensOut"]
        user["cost_usd"] += Decimal(str(row["sum"]["cost"]))
    total = (
        result["total"][0]
        if result["total"]
        else {"count": 0, "sum": {"tokensIn": 0, "tokensOut": 0, "cost": 0}}
    )
    reconciled = (
        sum(u["requests"] for u in users.values()) == total["count"]
        and sum(u["input_tokens"] for u in users.values()) == total["sum"]["tokensIn"]
        and sum(u["output_tokens"] for u in users.values()) == total["sum"]["tokensOut"]
        and abs(
            sum((u["cost_usd"] for u in users.values()), Decimal(0))
            - Decimal(str(total["sum"]["cost"]))
        )
        < Decimal("0.000000001")
    )
    for user in users.values():
        user["usernames"] = sorted(user["usernames"])
        user["session_ids"] = sorted(user["session_ids"])
        user["cost_usd"] = str(user["cost_usd"])
    return {
        "source": "Cloudflare GraphQL aiGatewayRequestsAdaptiveGroups",
        "unsampled": unsampled,
        "user_totals_match_gateway_total": reconciled,
        "users": sorted(users.values(), key=lambda u: u["user_id"]),
        "gateway_total": total,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    parser.add_argument("--gateway", default="vestry")
    parser.add_argument(
        "--start", required=True, help="Inclusive minute-aligned ISO timestamp"
    )
    parser.add_argument(
        "--end", required=True, help="Exclusive minute-aligned ISO timestamp"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        parser.error("Set CLOUDFLARE_API_TOKEN to a token with Analytics read access")
    raw = read_usage(
        token=token,
        account=args.account,
        gateway=args.gateway,
        start=args.start,
        end=args.end,
    )
    report = summarize(raw)
    report.update(gateway=args.gateway, start=args.start, end=args.end)
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(serialized + "\n")
    print(serialized)
    if not report["user_totals_match_gateway_total"]:
        raise SystemExit("Per-user totals do not reconcile with the gateway total")


if __name__ == "__main__":
    main()
