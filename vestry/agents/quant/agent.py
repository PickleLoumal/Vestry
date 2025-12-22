"""
QuantAgent (v3.0 - SDUI): The Gatekeeper with Health Reporting.

Orchestrates ledger analysis with security-first design:
- CategorySanitizer for input validation
- Directive-based execution
- Graceful degradation with DataHealthReport
- No exceptions for business states (empty data, partial failure)

SDUI v2 Changes:
- New execute_with_health() returns (QuantReport, DataHealthReport) tuple
- SQL failures return PARTIAL/UNAVAILABLE status instead of throwing
- Empty data returns EMPTY status for onboarding flow
"""

from __future__ import annotations

import time
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

from langfuse import observe

from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.logging import get_logger

if TYPE_CHECKING:
    from beancount.core.data import Directive

from vestry.agents.quant.analytics import (
    DEFAULT_RATES,
    calculate_burn_stats,
    calculate_rebalancing,
    detect_duplicate_transactions,
    detect_monthly_anomalies,
    detect_primary_currency,
    monthly_cash_flow,
    query_expenses,
    query_income,
    query_liquid_assets,
    query_net_worth,
)
from vestry.agents.quant.loader import hydrate_ledger
from vestry.agents.quant.models import (
    QuantReport,
    QuantResultWithHealth,
    SimulationResult,
    SpendingSimulationReport,
)
from vestry.agents.quant.reports import build_report
from vestry.agents.quant.simulations import (
    run_monte_carlo,
    simulate_discrete_expense,
    simulate_runway,
    simulate_shock,
)
from vestry.infrastructure.repositories.firefly_db import FireflySQLRepository
from vestry.orchestrator.models import QuantDirectives

logger = get_logger(__name__)


class CategorySanitizer:
    """
    Security component: Validates and sanitizes category intents against real accounts.

    Implements fuzzy matching to map user intent keywords to actual BQL account paths.
    Prevents injection attacks and reduces hallucination risk.
    """

    SIMILARITY_THRESHOLD = 0.4  # Minimum match ratio for fuzzy matching

    def __init__(self, real_accounts: set[str]):
        """
        Args:
            real_accounts: Set of actual account paths from the ledger
                          (e.g., {"Expenses:Food:Coffee", "Assets:Bank:HSBC"})
        """
        self.real_accounts = real_accounts
        # Build keyword index for faster matching
        self._account_keywords = self._build_keyword_index()

    def _build_keyword_index(self) -> dict[str, set[str]]:
        """Build reverse index: keyword -> accounts containing it."""
        index: dict[str, set[str]] = {}
        for account in self.real_accounts:
            # Split account path and extract keywords
            parts = account.replace(":", " ").split()
            for part in parts:
                keyword = part.lower()
                if keyword not in index:
                    index[keyword] = set()
                index[keyword].add(account)
        return index

    def sanitize(self, intent_keywords: list[str]) -> list[str]:
        """
        Match intent keywords against real accounts.

        Args:
            intent_keywords: User intent keywords from Orchestrator
                            (e.g., ["Coffee", "Starbucks"])

        Returns:
            List of validated, real account paths that matched.
            Empty list if no matches found.
        """
        matched_accounts: set[str] = set()

        for intent in intent_keywords:
            intent_lower = intent.lower().strip()

            if not intent_lower:
                continue

            # 1. Exact keyword match (fast path)
            if intent_lower in self._account_keywords:
                matched_accounts.update(self._account_keywords[intent_lower])
                logger.debug(
                    f"CategorySanitizer: Exact match '{intent}' -> {self._account_keywords[intent_lower]}"
                )
                continue

            # 2. Fuzzy match against all accounts
            for account in self.real_accounts:
                # Check if intent appears as substring in account path
                if intent_lower in account.lower():
                    matched_accounts.add(account)
                    logger.debug(
                        f"CategorySanitizer: Substring match '{intent}' in '{account}'"
                    )
                    continue

                # Check similarity against account parts
                for part in account.split(":"):
                    similarity = SequenceMatcher(
                        None, intent_lower, part.lower()
                    ).ratio()
                    if similarity >= self.SIMILARITY_THRESHOLD:
                        matched_accounts.add(account)
                        logger.debug(
                            f"CategorySanitizer: Fuzzy match '{intent}' ~ '{part}' ({similarity:.2f})"
                        )
                        break

        if not matched_accounts and intent_keywords:
            logger.warning(
                f"CategorySanitizer: No matches for intents {intent_keywords}"
            )

        return list(matched_accounts)


class QuantAgent:
    """
    Quant Agent (v2.0): Directive-driven ledger analysis.

    Execution modes:
    - deep_scan: Full financial health scan (expensive)
    - specific_query: Targeted category query (cheap)
    - simulation: Future scenario projection
    - balance_check: Simple balance lookup (cheapest)
    """

    def __init__(self, limit: int = 1000, max_pages: int = 50):
        self.limit = limit
        self.max_pages = max_pages
        self._entries_cache = None
        self._options_cache = None
        self._account_set: set[str] | None = None
        self.sql_repo = FireflySQLRepository()

    @observe(name="quant_execute")
    async def execute(
        self, directives: QuantDirectives
    ) -> QuantReport | SpendingSimulationReport:
        """
        Main entry point: Execute analysis based on directives from Orchestrator.

        Args:
            directives: Structured directives from Orchestrator

        Returns:
            QuantReport or SpendingSimulationReport depending on mode
        """
        total_start = time.time()
        mode = directives.analysis_mode
        logger.info(
            "quant_execute_start",
            mode=mode,
            time_window_months=directives.time_window_months,
        )

        try:
            if mode == "deep_scan":
                logger.debug(
                    "quant_execute_mode",
                    mode="deep_scan",
                    months=directives.time_window_months,
                )
                result = await self.perform_deep_scan(
                    cash_flow_months=directives.time_window_months
                )

            elif mode == "specific_query":
                logger.debug("quant_execute_mode", mode="specific_query")
                result = await self._execute_specific_query(directives)

            elif mode == "simulation":
                logger.debug(
                    "quant_execute_mode",
                    mode="simulation",
                    params=directives.simulation_params,
                )
                result = await self._execute_simulation(directives)

            elif mode == "balance_check":
                logger.debug("quant_execute_mode", mode="balance_check")
                result = await self._execute_balance_check(directives)

            else:
                # Unknown mode: fallback to deep_scan
                logger.warning(
                    "quant_execute_unknown_mode",
                    mode=mode,
                    fallback="deep_scan",
                )
                result = await self.perform_deep_scan()

            total_time = time.time() - total_start
            logger.info(
                "quant_execute_complete",
                total_ms=int(total_time * 1000),
                mode=mode,
            )
            return result

        except Exception as e:
            total_time = time.time() - total_start
            logger.exception(
                "quant_execute_failed",
                error=str(e),
                error_type=type(e).__name__,
                total_ms=int(total_time * 1000),
                mode=mode,
            )
            # Return minimal report on error
            raise

    @observe(name="quant_execute_with_health")
    async def execute_with_health(
        self, directives: QuantDirectives
    ) -> QuantResultWithHealth:
        """
        SDUI v2: Execute analysis and return result with health metadata.

        This method NEVER throws exceptions for data issues. Instead:
        - SQL connection failure -> status=UNAVAILABLE
        - Empty data (new user) -> status=EMPTY
        - Partial data -> status=PARTIAL
        - All good -> status=HEALTHY

        Args:
            directives: Structured directives from Orchestrator

        Returns:
            QuantResultWithHealth containing both the report and health metadata
        """
        total_start = time.time()
        mode = directives.analysis_mode
        logger.info("quant_execute_with_health_start", mode=mode)

        # Track data sources for health report
        available_sources: list[str] = []
        failed_sources: list[str] = []
        sql_error: str | None = None

        try:
            # Attempt SQL connection first
            await self.sql_repo.connect()
            available_sources.append("firefly_sql")
        except Exception as e:
            failed_sources.append("firefly_sql")
            sql_error = str(e)
            logger.error("quant_sql_connection_failed", error=sql_error)

        # If SQL failed, return UNAVAILABLE immediately
        if "firefly_sql" in failed_sources:
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=failed_sources,
                error=sql_error,
            )
            logger.info(
                "quant_execute_with_health_complete",
                status=health.status.value,
                duration_s=round(time.time() - total_start, 2),
            )
            return QuantResultWithHealth(report=empty_report, health=health)

        # Execute based on mode
        try:
            if mode == "deep_scan":
                report, health = await self._deep_scan_with_health(
                    cash_flow_months=directives.time_window_months
                )
            elif mode == "simulation":
                report, health = await self._simulation_with_health(directives)
            elif mode == "balance_check":
                report, health = await self._balance_check_with_health(directives)
            elif mode == "specific_query":
                # For specific_query, fall back to deep_scan with health for now
                report, health = await self._deep_scan_with_health(
                    cash_flow_months=directives.time_window_months
                )
            else:
                # Unknown mode: fallback to deep_scan
                logger.warning(f"QuantAgent: Unknown mode '{mode}', using deep_scan")
                report, health = await self._deep_scan_with_health()

            total_time = time.time() - total_start
            logger.info(
                "quant_execute_with_health_complete",
                status=health.status.value,
                duration_s=round(total_time, 2),
            )
            return QuantResultWithHealth(report=report, health=health)

        except Exception as e:
            # Unexpected error - return UNAVAILABLE
            logger.exception("quant_execute_with_health_unexpected_error", error=str(e))
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=["firefly_sql"],
                error=str(e),
            )
            return QuantResultWithHealth(report=empty_report, health=health)

    async def _deep_scan_with_health(
        self,
        cash_flow_months: int = 12,
    ) -> tuple[QuantReport, DataHealthReport]:
        """
        Deep scan with health reporting - no exceptions thrown.
        
        CRITICAL: This method delegates to perform_deep_scan() to ensure
        consistency with /quant/deepscan endpoint (sidebar data source).
        Single source of truth for all financial calculations.

        Returns:
            Tuple of (QuantReport, DataHealthReport)
        """
        try:
            # CRITICAL: Use perform_deep_scan() to ensure consistency with sidebar
            # This ensures both chat analysis and sidebar use identical calculation logic
            report = await self.perform_deep_scan(
                cash_flow_series=None,  # Use calculated burn series
                current_cash=0.0,  # Will use liquid_assets from net_worth.financial_structure (extracted automatically)
                cash_flow_months=cash_flow_months,
                shock_income_drop_pct=0.2,  # Standard shock test
                shock_expense_increase_pct=0.15,  # Standard shock test
                fx_rates=None,  # Use DEFAULT_RATES
                use_sql=True,  # Always use SQL (fast path)
            )

            # Extract data for health assessment
            net_worth = report.metrics.net_worth
            total_assets = net_worth.total_assets if net_worth else 0.0
            cash_flow = report.metrics.cash_flow
            expenses = report.metrics.top_expenses
            avg_income = sum(cf.income for cf in cash_flow) / len(cash_flow) if cash_flow else 0.0

            # Check for empty data (new user scenario)
            has_cash_flow = len(cash_flow) > 0
            has_expenses = len(expenses) > 0

            if total_assets == 0 and not has_cash_flow and not has_expenses:
                # New user - no data yet
                empty_report = self._build_empty_report()
                health = DataHealthReport.empty(action_required="import_transactions")
                return empty_report, health

            # Determine health status
            # Check for partial data scenarios
            missing_types: list[str] = []
            if not has_expenses:
                missing_types.append("expenses")
            if avg_income == 0:
                missing_types.append("income")

            if missing_types:
                health = DataHealthReport.partial(
                    available=["firefly_sql"],
                    failed=[],
                    missing_types=missing_types,
                )
            else:
                health = DataHealthReport.healthy(sources=["firefly_sql"])

            return report, health

        except Exception as e:
            logger.error("quant_deep_scan_with_health_failed", error=str(e))
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=["firefly_sql"],
                error=str(e),
            )
            return empty_report, health

    async def _simulation_with_health(
        self, directives: QuantDirectives
    ) -> tuple[SpendingSimulationReport, DataHealthReport]:
        """
        Spending simulation with health reporting.
        """
        params = directives.simulation_params or {}
        amount = float(params.get("amount", 0))
        currency = params.get("currency", "HKD")
        fx_rates = {"HKD": 1.0, "USD": 7.8, "CNY": 1.08, "JPY": 0.05}
        fx_rate = fx_rates.get(currency, 1.0)

        try:
            report = await self.simulate_spending_plan(
                expense_amount=amount,
                expense_currency=currency,
                fx_rate=fx_rate,
            )
            health = DataHealthReport.healthy(sources=["firefly_sql"])
            return report, health
        except Exception as e:
            logger.error("quant_simulation_with_health_failed", error=str(e))
            # Return minimal simulation report
            empty_sim = SpendingSimulationReport(
                simulation=SimulationResult(
                    expense_original=amount,
                    expense_currency=currency,
                    fx_rate_used=fx_rate,
                    expense_base_hkd=amount * fx_rate,
                    expense_buffered_hkd=amount * fx_rate * 1.05,
                    safety_margin_pct=0.05,
                    liquid_assets_pre=0,
                    liquid_assets_post=0,
                    runway_pre_months=0,
                    runway_post_months=0,
                    status="Error",
                ),
                metrics={},
            )
            health = DataHealthReport.unavailable(
                failed_sources=["firefly_sql"],
                error=str(e),
            )
            return empty_sim, health

    async def _balance_check_with_health(
        self, directives: QuantDirectives
    ) -> tuple[QuantReport, DataHealthReport]:
        """
        Balance check with health reporting.
        """
        try:
            # For balance_check, we don't have cash_flow data, so use 0 for avg_expense
            net_worth = await self.sql_repo.get_net_worth(avg_monthly_expense=0.0)
            total_assets = net_worth.get("total_assets", 0)

            if total_assets == 0:
                empty_report = self._build_empty_report()
                health = DataHealthReport.empty(action_required="import_transactions")
                return empty_report, health

            report = build_report(
                expenses=[],
                incomes=[],
                cash_flow=[],
                burn_stats={"mean": 0, "median": 0, "std": 0, "volatility": "N/A"},
                runway={"months": 0, "status": "N/A - Balance Check Only"},
                shock_case={
                    "baseline_income": 0.0,
                    "baseline_expense": 0.0,
                    "baseline_net": 0.0,
                    "shock_income": 0.0,
                    "shock_expense": 0.0,
                    "shock_net": 0.0,
                    "shock_burn": 0.0,
                    "income_drop_pct": 0.0,
                    "expense_increase_pct": 0.0,
                },
                anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
                tx_count=-1,
                net_worth=net_worth,
                rebalancing={"targets": [], "total_rebalance_amount": 0},
                monte_carlo={
                    "success_rate": 0,
                    "median_outcome": 0,
                    "worst_case": 0,
                    "best_case": 0,
                    "simulations": 0,
                },
            )
            health = DataHealthReport.healthy(sources=["firefly_sql"])
            return report, health

        except Exception as e:
            logger.error("quant_balance_check_with_health_failed", error=str(e))
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=["firefly_sql"],
                error=str(e),
            )
            return empty_report, health

    def _build_empty_report(self) -> QuantReport:
        """Build an empty QuantReport for error/empty states."""
        return build_report(
            expenses=[],
            incomes=[],
            cash_flow=[],
            burn_stats={"mean": 0, "median": 0, "std": 0, "volatility": "N/A"},
            runway={"months": 0, "status": "No Data"},
            shock_case={
                "baseline_income": 0.0,
                "baseline_expense": 0.0,
                "baseline_net": 0.0,
                "shock_income": 0.0,
                "shock_expense": 0.0,
                "shock_net": 0.0,
                "shock_burn": 0.0,
                "income_drop_pct": 0.0,
                "expense_increase_pct": 0.0,
            },
            anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
            tx_count=0,
            net_worth={
                "total_assets": 0,
                "total_liabilities": 0,
                "net_worth": 0,
                "assets_breakdown": [],
            },
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "success_rate": 0,
                "median_outcome": 0,
                "worst_case": 0,
                "best_case": 0,
                "simulations": 0,
            },
        )

    async def _execute_specific_query(self, directives: QuantDirectives) -> QuantReport:
        """
        Execute specific category query with sanitization.

        Security: Intent keywords are fuzzy-matched against real accounts.
        """
        # Hydrate ledger first
        entries, options_map, tx_count = await hydrate_ledger(
            self.limit, self.max_pages
        )

        # Build account set from entries
        account_set = self._extract_accounts_from_entries(entries)

        # Sanitize intent keywords
        sanitizer = CategorySanitizer(account_set)
        sanitized_accounts = sanitizer.sanitize(directives.target_categories_intent)

        if not sanitized_accounts:
            logger.warning(
                "QuantAgent: No valid accounts after sanitization, degrading to deep_scan"
            )
            return await self.perform_deep_scan(
                cash_flow_months=directives.time_window_months
            )

        logger.info(
            f"QuantAgent specific_query: Querying {len(sanitized_accounts)} accounts"
        )

        # Detect base currency from accounts
        base_currency = await detect_primary_currency(fallback_currency="HKD", rates=DEFAULT_RATES)

        # Build targeted BQL query
        # Filter expenses/income to matched accounts only
        expenses = query_expenses(entries, options_map, rates=DEFAULT_RATES, base_currency=base_currency)
        incomes = query_income(entries, options_map, rates=DEFAULT_RATES, base_currency=base_currency)

        # Filter results to sanitized accounts
        filtered_expenses = [
            (acct, val)
            for acct, val in expenses
            if any(s.lower() in acct.lower() for s in sanitized_accounts)
        ]
        filtered_incomes = [
            (acct, val)
            for acct, val in incomes
            if any(s.lower() in acct.lower() for s in sanitized_accounts)
        ]

        # Build minimal report
        cash_flow = monthly_cash_flow(
            entries, options_map, months=directives.time_window_months, rates=DEFAULT_RATES, base_currency=base_currency
        )
        burn_stats = calculate_burn_stats([max(-cf["net"], 0.0) for cf in cash_flow])

        return build_report(
            expenses=filtered_expenses if filtered_expenses else expenses[:5],
            incomes=filtered_incomes if filtered_incomes else incomes[:5],
            cash_flow=cash_flow,
            burn_stats=burn_stats,
            runway={"months": 0, "status": "N/A - Specific Query"},
            shock_case={
                "baseline_income": 0.0,
                "baseline_expense": 0.0,
                "baseline_net": 0.0,
                "shock_income": 0.0,
                "shock_expense": 0.0,
                "shock_net": 0.0,
                "shock_burn": 0.0,
                "income_drop_pct": 0.0,
                "expense_increase_pct": 0.0,
            },
            anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
            tx_count=tx_count,
            net_worth={
                "total_assets": 0,
                "total_liabilities": 0,
                "net_worth": 0,
                "assets_breakdown": [],
            },
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "success_rate": 0,
                "median_outcome": 0,
                "worst_case": 0,
                "best_case": 0,
                "simulations": 0,
            },
        )

    async def _execute_simulation(
        self, directives: QuantDirectives
    ) -> SpendingSimulationReport:
        """Execute spending simulation."""
        params = directives.simulation_params or {}

        amount = float(params.get("amount", 0))
        currency = params.get("currency", "HKD")

        # Get FX rate (simplified - in production, get from Scout)
        fx_rates = {"HKD": 1.0, "USD": 7.8, "CNY": 1.08, "JPY": 0.05}
        fx_rate = fx_rates.get(currency, 1.0)

        return await self.simulate_spending_plan(
            expense_amount=amount, expense_currency=currency, fx_rate=fx_rate
        )

    async def _execute_balance_check(self, directives: QuantDirectives) -> QuantReport:
        """Execute simple balance check (minimal computation)."""
        entries, options_map, tx_count = await hydrate_ledger(
            self.limit, self.max_pages
        )

        # Detect base currency from accounts
        base_currency = await detect_primary_currency(fallback_currency="HKD", rates=DEFAULT_RATES)
        
        # Only compute net worth - skip expensive operations
        net_worth = await query_net_worth(entries, options_map, rates=DEFAULT_RATES, base_currency=base_currency)

        # Minimal report
        return build_report(
            expenses=[],
            incomes=[],
            cash_flow=[],
            burn_stats={"mean": 0, "median": 0, "std": 0, "volatility": "N/A"},
            runway={"months": 0, "status": "N/A - Balance Check Only"},
            shock_case={
                "baseline_income": 0.0,
                "baseline_expense": 0.0,
                "baseline_net": 0.0,
                "shock_income": 0.0,
                "shock_expense": 0.0,
                "shock_net": 0.0,
                "shock_burn": 0.0,
                "income_drop_pct": 0.0,
                "expense_increase_pct": 0.0,
            },
            anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
            tx_count=tx_count,
            net_worth=net_worth,
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "success_rate": 0,
                "median_outcome": 0,
                "worst_case": 0,
                "best_case": 0,
                "simulations": 0,
            },
        )

    def _extract_accounts_from_entries(self, entries: list["Directive"]) -> set[str]:
        """Extract all unique account names from Beancount entries."""
        accounts: set[str] = set()

        for entry in entries:
            # Check if it's an Open directive
            if hasattr(entry, "account"):
                accounts.add(entry.account)
            # Check if it's a Transaction with postings
            if hasattr(entry, "postings"):
                for posting in entry.postings:
                    if hasattr(posting, "account"):
                        accounts.add(posting.account)

        return accounts

    def _extract_liquid_assets_from_net_worth(
        self, net_worth: dict[str, Any], fallback_value: float = 0.0
    ) -> float:
        """
        Extract liquid assets from net_worth data structure.
        
        Priority order (most accurate to least accurate):
        1. financial_structure.liquid_assets (most accurate - excludes illiquid assets)
        2. total_assets (fallback - includes all assets)
        3. fallback_value (default fallback)
        
        This method ensures we always use the most accurate liquidity data available
        from the user's actual account balances, avoiding hardcoded values.
        
        Args:
            net_worth: Net worth dictionary from query_net_worth() or SQL repo
            fallback_value: Value to return if no liquid assets found
        
        Returns:
            Liquid assets amount in base currency
        """
        if not net_worth or not isinstance(net_worth, dict):
            return fallback_value
        
        # Priority 1: financial_structure.liquid_assets (most accurate)
        financial_structure = net_worth.get("financial_structure")
        if financial_structure and isinstance(financial_structure, dict):
            liquid_assets = financial_structure.get("liquid_assets")
            if liquid_assets is not None and liquid_assets > 0:
                return float(liquid_assets)
        
        # Priority 2: total_assets (fallback - less accurate but better than nothing)
        total_assets = net_worth.get("total_assets")
        if total_assets is not None and total_assets > 0:
            return float(total_assets)
        
        # Priority 3: fallback_value
        return fallback_value

    async def get_account_schema_summary(self) -> list[str]:
        """
        Get Top-2 Level account names for Router context injection.

        Returns:
            List of account prefixes like ["Assets:Bank", "Expenses:Food", "Income:Salary"]
        """
        entries, options_map, _ = await hydrate_ledger(self.limit, self.max_pages)
        all_accounts = self._extract_accounts_from_entries(entries)

        # Extract top 2 levels
        top2_accounts: set[str] = set()
        for account in all_accounts:
            parts = account.split(":")
            if len(parts) >= 2:
                top2_accounts.add(f"{parts[0]}:{parts[1]}")
            elif len(parts) == 1:
                top2_accounts.add(parts[0])

        return sorted(list(top2_accounts))

    # =====================================================
    # Legacy Methods (preserved for backward compatibility)
    # =====================================================

    async def perform_deep_scan(
        self,
        cash_flow_series: list[float] | None = None,
        current_cash: float = 0.0,
        cash_flow_months: int = 12,
        shock_income_drop_pct: float = 0.2,
        shock_expense_increase_pct: float = 0.15,
        fx_rates: dict[str, float] | None = None,
        use_sql: bool = True,
    ) -> QuantReport:
        """
        Execute a full scan with currency normalization.
        Tries Direct SQL first, falls back to API hydration.
        """
        rates = fx_rates or DEFAULT_RATES

        # 0. SQL Fast Path
        if use_sql:
            try:
                logger.info("quant_deep_scan_start", mode="sql")
                sql_start = time.time()
                import asyncio

                # Pre-connect to ensure pool is warm
                connect_start = time.time()
                await self.sql_repo.connect()
                logger.debug("quant_pool_connected", elapsed_ms=int((time.time() - connect_start)*1000))

                # Execute queries in parallel (net_worth needs avg_expense, so fetch cash_flow first)
                query_start = time.time()
                cash_flow_task = self.sql_repo.get_monthly_cashflow(cash_flow_months)
                expenses_task = self.sql_repo.get_category_breakdown("Expense")
                incomes_task = self.sql_repo.get_category_breakdown("Revenue")

                cash_flow, expenses, incomes = await asyncio.gather(
                    cash_flow_task, expenses_task, incomes_task
                )
                
                # Calculate avg_expense for net_worth calculation
                count = len(cash_flow)
                if count > 0:
                    avg_expense = sum(cf["expense"] for cf in cash_flow) / count
                else:
                    avg_expense = 0.0
                
                # Now fetch net_worth with avg_expense for financial_structure calculation
                net_worth = await self.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)
                
                query_elapsed_ms = int((time.time() - query_start)*1000)
                total_elapsed_s = time.time() - sql_start
                logger.info(
                    "quant_sql_fetch_complete",
                    query_elapsed_ms=query_elapsed_ms,
                    total_elapsed_s=round(total_elapsed_s, 2),
                    net_worth=net_worth.get('total_assets', 0),
                    cash_flow_months=len(cash_flow),
                    expense_categories=len(expenses),
                    income_sources=len(incomes),
                )

                # Calculations
                if count > 0:
                    avg_income = sum(cf["income"] for cf in cash_flow) / count
                else:
                    avg_income = 0.0

                avg_net = avg_income - avg_expense

                burn_series = [max(-cf["net"], 0.0) for cf in cash_flow]
                if cash_flow_series:
                    burn_series = [float(x) for x in cash_flow_series]

                burn_stats = calculate_burn_stats(burn_series)

                # Extract liquid assets from net_worth (prioritizes financial_structure.liquid_assets)
                liquid_assets = self._extract_liquid_assets_from_net_worth(net_worth, fallback_value=0.0)
                cash_for_runway = current_cash if current_cash > 0 else liquid_assets
                current_burn = abs(avg_net) if avg_net < 0 else 0.0

                runway = simulate_runway(
                    current_cash=cash_for_runway,
                    monthly_burn=current_burn,
                    monthly_expense=avg_expense,
                    monthly_income=avg_income,
                )

                shock_case = simulate_shock(
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                    income_drop_pct=shock_income_drop_pct,
                    expense_increase_pct=shock_expense_increase_pct,
                )

                rebalancing = calculate_rebalancing(
                    assets_breakdown=net_worth.get("assets_breakdown", []),
                    total_assets=net_worth.get("total_assets", 0.0),
                )

                # Use liquid assets for Monte Carlo (more accurate for investment projections)
                liquid_assets_for_mc = self._extract_liquid_assets_from_net_worth(net_worth, fallback_value=0.0)
                monte_carlo = run_monte_carlo(
                    current_net_worth=liquid_assets_for_mc,
                    monthly_net_flow=avg_net,
                )

                anomalies = {
                    "monthly_expense_spikes": detect_monthly_anomalies(cash_flow),
                    "duplicate_transactions": [],  # Skipped in SQL mode
                }

                return build_report(
                    expenses=expenses[:10],
                    incomes=incomes[:10],
                    cash_flow=cash_flow,
                    burn_stats=burn_stats,
                    runway=runway,
                    shock_case=shock_case,
                    anomalies=anomalies,
                    tx_count=-1,
                    net_worth=net_worth,
                    rebalancing=rebalancing,
                    monte_carlo=monte_carlo,
                )

            except Exception as e:
                # OPTIMIZATION: Don't fall back to slow API mode - fail fast instead
                logger.error(
                    "quant_sql_failed_no_fallback",
                    error=str(e),
                    reason="API fallback disabled for performance",
                )
                # Return minimal report with error info instead of 80+ second API call
                return build_report(
                    expenses=[],
                    incomes=[],
                    cash_flow=[],
                    burn_stats={"mean": 0, "median": 0, "std": 0, "min": 0, "max": 0},
                    runway={"months": 0, "status": "error", "recommendation": f"SQL failed: {e}"},
                    shock_case={"status": "error"},
                    anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
                    tx_count=-1,
                    net_worth={"total_assets": 0, "total_liabilities": 0, "net_worth": 0, "assets_breakdown": []},
                    rebalancing={"recommendations": [], "status": "error"},
                    monte_carlo={"simulations": [], "percentiles": {}},
                )

        # =====================================================
        # LEGACY: API Fallback Path (DISABLED for performance)
        # =====================================================
        # This path takes 80+ seconds due to paginated API calls.
        # Kept here for reference but should never execute.
        # If SQL mode is disabled (use_sql=False), raise an error.
        raise RuntimeError(
            "SQL mode is required but failed or was disabled. "
            "API fallback is disabled for performance reasons (takes 80+ seconds). "
            "Please ensure MySQL database is accessible."
        )

    async def simulate_spending_plan(
        self,
        expense_amount: float,
        expense_currency: str = "HKD",
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
        source: str = "sql",
    ) -> SpendingSimulationReport:
        """
        Simulate a specific spending plan with rigorous liquidity checks.

        Args:
            expense_amount: Amount of the expense
            expense_currency: Currency of the expense
            fx_rate: Exchange rate to HKD
            safety_margin_pct: Safety margin percentage
            source: Data source - "sql" (fast) or "api" (fallback)
        """
        total_start = time.time()
        logger.info(
            "quant_simulate_spending_plan_start",
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
            source=source,
        )

        # =====================================================
        # SQL Fast Path (default)
        # =====================================================
        if source == "sql":
            try:
                sql_start = time.time()
                logger.debug("quant_simulate_sql_path_start")

                # Connect to SQL
                await self.sql_repo.connect()

                # 1. Get cash flow first to calculate avg_expense
                cf_start = time.time()
                cash_flow_list = await self.sql_repo.get_monthly_cashflow(months=12)
                if cash_flow_list:
                    avg_expense = sum(cf.get("expense", 0) for cf in cash_flow_list) / len(cash_flow_list)
                else:
                    avg_expense = 0.0
                
                # 2. Get net worth (includes liquid assets and financial_structure)
                nw_start = time.time()
                net_worth_data = await self.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)
                # Extract liquid assets using unified method (prioritizes financial_structure.liquid_assets)
                liquid_assets = self._extract_liquid_assets_from_net_worth(net_worth_data, fallback_value=0.0)
                liquid_data = {
                    "liquid_assets": liquid_assets,
                    "breakdown": net_worth_data.get("assets_breakdown", []),
                }
                nw_time = time.time() - nw_start
                logger.debug(
                    "quant_simulate_sql_net_worth",
                    liquid_assets=liquid_assets,
                    duration_ms=int(nw_time * 1000),
                )

                # 3. Calculate income and net flow from already-fetched cash_flow_list
                if cash_flow_list:
                    avg_income = sum(cf.get("income", 0) for cf in cash_flow_list) / len(cash_flow_list)
                    avg_net = avg_income - avg_expense
                else:
                    avg_income = 0.0
                    avg_net = 0.0

                sql_time = time.time() - sql_start
                logger.info(
                    "quant_simulate_sql_complete",
                    duration_ms=int(sql_time * 1000),
                    liquid_assets=liquid_assets,
                )

            except Exception as e:
                logger.warning(
                    "quant_simulate_sql_failed",
                    error=str(e),
                    error_type=type(e).__name__,
                    fallback="api",
                )
                source = "api"

        # =====================================================
        # API Fallback Path (only if SQL failed)
        # =====================================================
        if source == "api":
            # 1. Hydrate ledger
            hydrate_start = time.time()
            logger.debug("quant_simulate_api_hydrate_start")
            entries, options_map, _ = await hydrate_ledger(self.limit, self.max_pages)
            hydrate_time = time.time() - hydrate_start
            logger.debug(
                "quant_simulate_api_hydrate_complete",
                duration_ms=int(hydrate_time * 1000),
                entries_count=len(entries),
            )

            # Detect base currency from accounts
            base_currency = await detect_primary_currency(fallback_currency="HKD", rates=DEFAULT_RATES)

            # 2. Query liquid assets
            liquid_start = time.time()
            logger.debug("quant_simulate_api_liquid_start")
            liquid_data = await query_liquid_assets(entries, options_map, rates=DEFAULT_RATES, base_currency=base_currency)
            liquid_assets = liquid_data["liquid_assets"]
            liquid_time = time.time() - liquid_start
            logger.debug(
                "quant_simulate_api_liquid_complete",
                duration_ms=int(liquid_time * 1000),
                liquid_assets=liquid_assets,
            )

            # 3. Calculate cash flow
            cf_start = time.time()
            logger.debug("quant_simulate_api_cashflow_start", months=12)
            cash_flow = monthly_cash_flow(entries, options_map, months=12, rates=DEFAULT_RATES, base_currency=base_currency)
            if cash_flow:
                avg_expense = sum(cf["expense"] for cf in cash_flow) / len(cash_flow)
                avg_income = sum(cf["income"] for cf in cash_flow) / len(cash_flow)
                avg_net = avg_income - avg_expense
            else:
                avg_expense = 0.0
                avg_income = 0.0
                avg_net = 0.0
            cf_time = time.time() - cf_start
            logger.debug(
                "quant_simulate_api_cashflow_complete",
                duration_ms=int(cf_time * 1000),
                avg_income=avg_income,
                avg_expense=avg_expense,
            )

        # =====================================================
        # Run simulation (works for both SQL and API paths)
        # =====================================================
        survival_burn = avg_expense

        sim_start = time.time()
        logger.debug("quant_simulate_expense_start")
        logger.info(
            "quant_simulate_expense_params",
            liquid_assets=liquid_assets,
            survival_burn=survival_burn,
            expense_amount=expense_amount,
        )
        # Calculate actual burn rate (net cash flow if negative)
        actual_burn = max(0, avg_expense - avg_income)  # Burn only if spending > income
        
        simulation = simulate_discrete_expense(
            current_liquid_assets=liquid_assets,
            monthly_burn=actual_burn,  # Use actual burn rate (0 if saving)
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
            safety_margin_pct=safety_margin_pct,
            monthly_expense=avg_expense,  # For emergency runway calculation
        )
        sim_time = time.time() - sim_start
        logger.debug(
            "quant_simulate_expense_complete",
            duration_ms=int(sim_time * 1000),
            status=simulation.get("status", "N/A"),
            runway_months=simulation.get("runway_post_months", 0),
        )
        logger.info("quant_simulate_result", simulation=simulation)

        sim_result = SimulationResult(**simulation)

        total_time = time.time() - total_start
        logger.info(
            "quant_simulate_spending_plan_complete",
            total_ms=int(total_time * 1000),
            status=sim_result.status,
            runway_months=sim_result.runway_post_months,
        )

        return SpendingSimulationReport(
            simulation=sim_result,
            metrics={
                "liquid_assets_breakdown": liquid_data,
                "avg_monthly_income": avg_income,
                "avg_monthly_expense": avg_expense,
                "avg_monthly_net_flow": avg_net,
            },
        )
