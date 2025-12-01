"""
Quick Vestry probe to verify Firefly-Headless is reachable and returning data.

Reads FIREFLY_API_URL and FIREFLY_API_TOKEN from env (defaults to config/.env.local),
hits /api/v1/transactions, and prints a short summary.
"""
from __future__ import annotations

import os
import sys
from typing import Any, Dict

import requests
from dotenv import load_dotenv


def load_env() -> None:
    """Load environment variables from config/.env.local if present."""
    env_path = os.path.join(os.path.dirname(__file__), "..", "config", ".env.local")
    load_dotenv(env_path)


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"[vestry:probe] Missing required env var: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def fetch_transactions(api_url: str, token: str) -> Dict[str, Any]:
    url = api_url.rstrip("/") + "/api/v1/transactions?limit=1"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
    except requests.RequestException as exc:
        print(f"[vestry:probe] Failed to reach Firefly: {exc}", file=sys.stderr)
        sys.exit(1)

    if resp.status_code != 200:
        print(
            f"[vestry:probe] Firefly responded with {resp.status_code}: {resp.text}",
            file=sys.stderr,
        )
        sys.exit(1)
    return resp.json()


def format_first_transaction(payload: Dict[str, Any]) -> str:
    data = payload.get("data") or []
    if not data:
        return "No transactions returned (empty ledger)."

    tx = data[0]
    attributes = tx.get("attributes", {})
    date = attributes.get("date", "unknown-date")
    description = attributes.get("description", "no-description")
    # transaction_journals typically contain amounts; pick the first booking
    bookings = attributes.get("transactions") or []
    amount = bookings[0].get("amount", "n/a") if bookings else "n/a"
    currency = bookings[0].get("currency_code", "") if bookings else ""
    return f"{date} | {description} | amount={amount} {currency}".strip()


def main() -> None:
    load_env()
    api_url = require_env("FIREFLY_API_URL")
    token = require_env("FIREFLY_API_TOKEN")

    payload = fetch_transactions(api_url, token)
    summary = format_first_transaction(payload)
    print("[vestry:probe] Firefly reachable.")
    print(f"[vestry:probe] Sample entry -> {summary}")


if __name__ == "__main__":
    main()
