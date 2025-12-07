"""
Firefly III Direct SQL Repository.

Provides high-performance readonly access to Firefly database for:
1. Real-time Net Worth aggregation
2. Historical Cash Flow analysis
3. Expense/Income breakdown
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

import aiomysql
from vestry.config import settings

logger = logging.getLogger(__name__)


class FireflySQLRepository:
    """
    Direct SQL accessor for Firefly III database.
    """

    def __init__(self):
        self.pool = None
        self._rates = settings.default_rates

    async def connect(self):
        """Initialize connection pool if not exists."""
        if not self.pool:
            try:
                self.pool = await aiomysql.create_pool(
                    host=settings.firefly_db_host,
                    port=settings.firefly_db_port,
                    user=settings.firefly_db_user,
                    password=settings.firefly_db_password,
                    db=settings.firefly_db_name,
                    autocommit=True,
                    maxsize=5,
                )
            except Exception as e:
                logger.error(f"Failed to connect to Firefly DB: {e}")
                raise

    async def close(self):
        """Close connection pool."""
        if self.pool:
            self.pool.close()
            await self.pool.wait_closed()

    async def get_net_worth(self) -> dict[str, Any]:
        """
        Calculate Net Worth directly from DB.
        Returns detailed breakdown and totals normalized to Base Currency.
        """
        if not self.pool:
            await self.connect()

        sql = """
        SELECT 
            a.name,
            a.type,
            c.code,
            SUM(j.amount) as balance
        FROM accounts a
        JOIN journal_entries j ON j.account_id = a.id
        JOIN transactions t ON j.transaction_id = t.id
        LEFT JOIN currencies c ON j.currency_id = c.id
        WHERE a.type IN ('Asset', 'Liability') 
          AND t.deleted_at IS NULL
        GROUP BY a.id, c.code, a.name, a.type;
        """

        total_assets = 0.0
        total_liabilities = 0.0
        breakdown = []

        async with self.pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql)
                rows = await cur.fetchall()

                for name, acct_type, currency_code, balance in rows:
                    # Normalize balance
                    currency = currency_code or settings.default_base_currency
                    rate = self._rates.get(currency, 1.0)
                    balance_float = float(balance)
                    balance_base = balance_float * rate

                    if acct_type == "Asset":
                        if balance_base > 0:
                            total_assets += balance_base
                            breakdown.append(
                                {
                                    "name": name,
                                    "value": balance_base,
                                    "allocation": 0,  # Calculated later
                                }
                            )
                        elif balance_base < 0:
                            total_liabilities += abs(balance_base)
                    
                    elif acct_type == "Liability":
                        total_liabilities += abs(balance_base)

        # Calculate allocations
        for item in breakdown:
            if total_assets > 0:
                item["allocation"] = item["value"] / total_assets

        # Sort breakdown
        breakdown.sort(key=lambda x: x["value"], reverse=True)

        return {
            "total_assets": total_assets,
            "total_liabilities": total_liabilities,
            "net_worth": total_assets - total_liabilities,
            "assets_breakdown": breakdown,
        }

    async def get_monthly_cashflow(self, months: int = 12) -> list[dict[str, Any]]:
        """
        Aggregate monthly income and expense.
        """
        if not self.pool:
            await self.connect()

        sql = """
        SELECT 
            DATE_FORMAT(t.transaction_date, '%Y-%m') as month,
            c.code,
            SUM(CASE WHEN a.type = 'Revenue' THEN j.amount ELSE 0 END) as income_raw,
            SUM(CASE WHEN a.type = 'Expense' THEN j.amount ELSE 0 END) as expense_raw
        FROM transactions t
        JOIN journal_entries j ON j.transaction_id = t.id
        JOIN accounts a ON j.account_id = a.id
        LEFT JOIN currencies c ON j.currency_id = c.id
        WHERE t.transaction_date >= DATE_SUB(NOW(), INTERVAL %s MONTH)
          AND t.deleted_at IS NULL
          AND a.type IN ('Revenue', 'Expense')
        GROUP BY month, c.code
        ORDER BY month DESC;
        """

        monthly_map = {}

        async with self.pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, (months,))
                rows = await cur.fetchall()

                for month, currency_code, income_raw, expense_raw in rows:
                    if month not in monthly_map:
                        monthly_map[month] = {
                            "period": month,
                            "income": 0.0,
                            "expense": 0.0,
                            "net": 0.0
                        }
                    
                    currency = currency_code or settings.default_base_currency
                    rate = self._rates.get(currency, 1.0)

                    monthly_map[month]["income"] += abs(float(income_raw or 0)) * rate
                    monthly_map[month]["expense"] += abs(float(expense_raw or 0)) * rate

        # Finalize
        results = []
        for key in sorted(monthly_map.keys(), reverse=True):
            entry = monthly_map[key]
            entry["net"] = entry["income"] - entry["expense"]
            results.append(entry)

        return results

    async def get_category_breakdown(self, account_type: str = 'Expense') -> list[tuple[str, str]]:
        """
        Get breakdown by account for a specific type (Expense/Revenue).
        Returns list of (account_name, formatted_amount_base_currency).
        """
        if not self.pool:
            await self.connect()
        
        sql = """
        SELECT 
            a.name,
            c.code,
            SUM(j.amount) as total
        FROM transactions t
        JOIN journal_entries j ON j.transaction_id = t.id
        JOIN accounts a ON j.account_id = a.id
        LEFT JOIN currencies c ON j.currency_id = c.id
        WHERE a.type = %s
          AND t.deleted_at IS NULL
          AND t.transaction_date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
        GROUP BY a.name, c.code;
        """
        
        aggregated = {}

        async with self.pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, (account_type,))
                rows = await cur.fetchall()
                
                for name, currency_code, total in rows:
                    currency = currency_code or settings.default_base_currency
                    rate = self._rates.get(currency, 1.0)
                    base_amount = abs(float(total)) * rate
                    
                    if name not in aggregated:
                        aggregated[name] = 0.0
                    aggregated[name] += base_amount

        # Sort and format
        sorted_items = sorted(aggregated.items(), key=lambda x: x[1], reverse=True)
        return [(name, f"{amount:,.2f} {settings.default_base_currency}") for name, amount in sorted_items]
