"""
CSV Importer for Vestry - imports Cookie App billing exports to Firefly III.

Cookie CSV 转账规则：
- 每笔转账会记录两条：转出方一条（支出），转入方一条（收入）
- 我们只处理"转出"方，跳过"转入/还款"的收入方，避免重复

Firefly III 交易逻辑：
- Withdrawal (支出): source=资产账户, destination=支出账户
- Deposit (收入): source=收入账户, destination=资产账户  
- Transfer: source=资产账户A, destination=资产账户B
"""
from __future__ import annotations

import csv
import os
import re
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv


def load_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), "..", "config", ".env.local")
    load_dotenv(env_path)


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"[vestry] Missing env var: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def get_api_client() -> Tuple[str, Dict[str, str]]:
    load_env()
    api_url = require_env('FIREFLY_API_URL').rstrip('/')
    token = require_env('FIREFLY_API_TOKEN')
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    }
    return api_url, headers


def parse_amount(amount_str: str) -> float:
    """Parse 'HK$72', 'CN¥1,000', '$20.38' to float."""
    cleaned = re.sub(r'[^\d.\-]', '', amount_str.replace(',', ''))
    return float(cleaned) if cleaned else 0.0


def clear_database() -> None:
    """Delete all transactions and accounts."""
    api_url, headers = get_api_client()
    
    print('[clear] Deleting transactions...')
    deleted = 0
    while True:
        resp = requests.get(f'{api_url}/api/v1/transactions?limit=50', headers=headers, timeout=30)
        if resp.status_code != 200:
            break
        data = resp.json().get('data', [])
        if not data:
            break
        for tx in data:
            requests.delete(f'{api_url}/api/v1/transactions/{tx["id"]}', headers=headers, timeout=10)
            deleted += 1
    print(f'[clear] Deleted {deleted} transactions')
    
    print('[clear] Deleting accounts...')
    deleted = 0
    for acc_type in ['asset', 'expense', 'revenue', 'liabilities']:
        while True:
            resp = requests.get(f'{api_url}/api/v1/accounts?type={acc_type}&limit=50', headers=headers, timeout=30)
            if resp.status_code != 200:
                break
            data = resp.json().get('data', [])
            if not data:
                break
            for acc in data:
                requests.delete(f'{api_url}/api/v1/accounts/{acc["id"]}', headers=headers, timeout=10)
                deleted += 1
    print(f'[clear] Deleted {deleted} accounts')


class Importer:
    def __init__(self):
        self.api_url, self.headers = get_api_client()
        self.accounts: Dict[str, int] = {}  # name -> id (不管币种)
    
    def get_or_create_account(self, name: str, currency: str) -> Optional[int]:
        """Get or create asset account. Firefly 账户可以持有多种货币。"""
        if name in self.accounts:
            return self.accounts[name]
        
        # Search existing by name only (ignore currency)
        resp = requests.get(f'{self.api_url}/api/v1/accounts?type=asset', headers=self.headers, timeout=10)
        if resp.status_code == 200:
            for acc in resp.json().get('data', []):
                acc_name = acc['attributes']['name']
                if acc_name == name:
                    self.accounts[name] = int(acc['id'])
                    return self.accounts[name]
                # Cache all accounts we find
                if acc_name not in self.accounts:
                    self.accounts[acc_name] = int(acc['id'])
        
        # Determine account properties
        is_credit = any(x in name for x in ['信用', '金卡', '白条', '花呗'])
        is_savings = any(x in name for x in ['投资', '理财'])
        is_cash = any(x in name for x in ['现金', '港纸', 'cash'])
        
        if is_credit:
            role = 'ccAsset'
        elif is_savings:
            role = 'savingAsset'
        elif is_cash:
            role = 'cashWalletAsset'
        else:
            role = 'defaultAsset'
        
        payload = {
            'name': name,
            'type': 'asset',
            'account_role': role,
            'currency_code': currency,  # 主要货币，但账户可以持有其他货币
        }
        if is_credit:
            payload['credit_card_type'] = 'monthlyFull'
            payload['monthly_payment_date'] = '2025-01-15'
        
        resp = requests.post(f'{self.api_url}/api/v1/accounts', headers=self.headers, json=payload, timeout=10)
        if resp.status_code in (200, 201):
            acc_id = int(resp.json()['data']['id'])
            self.accounts[name] = acc_id
            print(f'[import] Created account: {name} ({currency})')
            return acc_id
        
        print(f'[import] Failed to create {name}: {resp.text}', file=sys.stderr)
        return None
    
    def create_withdrawal(self, wallet: str, currency: str, amount: float, 
                         category: str, description: str, date: str, tags: List[str]) -> bool:
        """Create withdrawal: money OUT from wallet TO expense category."""
        wallet_id = self.get_or_create_account(wallet, currency)
        if not wallet_id:
            return False
        
        tx_data = {
            'type': 'withdrawal',
            'date': date,
            'amount': str(amount),
            'description': description,
            'currency_code': currency,
            'source_id': wallet_id,
            'destination_name': category,
        }
        if tags:
            tx_data['tags'] = tags
        
        payload = {'error_if_duplicate_hash': False, 'transactions': [tx_data]}
        resp = requests.post(f'{self.api_url}/api/v1/transactions', headers=self.headers, json=payload, timeout=10)
        if resp.status_code not in (200, 201):
            print(f'[import] Failed withdrawal: {description[:30]} - {resp.text}', file=sys.stderr)
            return False
        return True
    
    def create_deposit(self, wallet: str, currency: str, amount: float,
                      source: str, description: str, date: str, tags: List[str]) -> bool:
        """Create deposit: money IN from revenue source TO wallet."""
        wallet_id = self.get_or_create_account(wallet, currency)
        if not wallet_id:
            return False
        
        tx_data = {
            'type': 'deposit',
            'date': date,
            'amount': str(amount),
            'description': description,
            'currency_code': currency,
            'source_name': source,
            'destination_id': wallet_id,
        }
        if tags:
            tx_data['tags'] = tags
        
        payload = {'error_if_duplicate_hash': False, 'transactions': [tx_data]}
        resp = requests.post(f'{self.api_url}/api/v1/transactions', headers=self.headers, json=payload, timeout=10)
        if resp.status_code not in (200, 201):
            print(f'[import] Failed deposit: {description[:30]} - {resp.text}', file=sys.stderr)
            return False
        return True
    
    def create_transfer(self, from_wallet: str, to_wallet: str, currency: str,
                       amount: float, description: str, date: str) -> bool:
        """Create transfer between two asset accounts."""
        from_id = self.get_or_create_account(from_wallet, currency)
        to_id = self.get_or_create_account(to_wallet, currency)
        if not from_id or not to_id:
            return False
        
        tx_data = {
            'type': 'transfer',
            'date': date,
            'amount': str(amount),
            'description': description,
            'currency_code': currency,
            'source_id': from_id,
            'destination_id': to_id,
        }
        
        payload = {'error_if_duplicate_hash': False, 'transactions': [tx_data]}
        resp = requests.post(f'{self.api_url}/api/v1/transactions', headers=self.headers, json=payload, timeout=10)
        if resp.status_code not in (200, 201):
            print(f'[import] Failed transfer: {description[:30]} - {resp.text}', file=sys.stderr)
            return False
        return True


def parse_csv(filepath: str) -> List[Dict[str, Any]]:
    """Parse Cookie CSV, skipping duplicate transfer entries."""
    transactions = []
    
    with open(filepath, 'r', encoding='utf-8') as f:
        first_line = f.readline()
        if 'Cookie账单' not in first_line:
            f.seek(0)
        
        reader = csv.DictReader(f)
        for row in reader:
            if not row.get('时间') or row.get('时间') == '时间':
                continue
            
            try:
                dt = datetime.strptime(row['时间'], '%Y-%m-%d %H:%M')
                flow = row['收支']
                category = row['一级分类']
                sub_cat = row.get('二级分类', '')
                
                # 跳过转入/还款的收入方（避免重复，只处理转出方）
                if flow == '收入' and category in ('转入', '还款'):
                    continue
                
                tx = {
                    'date': dt.strftime('%Y-%m-%dT%H:%M:%S'),
                    'flow': flow,
                    'category': category,
                    'sub_category': sub_cat,
                    'amount': parse_amount(row['金额']),
                    'currency': row['币种'],
                    'description': row.get('备注', '') or category,
                    'wallet': row['卡包'],
                    'tags': [t for t in [row.get('账本标签'), row.get('普通标签')] if t],
                }
                transactions.append(tx)
            except Exception as e:
                print(f'[import] Parse error: {e}', file=sys.stderr)
    
    return transactions


def import_transaction(importer: Importer, tx: Dict[str, Any]) -> bool:
    """Import a single transaction with correct logic."""
    flow = tx['flow']
    category = tx['category']
    wallet = tx['wallet']
    currency = tx['currency']
    amount = tx['amount']
    description = tx['description']
    date = tx['date']
    tags = tx.get('tags', [])
    
    # 转账类型
    if category == '转出':
        # 从当前钱包转出到另一个账户
        # 描述格式: "转出到「工商银行」" 或 "还款「汇财金卡」"
        dest_match = re.search(r'[到款]「(.+?)」', description)
        if dest_match:
            dest_wallet = dest_match.group(1)
            return importer.create_transfer(wallet, dest_wallet, currency, amount, description, date)
        else:
            # 无法解析目标，当作普通支出
            return importer.create_withdrawal(wallet, currency, amount, '转账', description, date, tags)
    
    # 普通支出
    elif flow == '支出':
        return importer.create_withdrawal(wallet, currency, amount, category, description, date, tags)
    
    # 普通收入
    elif flow == '收入':
        return importer.create_deposit(wallet, currency, amount, category, description, date, tags)
    
    return False


def import_csv(filepath: str, auto_confirm: bool = False) -> None:
    """Main import function."""
    print(f'[import] Reading: {filepath}')
    transactions = parse_csv(filepath)
    print(f'[import] Found {len(transactions)} transactions (after dedup)')
    
    if not transactions:
        return
    
    # Currency summary
    currencies = {}
    for tx in transactions:
        c = tx['currency']
        currencies[c] = currencies.get(c, 0) + 1
    print(f'[import] Currencies: {currencies}')
    
    # Preview
    print('\n[import] Preview:')
    for tx in transactions[:5]:
        print(f"  {tx['date'][:10]} | {tx['flow']} | {tx['amount']:>8} {tx['currency']} | {tx['wallet'][:12]:12} | {tx['category']}")
    
    if not auto_confirm:
        confirm = input('\n[import] Proceed? (y/N): ').strip().lower()
        if confirm != 'y':
            print('[import] Cancelled')
            return
    
    importer = Importer()
    success = failed = 0
    
    for i, tx in enumerate(transactions):
        if import_transaction(importer, tx):
            success += 1
        else:
            failed += 1
        
        if (i + 1) % 20 == 0:
            print(f'[import] Progress: {i + 1}/{len(transactions)}')
    
    print(f'\n[import] Done: {success} OK, {failed} failed')


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage:')
        print('  python -m vestry.csv_importer <csv>')
        print('  python -m vestry.csv_importer --clear')
        print('  python -m vestry.csv_importer --clear <csv>')
        sys.exit(1)
    
    args = sys.argv[1:]
    
    if '--clear' in args:
        confirm = input('[clear] DELETE ALL DATA? (yes/N): ')
        if confirm.lower() == 'yes':
            clear_database()
        args = [a for a in args if a != '--clear']
    
    if args:
        filepath = args[0]
        if not os.path.exists(filepath):
            print(f'[import] Not found: {filepath}', file=sys.stderr)
            sys.exit(1)
        import_csv(filepath)


if __name__ == '__main__':
    main()
