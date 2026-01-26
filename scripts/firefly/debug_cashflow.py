#!/usr/bin/env python3
"""
Debug script to check actual cash flow data from Firefly database.
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from dotenv import load_dotenv

# Load env first
env_path = os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env.local")
load_dotenv(env_path)


async def debug_cashflow():
    """Debug cash flow data to understand the numbers."""
    import aiomysql
    from vestry.config import settings
    
    print("=" * 80)
    print("CASH FLOW DEBUG")
    print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 80)
    print()
    
    pool = await aiomysql.create_pool(
        host=settings.firefly_db_host,
        port=settings.firefly_db_port,
        user=settings.firefly_db_user,
        password=settings.firefly_db_password,
        db=settings.firefly_db_name,
        autocommit=True,
    )
    
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            # 1. Check transaction types
            print("1. TRANSACTION TYPES IN DATABASE:")
            print("-" * 40)
            await cur.execute("""
                SELECT tt.id, tt.type, COUNT(tj.id) as count
                FROM transaction_types tt
                LEFT JOIN transaction_journals tj ON tj.transaction_type_id = tt.id
                GROUP BY tt.id, tt.type
                ORDER BY tt.id
            """)
            rows = await cur.fetchall()
            for row in rows:
                print(f"  Type {row[0]}: {row[1]:<20} ({row[2]} transactions)")
            print()
            
            # 2. Check account types used in cash flow
            print("2. ACCOUNT TYPES IN DATABASE:")
            print("-" * 40)
            await cur.execute("""
                SELECT id, type FROM account_types ORDER BY id
            """)
            rows = await cur.fetchall()
            for row in rows:
                marker = " <-- Used in cash flow" if row[0] in (7, 14) else ""
                print(f"  Type {row[0]}: {row[1]}{marker}")
            print()
            
            # 3. Check opening balance transactions
            print("3. OPENING BALANCE TRANSACTIONS (type_id=3):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    tj.id, 
                    tj.date, 
                    tj.description,
                    t.amount,
                    a.name as account_name,
                    at.type as account_type,
                    at.id as account_type_id
                FROM transaction_journals tj
                JOIN transactions t ON t.transaction_journal_id = tj.id
                JOIN accounts a ON t.account_id = a.id
                JOIN account_types at ON a.account_type_id = at.id
                WHERE tj.transaction_type_id = 3
                ORDER BY tj.date DESC
                LIMIT 20
            """)
            rows = await cur.fetchall()
            if rows:
                for row in rows:
                    print(f"  {row[1]} | {row[2][:30]:<30} | {row[3]:>12,.2f} | {row[4][:20]:<20} | {row[5]} (type {row[6]})")
            else:
                print("  No opening balance transactions found")
            print()
            
            # 4. Check monthly cash flow (WITH CORRECTED opening balance filter)
            print("4. MONTHLY CASH FLOW (WITH CORRECTED filter - excludes type 3,4,5):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    DATE_FORMAT(tj.date, '%Y-%m') as period,
                    c.code,
                    SUM(CASE WHEN at.id = 14 THEN t.amount ELSE 0 END) as income_raw,
                    SUM(CASE WHEN at.id = 7 THEN t.amount ELSE 0 END) as expense_raw
                FROM transaction_journals tj
                JOIN transactions t ON t.transaction_journal_id = tj.id
                JOIN accounts a ON t.account_id = a.id
                JOIN account_types at ON a.account_type_id = at.id
                LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
                WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                  AND tj.deleted_at IS NULL
                  AND at.id IN (7, 14)
                  AND tj.transaction_type_id NOT IN (3, 4, 5)
                GROUP BY period, c.code
                ORDER BY period DESC
            """)
            rows = await cur.fetchall()
            print(f"  {'Period':<10} {'Currency':<6} {'Income':>15} {'Expense':>15} {'Net':>15}")
            print("  " + "-" * 62)
            for row in rows:
                period, currency, income, expense = row
                income = abs(float(income or 0))
                expense = abs(float(expense or 0))
                net = income - expense
                print(f"  {period:<10} {currency or 'HKD':<6} {income:>15,.2f} {expense:>15,.2f} {net:>15,.2f}")
            print()
            
            # 5. Check monthly cash flow (WITHOUT opening balance filter) for comparison
            print("5. MONTHLY CASH FLOW (WITHOUT opening balance filter):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    DATE_FORMAT(tj.date, '%Y-%m') as period,
                    c.code,
                    SUM(CASE WHEN at.id = 14 THEN t.amount ELSE 0 END) as income_raw,
                    SUM(CASE WHEN at.id = 7 THEN t.amount ELSE 0 END) as expense_raw
                FROM transaction_journals tj
                JOIN transactions t ON t.transaction_journal_id = tj.id
                JOIN accounts a ON t.account_id = a.id
                JOIN account_types at ON a.account_type_id = at.id
                LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
                WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                  AND tj.deleted_at IS NULL
                  AND at.id IN (7, 14)
                GROUP BY period, c.code
                ORDER BY period DESC
            """)
            rows = await cur.fetchall()
            print(f"  {'Period':<10} {'Currency':<6} {'Income':>15} {'Expense':>15} {'Net':>15}")
            print("  " + "-" * 62)
            for row in rows:
                period, currency, income, expense = row
                income = abs(float(income or 0))
                expense = abs(float(expense or 0))
                net = income - expense
                print(f"  {period:<10} {currency or 'HKD':<6} {income:>15,.2f} {expense:>15,.2f} {net:>15,.2f}")
            print()
            
            # 5.5 Breakdown by transaction type to find the culprit
            print("5.5 INCOME/EXPENSE BY TRANSACTION TYPE (find the culprit):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    tt.type as transaction_type,
                    tt.id as type_id,
                    SUM(CASE WHEN at.id = 14 THEN ABS(t.amount) ELSE 0 END) as total_income,
                    SUM(CASE WHEN at.id = 7 THEN ABS(t.amount) ELSE 0 END) as total_expense,
                    COUNT(DISTINCT tj.id) as tx_count
                FROM transaction_journals tj
                JOIN transaction_types tt ON tj.transaction_type_id = tt.id
                JOIN transactions t ON t.transaction_journal_id = tj.id
                JOIN accounts a ON t.account_id = a.id
                JOIN account_types at ON a.account_type_id = at.id
                WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                  AND tj.deleted_at IS NULL
                  AND at.id IN (7, 14)
                GROUP BY tt.id, tt.type
                ORDER BY 3 DESC
            """)
            rows = await cur.fetchall()
            print(f"  {'Type':<20} {'ID':>4} {'Income':>15} {'Expense':>15} {'Tx Count':>10}")
            print("  " + "-" * 64)
            for row in rows:
                tx_type, type_id, income, expense, count = row
                income = float(income or 0)
                expense = float(expense or 0)
                marker = " <-- SHOULD EXCLUDE" if type_id in (3, 4, 5) else ""
                print(f"  {tx_type:<20} {type_id:>4} {income:>15,.2f} {expense:>15,.2f} {count:>10}{marker}")
            print()
            
            # 5.6 Top revenue accounts (where is the 264k coming from?)
            print("5.6 TOP REVENUE ACCOUNTS (where is income coming from?):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    a.name,
                    SUM(ABS(t.amount)) as total,
                    COUNT(*) as tx_count
                FROM transaction_journals tj
                JOIN transactions t ON t.transaction_journal_id = tj.id
                JOIN accounts a ON t.account_id = a.id
                JOIN account_types at ON a.account_type_id = at.id
                WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                  AND tj.deleted_at IS NULL
                  AND at.id = 14  -- Revenue accounts only
                GROUP BY a.id, a.name
                ORDER BY 2 DESC
                LIMIT 10
            """)
            rows = await cur.fetchall()
            print(f"  {'Account':<40} {'Total':>15} {'Tx Count':>10}")
            print("  " + "-" * 65)
            for row in rows:
                name, total, count = row
                total = float(total or 0)
                print(f"  {name[:40]:<40} {total:>15,.2f} {count:>10}")
            print()

            # 6. Check liquid assets
            print("6. ASSET ACCOUNTS AND BALANCES:")
            print("-" * 40)
            await cur.execute("""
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
                WHERE at.id IN (1, 3, 6)  -- Asset types
                  AND tj.deleted_at IS NULL
                  AND a.deleted_at IS NULL
                GROUP BY a.id, c.code, a.name, at.type
                ORDER BY c.code, a.name
            """)
            rows = await cur.fetchall()
            total_hkd = 0
            total_cny = 0
            print(f"  {'Account':<30} {'Type':<15} {'Currency':<6} {'Balance':>15}")
            print("  " + "-" * 66)
            for row in rows:
                name, acct_type, currency, balance = row
                balance = float(balance or 0)
                currency = currency or 'HKD'
                print(f"  {name[:30]:<30} {acct_type[:15]:<15} {currency:<6} {balance:>15,.2f}")
                if currency == 'HKD':
                    total_hkd += balance
                elif currency == 'CNY':
                    total_cny += balance
            print("  " + "-" * 66)
            print(f"  Total HKD: {total_hkd:,.2f}")
            print(f"  Total CNY: {total_cny:,.2f}")
            print(f"  Total in HKD (CNY×1.08): {total_hkd + total_cny * 1.08:,.2f}")
            print()
            
            # 7. Calculate expected values (WITHOUT filter - current broken state)
            print("7. RUNWAY CALCULATION (WITHOUT filter - current broken state):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    AVG(monthly_expense) as avg_expense,
                    AVG(monthly_income) as avg_income
                FROM (
                    SELECT 
                        DATE_FORMAT(tj.date, '%Y-%m') as period,
                        SUM(CASE WHEN at.id = 7 THEN ABS(t.amount) * 
                            CASE c.code 
                                WHEN 'HKD' THEN 1.0 
                                WHEN 'CNY' THEN 1.08 
                                ELSE 1.0 
                            END 
                        ELSE 0 END) as monthly_expense,
                        SUM(CASE WHEN at.id = 14 THEN ABS(t.amount) * 
                            CASE c.code 
                                WHEN 'HKD' THEN 1.0 
                                WHEN 'CNY' THEN 1.08 
                                ELSE 1.0 
                            END 
                        ELSE 0 END) as monthly_income
                    FROM transaction_journals tj
                    JOIN transactions t ON t.transaction_journal_id = tj.id
                    JOIN accounts a ON t.account_id = a.id
                    JOIN account_types at ON a.account_type_id = at.id
                    LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
                    WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                      AND tj.deleted_at IS NULL
                      AND at.id IN (7, 14)
                    GROUP BY period
                ) monthly_data
            """)
            row = await cur.fetchone()
            avg_expense = float(row[0] or 0)
            avg_income = float(row[1] or 0)
            avg_net = avg_income - avg_expense
            
            liquid_assets = total_hkd + total_cny * 1.08
            
            # Calculate runway
            if avg_net >= 0:
                # Positive cash flow - runway = liquid_assets / avg_expense
                runway = liquid_assets / avg_expense if avg_expense > 0 else 9999
                burn_rate = 0
            else:
                # Negative cash flow - runway = liquid_assets / burn_rate
                burn_rate = abs(avg_net)
                runway = liquid_assets / burn_rate if burn_rate > 0 else 9999
            
            print(f"  Avg Monthly Income (HKD):  {avg_income:,.2f}")
            print(f"  Avg Monthly Expense (HKD): {avg_expense:,.2f}")
            print(f"  Avg Net Cash Flow (HKD):   {avg_net:,.2f}")
            print(f"  Burn Rate (HKD):           {burn_rate:,.2f}")
            print(f"  Liquid Assets (HKD):       {liquid_assets:,.2f}")
            print(f"  Expected Runway (months):  {runway:,.1f}")
            print()
    
            # 8. Calculate CORRECTED expected values (WITH filter)
            print()
            print("8. RUNWAY CALCULATION (WITH filter - corrected):")
            print("-" * 40)
            await cur.execute("""
                SELECT 
                    AVG(monthly_expense) as avg_expense,
                    AVG(monthly_income) as avg_income
                FROM (
                    SELECT 
                        DATE_FORMAT(tj.date, '%Y-%m') as period,
                        SUM(CASE WHEN at.id = 7 THEN ABS(t.amount) * 
                            CASE c.code 
                                WHEN 'HKD' THEN 1.0 
                                WHEN 'CNY' THEN 1.08 
                                ELSE 1.0 
                            END 
                        ELSE 0 END) as monthly_expense,
                        SUM(CASE WHEN at.id = 14 THEN ABS(t.amount) * 
                            CASE c.code 
                                WHEN 'HKD' THEN 1.0 
                                WHEN 'CNY' THEN 1.08 
                                ELSE 1.0 
                            END 
                        ELSE 0 END) as monthly_income
                    FROM transaction_journals tj
                    JOIN transactions t ON t.transaction_journal_id = tj.id
                    JOIN accounts a ON t.account_id = a.id
                    JOIN account_types at ON a.account_type_id = at.id
                    LEFT JOIN transaction_currencies c ON t.transaction_currency_id = c.id
                    WHERE tj.date >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
                      AND tj.deleted_at IS NULL
                      AND at.id IN (7, 14)
                      AND tj.transaction_type_id NOT IN (3, 4, 5)
                    GROUP BY period
                ) monthly_data
            """)
            row = await cur.fetchone()
            avg_expense_fixed = float(row[0] or 0)
            avg_income_fixed = float(row[1] or 0)
            avg_net_fixed = avg_income_fixed - avg_expense_fixed
            
            # Calculate runway
            if avg_net_fixed >= 0:
                burn_rate_fixed = 0
                runway_fixed = liquid_assets / avg_expense_fixed if avg_expense_fixed > 0 else 9999
            else:
                burn_rate_fixed = abs(avg_net_fixed)
                runway_fixed = liquid_assets / burn_rate_fixed if burn_rate_fixed > 0 else 9999
            
            print(f"  Avg Monthly Income (HKD):  {avg_income_fixed:,.2f}")
            print(f"  Avg Monthly Expense (HKD): {avg_expense_fixed:,.2f}")
            print(f"  Avg Net Cash Flow (HKD):   {avg_net_fixed:,.2f}")
            print(f"  Burn Rate (HKD):           {burn_rate_fixed:,.2f}")
            print(f"  Liquid Assets (HKD):       {liquid_assets:,.2f}")
            print(f"  Expected Runway (months):  {runway_fixed:,.1f}")
            print()
            
            # Show comparison
            print("=" * 80)
            print("SUMMARY: Impact of filter fix")
            print("=" * 80)
            print(f"  {'Metric':<25} {'Before Fix':>15} {'After Fix':>15} {'Difference':>15}")
            print("  " + "-" * 70)
            print(f"  {'Avg Income (HKD/mo)':<25} {avg_income:>15,.0f} {avg_income_fixed:>15,.0f} {avg_income - avg_income_fixed:>+15,.0f}")
            print(f"  {'Avg Expense (HKD/mo)':<25} {avg_expense:>15,.0f} {avg_expense_fixed:>15,.0f} {avg_expense - avg_expense_fixed:>+15,.0f}")
            print(f"  {'Runway (months)':<25} {runway:>15.1f} {runway_fixed:>15.1f} {runway - runway_fixed:>+15.1f}")
            print()
    
    pool.close()
    await pool.wait_closed()


if __name__ == "__main__":
    asyncio.run(debug_cashflow())
