"""
Beancount Repository.

Implements IBeancountRepository for ledger operations.
Full implementation with account type inference from Firefly metadata.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from beancount.loader import load_string
from beancount.query import query as bq_query

if TYPE_CHECKING:
    from beancount.core.data import Directive

    from vestry.domain.entities import Transaction

# Type aliases for Beancount types
BeancountEntries = list["Directive"]
BeancountOptions = dict[str, str | list[str]]


class BeancountRepository:
    """
    Repository for Beancount ledger operations.

    Implements IBeancountRepository protocol.
    Converts Transaction entities to Beancount journal format.
    """

    async def get_entries(
        self,
        transactions: list[Transaction],
    ) -> tuple[BeancountEntries, BeancountOptions]:
        """
        Convert transactions to Beancount entries and return parsed objects.

        Args:
            transactions: List of Transaction entities.

        Returns:
            Tuple of (entries, options_map).

        Raises:
            ValueError: If beancount parsing fails.
        """
        text = await self.get_entries_text(transactions)
        entries, errors, options_map = load_string(text)

        if errors:
            error_msgs = [str(e) for e in errors]
            raise ValueError(f"Beancount parsing errors: {error_msgs}")

        return entries, options_map

    async def get_entries_text(
        self,
        transactions: list[Transaction],
    ) -> str:
        """
        Convert Transaction entities to Beancount text format.

        Args:
            transactions: List of Transaction entities.

        Returns:
            Beancount journal as text string.
        """
        lines = self._convert_to_beancount_lines(transactions)
        return "\n".join(lines)

    async def query(
        self,
        bql: str,
        ledger_text: str,
    ) -> tuple[list[str], list[list[str]]]:
        """
        Execute a BQL query against ledger text.

        Args:
            bql: The BQL query string.
            ledger_text: The Beancount ledger text.

        Returns:
            Tuple of (headers, rows).

        Raises:
            ValueError: If beancount parsing fails.
        """
        entries, errors, options_map = load_string(ledger_text)

        if errors:
            error_msgs = [str(e) for e in errors]
            raise ValueError(f"Beancount parsing errors: {error_msgs}")

        rtypes, rrows = bq_query.run_query(entries, options_map, bql)
        headers = [t.name for t in rtypes]
        rows = [[str(val) for val in row] for row in rrows]

        return headers, rows

    def _convert_to_beancount_lines(
        self,
        transactions: list[Transaction],
    ) -> list[str]:
        """
        Convert Transaction entities to Beancount journal lines.

        - Adds open directives for all referenced accounts.
        - Infers account prefixes from account types/names.
        """
        lines: list[str] = []
        accounts: dict[str, str] = {}  # account -> currency
        earliest_date = "9999-12-31"

        for tx in transactions:
            date_str = tx.date.isoformat()
            if date_str != "1970-01-01":
                earliest_date = min(earliest_date, date_str)

            if tx.amount == 0:
                continue

            # Get accounts based on transaction type
            asset_acct, counter_acct = self._get_accounts_for_tx(tx)
            accounts.setdefault(asset_acct, tx.currency)
            accounts.setdefault(counter_acct, tx.currency)

            # Format transaction entry
            desc = tx.description or "txn"
            lines.append(f'{date_str} * "{desc}"')

            if tx.is_expense():
                # Withdrawal: debit expense, credit asset
                lines.append(f"  {asset_acct}  -{tx.amount} {tx.currency}")
                lines.append(f"  {counter_acct}")
            elif tx.is_income():
                # Deposit: debit asset, credit income
                # asset_acct holds Source (Income), counter_acct holds Dest (Asset)
                lines.append(f"  {asset_acct}  -{tx.amount} {tx.currency}")
                lines.append(f"  {counter_acct}")
            else:
                # Transfer: debit destination, credit source
                lines.append(f"  {asset_acct}  -{tx.amount} {tx.currency}")
                lines.append(f"  {counter_acct}")

            lines.append("")  # blank line between entries

        # Prepend open directives
        open_lines: list[str] = []
        open_date = earliest_date if earliest_date != "9999-12-31" else "2020-01-01"
        for acct in sorted(accounts):
            open_lines.append(f"{open_date} open {acct}")
        if open_lines:
            open_lines.append("")

        return open_lines + lines

    def _get_accounts_for_tx(self, tx: Transaction) -> tuple[str, str]:
        """
        Determine Beancount accounts for a transaction using exact legacy logic.
        """
        source_name = tx.source_account or "Wallet"
        dest_name = tx.destination_account or "Unknown"
        source_type = tx.source_type or ""
        dest_type = tx.destination_type or ""

        if tx.is_expense():
            # Withdrawal: Asset -> Expense
            src_prefix = self._get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = self._get_account_prefix(dest_type, dest_name, "Expenses")
            return (
                f"{src_prefix}:{self._clean_account(source_name)}",
                f"{dest_prefix}:{self._clean_account(dest_name)}",
            )
        elif tx.is_income():
            # Deposit: Income -> Asset
            src_prefix = self._get_account_prefix(source_type, source_name, "Income")
            dest_prefix = self._get_account_prefix(dest_type, dest_name, "Assets")
            return (
                f"{src_prefix}:{self._clean_account(source_name)}",
                f"{dest_prefix}:{self._clean_account(dest_name)}",
            )
        elif tx.is_transfer():
            # Transfer: Asset -> Asset
            src_prefix = self._get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = self._get_account_prefix(dest_type, dest_name, "Assets")
            return (
                f"{src_prefix}:{self._clean_account(source_name)}",
                f"{dest_prefix}:{self._clean_account(dest_name)}",
            )
        else:
            # Fallback
            src_prefix = self._get_account_prefix(source_type, source_name, "Assets")
            dest_prefix = self._get_account_prefix(dest_type, dest_name, "Expenses")
            return (
                f"{src_prefix}:{self._clean_account(source_name)}",
                f"{dest_prefix}:{self._clean_account(dest_name)}",
            )

    def _get_account_prefix(self, acc_type: str, acc_name: str, default: str) -> str:
        """
        Infer account prefix matching exact legacy logic.
        """
        acc_type_lower = acc_type.lower()
        acc_name_lower = acc_name.lower() if acc_name else ""

        if "revenue" in acc_type_lower or "income" in acc_type_lower:
            return "Income"
        elif "expense" in acc_type_lower:
            return "Expenses"
        elif "asset" in acc_type_lower:
            return "Assets"
        elif (
            "liabilit" in acc_type_lower
            or "loan" in acc_type_lower
            or "mortgage" in acc_type_lower
        ) or (
            "loan" in acc_name_lower
            or "mortgage" in acc_name_lower
            or "credit" in acc_name_lower
        ):
            return "Liabilities"
        return default

    def _clean_account(self, name: str) -> str:
        """
        Sanitize account name to Beancount friendly format (1:1 with legacy).
        """
        # Remove special chars except alphanumeric, colon, dash, space
        cleaned = re.sub(r"[^A-Za-z0-9:\- ]", "", name).strip()
        # Replace spaces with dashes
        cleaned = re.sub(r"\s+", "-", cleaned)
        # Replace underscores with dashes
        cleaned = cleaned.replace("_", "-")

        # Ensure it starts with a letter (Beancount requirement)
        if not cleaned or not cleaned[0].isalpha():
            cleaned = f"A{cleaned or 'Unknown'}"

        return cleaned
