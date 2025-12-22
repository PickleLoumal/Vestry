"""
查询Firefly III中的债务状况

Usage:
    python scripts/check_liabilities.py
"""

import asyncio
import os
from typing import Any

import httpx
from dotenv import load_dotenv

# Load environment variables
config_dir = os.path.join(os.path.dirname(__file__), "..", "config")
env_local = os.path.join(config_dir, ".env.local")
env_headless = os.path.join(config_dir, "firefly-headless.env")

if os.path.exists(env_local):
    load_dotenv(env_local)
if os.path.exists(env_headless):
    load_dotenv(env_headless)

# Get API configuration
API_URL = (os.getenv("FIREFLY_API_URL", "")).rstrip("/")
API_TOKEN = os.getenv("FIREFLY_API_TOKEN", "")

if not API_URL or not API_TOKEN:
    print("❌ 错误: 未找到 FIREFLY_API_URL 或 FIREFLY_API_TOKEN")
    print("   请检查 config/.env.local 或 config/firefly-headless.env")
    exit(1)


async def get_liabilities() -> None:
    """获取并显示所有债务账户信息"""
    headers = {
        "Authorization": f"Bearer {API_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    print("=" * 60)
    print("📊 债务状况查询")
    print("=" * 60)
    print()

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 获取所有负债账户
        liability_response = await client.get(
            f"{API_URL}/api/v1/accounts?type=liabilities&limit=100",
            headers=headers,
        )
        if liability_response.status_code != 200:
            print(f"❌ 获取负债账户失败: {liability_response.status_code}")
            return

        liability_accounts = liability_response.json().get("data", [])

        # 获取所有资产账户（检查是否有负余额的信用卡等）
        asset_response = await client.get(
            f"{API_URL}/api/v1/accounts?type=asset&limit=100",
            headers=headers,
        )
        if asset_response.status_code != 200:
            print(f"❌ 获取资产账户失败: {asset_response.status_code}")
            return

        asset_accounts = asset_response.json().get("data", [])

    if not liability_accounts and not any(
        float(acc.get("attributes", {}).get("current_balance", 0) or 0) < 0
        for acc in asset_accounts
    ):
        print("✅ 未发现负债账户")
        return

    # 汇率（简化版，实际应该从配置读取）
    rates = {
        "HKD": 1.0,
        "USD": 7.8,
        "CNY": 1.1,
        "EUR": 8.5,
    }

    total_liabilities_hkd = 0.0
    liabilities_list = []

    print("【负债账户】")
    print("-" * 60)

    for acc in liability_accounts:
        attrs = acc.get("attributes", {})
        name = attrs.get("name", "Unknown")
        balance = float(attrs.get("current_balance", 0) or 0)
        currency = attrs.get("currency_code", "HKD")
        account_role = attrs.get("account_role", "")

        # 负债账户的余额通常是负数，表示欠款
        liability_amount = abs(balance)
        rate = rates.get(currency, 1.0)
        liability_hkd = liability_amount * rate
        total_liabilities_hkd += liability_hkd

        liabilities_list.append({
            "name": name,
            "amount": liability_amount,
            "currency": currency,
            "amount_hkd": liability_hkd,
            "role": account_role,
        })

        print(f"  • {name}")
        print(f"    余额: {liability_amount:,.2f} {currency} ({liability_hkd:,.2f} HKD)")
        if account_role:
            print(f"    类型: {account_role}")
        print()

    # 检查资产账户中的负余额（信用卡债务等）
    print("【资产账户中的债务（负余额）】")
    print("-" * 60)
    has_negative_assets = False

    for acc in asset_accounts:
        attrs = acc.get("attributes", {})
        name = attrs.get("name", "Unknown")
        balance = float(attrs.get("current_balance", 0) or 0)
        currency = attrs.get("currency_code", "HKD")
        account_role = attrs.get("account_role", "")

        if balance < 0:
            has_negative_assets = True
            debt_amount = abs(balance)
            rate = rates.get(currency, 1.0)
            debt_hkd = debt_amount * rate
            total_liabilities_hkd += debt_hkd

            liabilities_list.append({
                "name": name,
                "amount": debt_amount,
                "currency": currency,
                "amount_hkd": debt_hkd,
                "role": account_role or "asset",
            })

            print(f"  • {name}")
            print(f"    欠款: {debt_amount:,.2f} {currency} ({debt_hkd:,.2f} HKD)")
            if account_role:
                print(f"    类型: {account_role}")
            print()

    if not has_negative_assets:
        print("  ✅ 无负余额资产账户")
        print()

    # 汇总
    print("=" * 60)
    print("【债务汇总】")
    print("=" * 60)
    print(f"总债务金额: {total_liabilities_hkd:,.2f} HKD")
    print(f"债务账户数量: {len(liabilities_list)}")
    print()

    # 按货币分类
    print("【按货币分类】")
    print("-" * 60)
    by_currency: dict[str, float] = {}
    for item in liabilities_list:
        currency = item["currency"]
        if currency not in by_currency:
            by_currency[currency] = 0.0
        by_currency[currency] += item["amount"]

    for currency, amount in sorted(by_currency.items(), key=lambda x: x[1], reverse=True):
        rate = rates.get(currency, 1.0)
        amount_hkd = amount * rate
        print(f"  {currency}: {amount:,.2f} ({amount_hkd:,.2f} HKD)")

    print()
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(get_liabilities())

