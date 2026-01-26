#!/usr/bin/env python3
"""
Delete specific accounts from Firefly III.

Usage:
  python scripts/firefly/delete_account.py "[调整]"
  python scripts/firefly/delete_account.py "Account Name 1" "Account Name 2"
"""
from __future__ import annotations

import os
import sys

import requests
from dotenv import load_dotenv


def load_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
    if os.path.exists(env_path):
        load_dotenv(env_path)


def get_api_client() -> tuple[str, dict[str, str]]:
    load_env()
    api_url = os.getenv("FIREFLY_API_URL", "").rstrip("/")
    token = os.getenv("FIREFLY_API_TOKEN", "")
    
    if not api_url or not token:
        print("[delete] Missing FIREFLY_API_URL or FIREFLY_API_TOKEN", file=sys.stderr)
        sys.exit(1)
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    return api_url, headers


def find_account(api_url: str, headers: dict[str, str], name: str) -> int | None:
    """Find account by name, return ID if found."""
    for acc_type in ["asset", "liabilities", "expense", "revenue"]:
        page = 1
        while True:
            resp = requests.get(
                f"{api_url}/api/v1/accounts?type={acc_type}&page={page}",
                headers=headers,
                timeout=30,
            )
            if resp.status_code != 200:
                break
            
            data = resp.json()
            for acc in data.get("data", []):
                if acc["attributes"]["name"] == name:
                    return int(acc["id"])
            
            meta = data.get("meta", {}).get("pagination", {})
            if page >= meta.get("total_pages", 1):
                break
            page += 1
    
    return None


def delete_account(api_url: str, headers: dict[str, str], account_id: int) -> bool:
    """Delete account by ID."""
    resp = requests.delete(
        f"{api_url}/api/v1/accounts/{account_id}",
        headers=headers,
        timeout=10,
    )
    return resp.status_code == 204


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/firefly/delete_account.py <account_name> [account_name2 ...]")
        sys.exit(1)
    
    account_names = sys.argv[1:]
    api_url, headers = get_api_client()
    
    for name in account_names:
        print(f"[delete] Looking for account: {name}")
        account_id = find_account(api_url, headers, name)
        
        if account_id is None:
            print(f"[delete] Account not found: {name}")
            continue
        
        print(f"[delete] Found account ID: {account_id}")
        
        if delete_account(api_url, headers, account_id):
            print(f"[delete] ✓ Deleted: {name}")
        else:
            print(f"[delete] ✗ Failed to delete: {name}")


if __name__ == "__main__":
    main()
