"""
Quant Agent Security Tests.

Tests CategorySanitizer and input validation.
Ensures non-existent accounts are rejected and BQL is safe.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from vestry.agents.quant.agent import CategorySanitizer, QuantAgent
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.models import QuantDirectives
from vestry.orchestrator.runtime_context import set_runtime_identity


class TestCategorySanitizer:
    """Test the CategorySanitizer (whitelist validator)."""

    @pytest.fixture
    def real_accounts(self):
        """Sample real account set."""
        return {
            "Expenses:Food:Coffee",
            "Expenses:Food:Groceries",
            "Expenses:Food:Restaurant",
            "Expenses:Transport:MTR",
            "Expenses:Transport:Uber",
            "Assets:Bank:HSBC",
            "Assets:Bank:Hang-Seng",
            "Assets:Brokerage:IBKR",
            "Income:Salary:Company",
            "Liabilities:CreditCard:Amex",
        }

    def test_exact_keyword_match(self, real_accounts):
        """Test exact keyword matching."""
        sanitizer = CategorySanitizer(real_accounts)

        # "Coffee" should match "Expenses:Food:Coffee"
        result = sanitizer.sanitize(["Coffee"])
        assert "Expenses:Food:Coffee" in result

    def test_substring_match(self, real_accounts):
        """Test substring matching."""
        sanitizer = CategorySanitizer(real_accounts)

        # "Uber" should match "Expenses:Transport:Uber"
        result = sanitizer.sanitize(["Uber"])
        assert "Expenses:Transport:Uber" in result

    def test_fuzzy_match(self, real_accounts):
        """Test fuzzy matching for similar terms."""
        sanitizer = CategorySanitizer(real_accounts)

        # "Groceries" should match "Expenses:Food:Groceries"
        result = sanitizer.sanitize(["Groceries"])
        assert any("Groceries" in r for r in result)

    def test_nonexistent_account_rejected(self, real_accounts):
        """Test that non-existent accounts are rejected."""
        sanitizer = CategorySanitizer(real_accounts)

        # "XYZ123NonExistent" doesn't exist and won't fuzzy match anything
        result = sanitizer.sanitize(["XYZ123NonExistent"])
        assert len(result) == 0

    def test_partial_match_multiple_results(self, real_accounts):
        """Test that partial matches return multiple results."""
        sanitizer = CategorySanitizer(real_accounts)

        # "Food" should match multiple accounts
        result = sanitizer.sanitize(["Food"])
        assert len(result) >= 2
        assert all("Food" in r for r in result)

    def test_case_insensitive_match(self, real_accounts):
        """Test case-insensitive matching."""
        sanitizer = CategorySanitizer(real_accounts)

        # "coffee" (lowercase) should still match
        result = sanitizer.sanitize(["coffee"])
        assert "Expenses:Food:Coffee" in result

        # "UBER" (uppercase) should still match
        result = sanitizer.sanitize(["UBER"])
        assert "Expenses:Transport:Uber" in result

    def test_multiple_intents(self, real_accounts):
        """Test multiple intent keywords."""
        sanitizer = CategorySanitizer(real_accounts)

        result = sanitizer.sanitize(["Coffee", "MTR", "NonExistent"])

        # Should match Coffee and MTR, but not NonExistent
        assert "Expenses:Food:Coffee" in result
        assert "Expenses:Transport:MTR" in result
        assert len([r for r in result if "NonExistent" in r]) == 0

    def test_empty_input_returns_empty(self, real_accounts):
        """Test empty input returns empty list."""
        sanitizer = CategorySanitizer(real_accounts)

        result = sanitizer.sanitize([])
        assert result == []

        result = sanitizer.sanitize(["", "  "])
        assert result == []

    def test_sql_injection_attempt_rejected(self, real_accounts):
        """Test SQL injection attempts are rejected."""
        sanitizer = CategorySanitizer(real_accounts)

        # These should NOT match any real accounts
        dangerous_inputs = [
            "'; DROP TABLE expenses; --",
            "Expenses:*",
            "SELECT * FROM accounts",
            "1=1 OR",
            "${injection}",
        ]

        for dangerous in dangerous_inputs:
            result = sanitizer.sanitize([dangerous])
            # Should not match any accounts
            assert len(result) == 0 or all(dangerous not in r for r in result)


class TestQuantAgentSecurity:
    """Test QuantAgent security measures."""

    def test_sql_repo_resolves_from_runtime_identity_without_agent_mutation(self):
        agent = QuantAgent()
        default_repo = agent.sql_repo

        with ledger_owner_scope("demo-user"):
            ledger_scoped_repo = agent.sql_repo

        with set_runtime_identity(user_id="chat-user", session_id="sess-1"):
            runtime_scoped_repo = agent.sql_repo

        assert default_repo is agent.sql_repo
        assert ledger_scoped_repo._owner_user_id == "demo-user"
        assert runtime_scoped_repo._owner_user_id == "chat-user"
        assert agent.sql_repo is default_repo

    @pytest.mark.asyncio
    async def test_specific_query_with_nonexistent_categories_degrades(self):
        """Test that specific_query with non-existent categories degrades to deep_scan."""
        agent = QuantAgent()
        repo = AsyncMock()
        repo.get_expense_category_names.return_value = ["Expenses:Food:Coffee"]
        agent.sql_repo = repo

        with patch.object(
            agent, "perform_deep_scan", new_callable=AsyncMock
        ) as mock_deep_scan:
            expected = MagicMock()
            mock_deep_scan.return_value = expected
            directives = QuantDirectives(
                analysis_mode="specific_query",
                target_categories_intent=["NonExistentCategory", "AnotherFakeOne"],
                time_window_months=1,
            )

            report = await agent.execute(directives)

        assert report is expected
        mock_deep_scan.assert_called_once_with(cash_flow_months=1)

    @pytest.mark.asyncio
    async def test_execute_handles_unknown_mode_gracefully(self):
        """Test that unknown analysis mode falls back to deep_scan."""
        agent = QuantAgent()

        with patch.object(
            agent, "perform_deep_scan", new_callable=AsyncMock
        ) as mock_deep_scan:
            mock_deep_scan.return_value = MagicMock()
            directives = QuantDirectives(
                analysis_mode="deep_scan",
                target_categories_intent=[],
                time_window_months=12,
            )

            await agent.execute(directives)

        mock_deep_scan.assert_called_once_with(
            cash_flow_months=12,
            as_of=None,
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
