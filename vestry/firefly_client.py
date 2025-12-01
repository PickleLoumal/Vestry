"""
Firefly API client for Vestry.

Provides simple pagination to pull transactions for hydration into Beancount.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Tuple

import requests
from dotenv import load_dotenv


def load_env() -> None:
    config_dir = os.path.join(os.path.dirname(__file__), "..", "config")
    env_local = os.path.join(config_dir, ".env.local")
    env_headless = os.path.join(config_dir, "firefly-headless.env")

    # Priority 1: .env.local (user overrides)
    if os.path.exists(env_local):
        load_dotenv(env_local)

    # Priority 2: firefly-headless.env (server config, has APP_URL)
    if os.path.exists(env_headless):
        load_dotenv(env_headless)

    # Polyfill FIREFLY_API_URL from APP_URL if missing
    if not os.getenv("FIREFLY_API_URL") and os.getenv("APP_URL"):
        os.environ["FIREFLY_API_URL"] = os.getenv("APP_URL")


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"[vestry] Missing env var: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def get_client() -> Tuple[str, Dict[str, str]]:
    load_env()
    api_url = require_env("FIREFLY_API_URL").rstrip("/")
    token = require_env("FIREFLY_API_TOKEN")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    return api_url, headers


def fetch_transactions_page(page: int = 1, limit: int = 50) -> Dict:
    """Fetch a single page of transactions (raw Firefly response)."""
    api_url, headers = get_client()
    url = f"{api_url}/api/v1/transactions?limit={limit}&page={page}"
    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code != 200:
        raise RuntimeError(f"Firefly fetch failed {resp.status_code}: {resp.text}")
    return resp.json()


def fetch_transactions(limit: int = 50, max_pages: int = 50) -> List[Dict]:
    """Fetch transactions with basic pagination."""
    api_url, headers = get_client()
    page = 1
    results: List[Dict] = []

    while page <= max_pages:
        url = f"{api_url}/api/v1/transactions?limit={limit}&page={page}"
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            print(f"[vestry] Firefly fetch failed {resp.status_code}: {resp.text}", file=sys.stderr)
            break
        data = resp.json().get("data", [])
        if not data:
            break
        results.extend(data)
        page += 1

    return results


def fetch_accounts_by_type(account_type: str) -> List[Dict]:
    """Fetch all accounts of a given type (asset, liabilities, expense, revenue)."""
    api_url, headers = get_client()
    url = f"{api_url}/api/v1/accounts?type={account_type}&limit=100"
    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code != 200:
        print(f"[vestry] Firefly accounts fetch failed {resp.status_code}: {resp.text}", file=sys.stderr)
        return []
    return resp.json().get("data", [])


def fetch_account_balances() -> Dict[str, Dict]:
    """
    Fetch current balances for all asset and liability accounts.
    Returns dict: { account_name: { type, balance, currency } }
    """
    result = {}
    
    for acct_type in ["asset", "liabilities"]:
        accounts = fetch_accounts_by_type(acct_type)
        for acc in accounts:
            attrs = acc.get("attributes", {})
            name = attrs.get("name", "Unknown")
            balance = float(attrs.get("current_balance", 0) or 0)
            currency = attrs.get("currency_code", "HKD")
            result[name] = {
                "type": acct_type,
                "balance": balance,
                "currency": currency,
            }
    
    return result
