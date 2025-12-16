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
        
        Firefly III Schema:
        - transaction_journals: Main transaction record (date, description)
        - transactions: Amount entries (account_id, amount)
        - accounts -> account_types: Account classification
        - transaction_currencies: Currency info
        """
        if not self.pool:
            await self.connect()

        # Asset types: 1=Asset, 3=Cash, 6=Default
        # Liability types: 4=Credit card, 5=Debt, 10=Liability credit, 11=Loan, 12=Mortgage
        sql = """
        SELECT 
            a.name,
            at.type as account_type,
            c.code,
            SUM(t.amount) as balance
        FROM accounts a
        JOIN account_types at ON a.account_type_id = at.id
        JOIN transactions t ON t.account_id = a.id
        JOIN transaction_journals tj ON t.transaction_journal_id = tj.id
        LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
        WHERE at.id IN (1, 3, 4, 5, 6, 10, 11, 12)
          AND tj.deleted_at IS NULL
          AND a.deleted_at IS NULL
        GROUP BY a.id, c.code, a.name, at.type;
        """

        total_assets = 0.0
        total_liabilities = 0.0
        breakdown = []

        # Asset type names in Firefly III
        asset_types = {'Asset account', 'Cash account', 'Default account'}
        liability_types = {'Credit card', 'Debt', 'Liability credit account', 'Loan', 'Mortgage'}

        async with self.pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql)
                rows = await cur.fetchall()

                for name, acct_type, currency_code, balance in rows:
                    # Normalize balance
                    currency = currency_code or settings.default_base_currency
                    rate = self._rates.get(currency, 1.0)
                    balance_float = float(balance or 0)
                    balance_base = balance_float * rate

                    if acct_type in asset_types:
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
                    
                    elif acct_type in liability_types:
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
        
        Firefly III Schema:
        - Revenue account (id=14): Income sources
        - Expense account (id=7): Expense destinations
        """
        if not self.pool:
            await self.connect()

        sql = """
        SELECT 
            DATE_FORMAT(tj.date, '%%Y-%%m') as month,
            c.code,
            SUM(CASE WHEN at.id = 14 THEN t.amount ELSE 0 END) as income_raw,
            SUM(CASE WHEN at.id = 7 THEN t.amount ELSE 0 END) as expense_raw
        FROM transaction_journals tj
        JOIN transactions t ON t.transaction_journal_id = tj.id
        JOIN accounts a ON t.account_id = a.id
        JOIN account_types at ON a.account_type_id = at.id
        LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
        WHERE tj.date >= DATE_SUB(NOW(), INTERVAL %s MONTH)
          AND tj.deleted_at IS NULL
          AND at.id IN (7, 14)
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
        
        account_type: 'Expense' (id=7) or 'Revenue' (id=14)
        """
        if not self.pool:
            await self.connect()
        
        # Map friendly names to Firefly III account_type IDs
        type_id_map = {'Expense': 7, 'Revenue': 14}
        type_id = type_id_map.get(account_type, 7)
        
        sql = """
        SELECT 
            a.name,
            c.code,
            SUM(t.amount) as total
        FROM transaction_journals tj
        JOIN transactions t ON t.transaction_journal_id = tj.id
        JOIN accounts a ON t.account_id = a.id
        JOIN account_types at ON a.account_type_id = at.id
        LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
        WHERE at.id = %s
          AND tj.deleted_at IS NULL
          AND tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
        GROUP BY a.name, c.code;
        """
        
        aggregated = {}

        async with self.pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(sql, (type_id,))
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
