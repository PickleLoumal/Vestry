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

import asyncio
import time
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from langfuse import observe

# Data query layer (NO calculations - all delegated to engines)
from vestry.agents.quant.analytics import (
    calculate_rebalancing,
    detect_monthly_anomalies,
    detect_primary_currency,
)

# Professional financial engines (ALL calculations go here)
from vestry.agents.quant.engines import (
    CashFlowEngine,
    MarketDataEngine,
    RiskModelEngine,
    ScoringEngine,
    ValuationEngine,
)
from vestry.agents.quant.engines.models import HistoricalDrawdownAnalysis, RunwayState
from vestry.agents.quant.models import (
    AccountActivityDayPoint,
    AccountActivitySeries,
    QuantReport,
    QuantResultWithHealth,
    SimulationResult,
    SpendingSimulationReport,
)
from vestry.agents.quant.reports import build_report
from vestry.domain.health import DataHealthReport
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode

# NOTE: simulations.py is DEPRECATED - all functionality moved to engines
# No imports from simulations.py - all calculations delegated to engines
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.ledger.transaction_duplicates import (
    ExistingTransaction,
    detect_duplicate_review_groups,
)
from vestry.logging import get_logger
from vestry.orchestrator.models import QuantDirectives
from vestry.orchestrator.runtime_context import get_runtime_user_id

logger = get_logger(__name__)

DEFAULT_SHOCK_INCOME_DROP_PCT = 0.2
DEFAULT_SHOCK_EXPENSE_INCREASE_PCT = 0.15
HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS = 3.0
HISTORICAL_DRAWDOWN_FALLBACK_TTL_SECONDS = 5 * 60.0
HISTORICAL_DRAWDOWN_RESULT_TTL_SECONDS = 60 * 60.0


class CategorySanitizer:
    """
    Security component: Validates and sanitizes category intents against real accounts.

    Implements fuzzy matching to map user intent keywords to actual ledger categories.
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

    def __init__(
        self,
        limit: int = 1000,
        max_pages: int = 50,
    ):
        self.limit = limit
        self.max_pages = max_pages
        self._entries_cache = None
        self._options_cache = None
        self._account_set: set[str] | None = None
        self._default_sql_repo = LedgerAnalyticsRepository()
        self._sql_repo_override: Any | None = None
        self._historical_drawdown_cache: dict[
            tuple[Any, ...], tuple[float, HistoricalDrawdownAnalysis]
        ] = {}
        self._historical_drawdown_tasks: dict[tuple[Any, ...], asyncio.Task[None]] = {}

        # Initialize professional financial engines
        # Note: MarketDataEngine requires Scout's AsyncMarketDataClient
        # For now, initialize without it (engines will use fallback modes)
        # Engines can be injected later via dependency injection if needed
        self.market_data_engine = MarketDataEngine(scout_sources=None)
        self.valuation_engine = ValuationEngine()
        self.risk_model_engine = RiskModelEngine(market_data=self.market_data_engine)
        self.cashflow_engine = CashFlowEngine(market_data=self.market_data_engine)
        self.scoring_engine = ScoringEngine()

    @property
    def sql_repo(self) -> LedgerAnalyticsRepository:
        if self._sql_repo_override is not None:
            return self._sql_repo_override
        owner_user_id = get_runtime_user_id() or get_ledger_owner_user_id()
        if owner_user_id:
            return LedgerAnalyticsRepository(owner_user_id=owner_user_id)
        return self._default_sql_repo

    @sql_repo.setter
    def sql_repo(self, value: Any) -> None:
        self._sql_repo_override = value

    async def _resolve_reporting_fx_rate(self, currency: str | None) -> float:
        reporting_currency = await detect_primary_currency()
        from_currency = (currency or reporting_currency).upper()
        if from_currency == reporting_currency:
            return 1.0
        try:
            rate = await LedgerFxService().get_rate(from_currency, reporting_currency)
            return float(rate)
        except Exception as exc:
            raise ValueError(
                f"Missing FX rate for {from_currency}/{reporting_currency}"
            ) from exc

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
            available_sources.append("ledger_sql")
        except Exception as e:
            failed_sources.append("ledger_sql")
            sql_error = str(e)
            logger.error("quant_sql_connection_failed", error=sql_error)

        # If SQL failed, return UNAVAILABLE immediately
        if "ledger_sql" in failed_sources:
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
                    cash_flow_months=directives.time_window_months,
                    shock_income_drop_pct=directives.shock_income_drop_pct,
                    shock_expense_increase_pct=directives.shock_expense_increase_pct,
                )
            elif mode == "simulation":
                report, health = await self._simulation_with_health(directives)
            elif mode == "balance_check":
                report, health = await self._balance_check_with_health(directives)
            elif mode == "specific_query":
                # For specific_query, fall back to deep_scan with health for now
                report, health = await self._deep_scan_with_health(
                    cash_flow_months=directives.time_window_months,
                    shock_income_drop_pct=directives.shock_income_drop_pct,
                    shock_expense_increase_pct=directives.shock_expense_increase_pct,
                )
            else:
                # Unknown mode: fallback to deep_scan
                logger.warning(f"QuantAgent: Unknown mode '{mode}', using deep_scan")
                report, health = await self._deep_scan_with_health(
                    shock_income_drop_pct=directives.shock_income_drop_pct,
                    shock_expense_increase_pct=directives.shock_expense_increase_pct,
                )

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
                failed_sources=["ledger_sql"],
                error=str(e),
            )
            return QuantResultWithHealth(report=empty_report, health=health)

    async def _deep_scan_with_health(
        self,
        cash_flow_months: int = 3,
        shock_income_drop_pct: float | None = None,
        shock_expense_increase_pct: float | None = None,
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
            income_drop_pct = (
                DEFAULT_SHOCK_INCOME_DROP_PCT
                if shock_income_drop_pct is None
                else shock_income_drop_pct
            )
            expense_increase_pct = (
                DEFAULT_SHOCK_EXPENSE_INCREASE_PCT
                if shock_expense_increase_pct is None
                else shock_expense_increase_pct
            )
            report = await self.perform_deep_scan(
                cash_flow_series=None,  # Use calculated burn series
                current_cash=0.0,  # Will use liquid_assets from net_worth.financial_structure (extracted automatically)
                cash_flow_months=cash_flow_months,
                shock_income_drop_pct=income_drop_pct,
                shock_expense_increase_pct=expense_increase_pct,
                fx_rates=None,  # Use ledger-backed FxRateModel
                use_sql=True,  # Always use SQL (fast path)
            )

            # Extract data for health assessment
            net_worth = report.metrics.net_worth
            total_assets = net_worth.total_assets if net_worth else 0.0
            cash_flow = report.metrics.cash_flow
            expenses = report.metrics.top_expenses
            avg_income = (
                sum(cf.income for cf in cash_flow) / len(cash_flow)
                if cash_flow
                else 0.0
            )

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
                    available=["ledger_sql"],
                    failed=[],
                    missing_types=missing_types,
                )
            else:
                health = DataHealthReport.healthy(sources=["ledger_sql"])

            return report, health

        except Exception as e:
            logger.error("quant_deep_scan_with_health_failed", error=str(e))
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=["ledger_sql"],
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
        currency = params.get("currency")
        fx_rate = 1.0

        try:
            fx_rate = await self._resolve_reporting_fx_rate(currency)
            report = await self.simulate_spending_plan(
                expense_amount=amount,
                expense_currency=currency,
                fx_rate=fx_rate,
            )
            health = DataHealthReport.healthy(sources=["ledger_sql"])
            return report, health
        except Exception as e:
            logger.error("quant_simulation_with_health_failed", error=str(e))
            # Return minimal simulation report
            empty_sim = SpendingSimulationReport(
                simulation=SimulationResult(
                    expense_original=amount,
                    expense_currency=currency or "",
                    reporting_currency=currency or "",
                    fx_rate_used=fx_rate,
                    expense_reporting_amount=amount * fx_rate,
                    expense_buffered_reporting_amount=amount * fx_rate * 1.05,
                    safety_margin_pct=0.05,
                    liquid_assets_pre=0,
                    liquid_assets_post=0,
                    emergency_coverage_pre_months=None,
                    emergency_coverage_post_months=None,
                    emergency_coverage_pre_state=RunwayState.UNAVAILABLE,
                    emergency_coverage_post_state=RunwayState.UNAVAILABLE,
                    net_burn_runway_pre_months=None,
                    net_burn_runway_post_months=None,
                    net_burn_runway_pre_state=RunwayState.UNAVAILABLE,
                    net_burn_runway_post_state=RunwayState.UNAVAILABLE,
                    status="Error",
                ),
                metrics={},
            )
            health = DataHealthReport.unavailable(
                failed_sources=["ledger_sql"],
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
            net_worth = await self.sql_repo.get_net_worth()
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
                runway={
                    "months": None,
                    "state": "unavailable",
                    "status": "N/A - Balance Check Only",
                },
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
                anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
                tx_count=-1,
                net_worth=net_worth,
                rebalancing={"targets": [], "total_rebalance_amount": 0},
                monte_carlo={
                    "iterations": 0,
                    "confidence_interval_95": (0.0, 0.0),
                    "median_outcome": 0.0,
                    "success_rate": 0.0,
                    "simulated_paths": [],
                },
            )
            health = DataHealthReport.healthy(sources=["ledger_sql"])
            return report, health

        except Exception as e:
            logger.error("quant_balance_check_with_health_failed", error=str(e))
            empty_report = self._build_empty_report()
            health = DataHealthReport.unavailable(
                failed_sources=["ledger_sql"],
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
            runway={"months": None, "state": "unavailable", "status": "No Data"},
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
            anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
            tx_count=0,
            net_worth=None,
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "iterations": 0,
                "confidence_interval_95": (0.0, 0.0),
                "median_outcome": 0.0,
                "success_rate": 0.0,
                "simulated_paths": [],
            },
            historical_drawdown=None,
        )

    @staticmethod
    def _format_currency(value: float, currency: str) -> str:
        """
        Format currency value for citation display.

        Uses compact notation for large values:
        - >= 1M: "HKD 3.48M"
        - >= 1K: "HKD 348K"
        - < 1K: "HKD 348.00"

        Args:
            value: Numeric value to format
            currency: Currency code supplied by the user's ledger settings.

        Returns:
            Formatted string like "HKD 3.48M" or "USD 1.2K"
        """
        abs_value = abs(value)
        sign = "-" if value < 0 else ""

        if abs_value >= 1_000_000:
            return f"{sign}{currency} {abs_value / 1_000_000:.2f}M"
        elif abs_value >= 1_000:
            return f"{sign}{currency} {abs_value / 1_000:.1f}K"
        else:
            return f"{sign}{currency} {abs_value:.2f}"

    async def _execute_specific_query(self, directives: QuantDirectives) -> QuantReport:
        """
        Execute specific category query with sanitization.
        """
        category_names = await self.sql_repo.get_expense_category_names()
        sanitizer = CategorySanitizer(set(category_names))
        sanitized_categories = sanitizer.sanitize(directives.target_categories_intent)

        if not sanitized_categories:
            logger.warning(
                "QuantAgent: No valid categories after sanitization, degrading to deep_scan"
            )
            return await self.perform_deep_scan(
                cash_flow_months=directives.time_window_months
            )

        logger.info(
            f"QuantAgent specific_query: Querying {len(sanitized_categories)} categories"
        )

        window = CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=directives.time_window_months,
            as_of=ledger_business_date(),
        )
        scope = FinancialAnalysisScope.create(
            window=window,
            reporting_currency=await self.sql_repo.get_reporting_currency(),
            category_view=CategoryView.FULL_PATH,
        )
        expenses = await self.sql_repo.get_category_breakdown("Expense", scope=scope)
        incomes = await self.sql_repo.get_category_breakdown("Revenue", scope=scope)

        # Filter results to sanitized accounts
        filtered_expenses = [
            row
            for row in expenses
            if any(
                s.lower() in str(row.get("path") or row.get("name") or "").lower()
                for s in sanitized_categories
            )
        ]
        filtered_incomes = [
            row
            for row in incomes
            if any(
                s.lower() in str(row.get("path") or row.get("name") or "").lower()
                for s in sanitized_categories
            )
        ]

        # Build minimal report
        cash_flow = await self.sql_repo.get_monthly_cashflow(window=window)
        # Delegate to ScoringEngine for burn statistics
        burn_stats = self.scoring_engine.calculate_burn_stats(
            [max(-cf["net"], 0.0) for cf in cash_flow]
        )
        avg_expense = (
            sum(cf.get("expense", 0.0) for cf in cash_flow) / len(cash_flow)
            if cash_flow
            else 0.0
        )
        net_worth = await self.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)

        return build_report(
            expenses=filtered_expenses if filtered_expenses else expenses[:5],
            incomes=filtered_incomes if filtered_incomes else incomes[:5],
            cash_flow=cash_flow,
            burn_stats=burn_stats,
            runway={
                "months": None,
                "state": "unavailable",
                "status": "N/A - Specific Query",
            },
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
            anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
            tx_count=-1,
            net_worth=net_worth,
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "iterations": 0,
                "confidence_interval_95": (0.0, 0.0),
                "median_outcome": 0.0,
                "success_rate": 0.0,
                "simulated_paths": [],
            },
            historical_drawdown=None,
            analysis_scope=scope.metadata(),
        )

    async def _execute_simulation(
        self, directives: QuantDirectives
    ) -> SpendingSimulationReport:
        """Execute spending simulation."""
        params = directives.simulation_params or {}

        amount = float(params.get("amount", 0))
        currency = params.get("currency")

        fx_rate = await self._resolve_reporting_fx_rate(currency)

        return await self.simulate_spending_plan(
            expense_amount=amount, expense_currency=currency, fx_rate=fx_rate
        )

    async def _execute_balance_check(self, _directives: QuantDirectives) -> QuantReport:
        """Execute simple balance check (minimal computation)."""
        cash_flow = await self.sql_repo.get_monthly_cashflow(
            window=CashFlowWindow.resolve(
                mode=CashFlowWindowMode.COMPLETE_MONTHS,
                months=3,
                as_of=ledger_business_date(),
            )
        )
        avg_expense = (
            sum(cf.get("expense", 0.0) for cf in cash_flow) / len(cash_flow)
            if cash_flow
            else 0.0
        )
        net_worth = await self.sql_repo.get_net_worth(avg_monthly_expense=avg_expense)

        # Minimal report
        return build_report(
            expenses=[],
            incomes=[],
            cash_flow=[],
            burn_stats={"mean": 0, "median": 0, "std": 0, "volatility": "N/A"},
            runway={
                "months": None,
                "state": "unavailable",
                "status": "N/A - Balance Check Only",
            },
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
            anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
            tx_count=-1,
            net_worth=net_worth,
            rebalancing={"targets": [], "total_rebalance_amount": 0},
            monte_carlo={
                "iterations": 0,
                "confidence_interval_95": (0.0, 0.0),
                "median_outcome": 0.0,
                "success_rate": 0.0,
                "simulated_paths": [],
            },
            historical_drawdown=None,
        )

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
            Liquid assets amount in reporting currency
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

    def _extract_portfolio_holdings_from_net_worth(
        self, net_worth: dict[str, Any]
    ) -> dict[str, float]:
        """
        Extract investment portfolio holdings from ledger asset breakdown.

        Attempts to identify investment accounts and map to market tickers.
        Falls back to market indices if specific tickers cannot be identified.

        Args:
            net_worth: Net worth dictionary from query_net_worth() or SQL repo

        Returns:
            Dictionary of ticker -> weight (0-1 normalized)
        """
        import re

        if not net_worth or not isinstance(net_worth, dict):
            return {}

        breakdown = net_worth.get("assets_breakdown", [])
        if not breakdown:
            return {}

        # Keywords indicating investment accounts
        investment_keywords = [
            "brokerage",
            "ibkr",
            "stock",
            "etf",
            "fund",
            "investment",
            "securities",
            "portfolio",
            "equity",
            "crypto",
            "btc",
            "eth",
            "retirement",
            "401k",
            "ira",
            "pension",
            "mpf",
        ]

        # Keywords indicating non-investment accounts (exclude)
        exclude_keywords = [
            "cash",
            "checking",
            "savings",
            "wallet",
            "deposit",
            "mortgage",
            "loan",
            "credit",
            "debt",
        ]

        investment_holdings: dict[str, float] = {}
        total_investment_value = 0.0

        for asset in breakdown:
            name = str(asset.get("name", "")).lower()
            value = float(asset.get("value", 0))

            if value <= 0:
                continue

            is_investment = any(kw in name for kw in investment_keywords)
            is_excluded = any(kw in name for kw in exclude_keywords)

            if not is_investment or is_excluded:
                continue

            # Try to extract ticker from account name
            ticker = None
            original_name = str(asset.get("name", ""))

            # Common words to exclude from ticker detection
            common_words = {
                "USD",
                "HKD",
                "CNY",
                "EUR",
                "GBP",
                "JPY",
                "CAD",
                "AUD",  # Currencies
                "MPF",
                "IRA",
                "ETF",
                "IBKR",
                "HSBC",
                "BOC",
                "UBS",  # Brokerages/Institutions
                "BANK",
                "CASH",
                "FUND",
                "STOCK",
                "BOND",
                "ASSET",  # Generic words
            }

            # Pattern 1: Crypto tickers with hyphen (BTC-USD, ETH-USD)
            crypto_match = re.search(r"\b([A-Z]{2,5})-([A-Z]{2,5})\b", original_name)
            if crypto_match:
                ticker = f"{crypto_match.group(1)}-{crypto_match.group(2)}"

            # Pattern 2: Ticker in parentheses - highest priority after crypto
            if not ticker:
                paren_match = re.search(r"\(([A-Z]{2,5})\)", original_name)
                if paren_match:
                    ticker = paren_match.group(1)

            # Pattern 3: Last uppercase word is likely the ticker (after broker name)
            # e.g., "Assets:Brokerage:IBKR AAPL" -> AAPL is last
            if not ticker:
                all_tickers = re.findall(r"\b([A-Z]{2,5})\b", original_name)
                # Filter out common words and take the LAST valid ticker
                valid_tickers = [t for t in all_tickers if t not in common_words]
                if valid_tickers:
                    ticker = valid_tickers[
                        -1
                    ]  # Last one is most likely the actual ticker

            # Fallback: Use market proxy based on account type
            if not ticker:
                if "crypto" in name or "btc" in name:
                    ticker = "BTC-USD"
                elif "eth" in name:
                    ticker = "ETH-USD"
                else:
                    ticker = "SPY"  # Default: S&P 500

            # Accumulate holdings
            if ticker in investment_holdings:
                investment_holdings[ticker] += value
            else:
                investment_holdings[ticker] = value
            total_investment_value += value

        # Normalize weights to 0-1
        if total_investment_value > 0:
            return {
                ticker: value / total_investment_value
                for ticker, value in investment_holdings.items()
            }

        return {}

    def _historical_drawdown_cache_key(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
    ) -> tuple[Any, ...]:
        owner_user_id = (
            get_runtime_user_id() or get_ledger_owner_user_id() or "anonymous"
        )
        holdings = tuple(
            sorted(
                (ticker, round(float(weight), 8))
                for ticker, weight in portfolio_holdings.items()
            )
        )
        return (
            owner_user_id,
            holdings,
            round(current_net_worth, 2),
            round(current_liquid_assets, 2),
            "2020_covid",
        )

    def _historical_drawdown_fallback(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
    ) -> HistoricalDrawdownAnalysis:
        metadata = {
            "start_date": "2020-02-19",
            "end_date": "2020-03-23",
            "duration_months": 1,
        }
        return self.risk_model_engine._estimate_drawdown_fallback(
            portfolio_holdings,
            current_net_worth,
            current_liquid_assets,
            "2020_covid",
            metadata,
        )

    async def _refresh_historical_drawdown(
        self,
        cache_key: tuple[Any, ...],
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
    ) -> None:
        try:
            historical_drawdown = await asyncio.wait_for(
                self.risk_model_engine.analyze_historical_drawdown(
                    portfolio_holdings=portfolio_holdings,
                    current_net_worth=current_net_worth,
                    current_liquid_assets=current_liquid_assets,
                    scenario="2020_covid",
                ),
                timeout=HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "quant_deep_scan_drawdown_timeout",
                timeout_seconds=HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS,
            )
            return
        except Exception as exc:
            logger.warning("quant_deep_scan_drawdown_failed", error=str(exc))
            return

        self._historical_drawdown_cache[cache_key] = (
            time.monotonic() + HISTORICAL_DRAWDOWN_RESULT_TTL_SECONDS,
            historical_drawdown,
        )
        logger.info(
            "quant_deep_scan_drawdown_complete",
            scenario="2020_covid",
            loss_pct=historical_drawdown.peak_to_trough_loss_pct,
        )

    def _cached_historical_drawdown_or_schedule(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
    ) -> HistoricalDrawdownAnalysis:
        cache_key = self._historical_drawdown_cache_key(
            portfolio_holdings,
            current_net_worth,
            current_liquid_assets,
        )
        cached = self._historical_drawdown_cache.get(cache_key)
        now = time.monotonic()
        if cached is not None and cached[0] > now:
            return cached[1]

        fallback = self._historical_drawdown_fallback(
            portfolio_holdings,
            current_net_worth,
            current_liquid_assets,
        )
        self._historical_drawdown_cache[cache_key] = (
            now + HISTORICAL_DRAWDOWN_FALLBACK_TTL_SECONDS,
            fallback,
        )

        if cache_key not in self._historical_drawdown_tasks:
            task = asyncio.create_task(
                self._refresh_historical_drawdown(
                    cache_key,
                    dict(portfolio_holdings),
                    current_net_worth,
                    current_liquid_assets,
                ),
                name="quant-historical-drawdown-refresh",
            )
            self._historical_drawdown_tasks[cache_key] = task
            task.add_done_callback(
                lambda _completed, key=cache_key: self._historical_drawdown_tasks.pop(
                    key, None
                )
            )
            logger.info("quant_deep_scan_drawdown_scheduled", scenario="2020_covid")

        return fallback

    async def _historical_drawdown_with_timeout(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
    ) -> HistoricalDrawdownAnalysis:
        fallback = self._historical_drawdown_fallback(
            portfolio_holdings,
            current_net_worth,
            current_liquid_assets,
        )
        try:
            return await asyncio.wait_for(
                self.risk_model_engine.analyze_historical_drawdown(
                    portfolio_holdings=portfolio_holdings,
                    current_net_worth=current_net_worth,
                    current_liquid_assets=current_liquid_assets,
                    scenario="2020_covid",
                ),
                timeout=HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "quant_deep_scan_drawdown_timeout",
                timeout_seconds=HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning("quant_deep_scan_drawdown_failed", error=str(exc))
        return fallback

    async def analyze_historical_drawdown(
        self,
        scenario: str = "2020_covid",
        _use_sql: bool = True,
    ):
        """
        Analyze historical drawdown using Riskfolio-Lib.

        Calculates how much the user's current portfolio would have lost
        during historical crisis scenarios. Returns raw numerical data only.

        Args:
            scenario: Historical scenario ("2020_covid", "2008_gfc", "2022_rate_hike")
            use_sql: Use SQL fast path (default True)

        Returns:
            HistoricalDrawdownAnalysis with crisis impact metrics
        """
        from vestry.agents.quant.engines.models import HistoricalDrawdownAnalysis

        logger.info("quant_analyze_drawdown_start", scenario=scenario)

        try:
            await self.sql_repo.connect()
            cash_flow = await self.sql_repo.get_monthly_cashflow(
                window=CashFlowWindow.resolve(
                    mode=CashFlowWindowMode.COMPLETE_MONTHS,
                    months=3,
                    as_of=ledger_business_date(),
                )
            )
            avg_expense = (
                sum(cf.get("expense", 0) for cf in cash_flow) / len(cash_flow)
                if cash_flow
                else 0.0
            )
            net_worth = await self.sql_repo.get_net_worth(
                avg_monthly_expense=avg_expense
            )

            # Extract portfolio holdings
            portfolio_holdings = self._extract_portfolio_holdings_from_net_worth(
                net_worth
            )
            current_net_worth = float(net_worth.get("net_worth", 0))
            current_liquid_assets = self._extract_liquid_assets_from_net_worth(
                net_worth, fallback_value=0.0
            )

            # Delegate to RiskModelEngine
            analysis = await self.risk_model_engine.analyze_historical_drawdown(
                portfolio_holdings=portfolio_holdings,
                current_net_worth=current_net_worth,
                current_liquid_assets=current_liquid_assets,
                scenario=scenario,
            )

            logger.info(
                "quant_analyze_drawdown_complete",
                scenario=scenario,
                net_worth=current_net_worth,
                peak_to_trough_pct=analysis.peak_to_trough_loss_pct,
                worst_month_pct=analysis.worst_month_return_pct,
            )

            return analysis

        except Exception as e:
            logger.exception(
                "quant_analyze_drawdown_failed", scenario=scenario, error=str(e)
            )
            # Return empty analysis on error
            return HistoricalDrawdownAnalysis(
                scenario_id=scenario,
                scenario_start_date="",
                scenario_end_date="",
                scenario_duration_months=0,
                current_net_worth=0.0,
                current_liquid_assets=0.0,
                portfolio_holdings={},
                portfolio_value_at_peak=0.0,
                portfolio_value_at_trough=0.0,
                peak_to_trough_loss_pct=0.0,
                peak_to_trough_loss_amount=0.0,
                worst_month_return_pct=0.0,
                worst_month_loss_amount=0.0,
                liquid_assets_at_trough=0.0,
                liquidity_evaporated_amount=0.0,
                liquidity_evaporated_pct=0.0,
                months_to_recover=None,
                recovered=False,
                max_drawdown=0.0,
                volatility_annualized=0.0,
            )

    async def get_account_schema_summary(self) -> list[str]:
        """
        Get canonical expense category names for router context injection.

        Returns:
            List of expense category names.
        """
        return await self.sql_repo.get_expense_category_names()

    # =====================================================
    # Legacy Methods (preserved for backward compatibility)
    # =====================================================

    async def perform_deep_scan(
        self,
        cash_flow_series: list[float] | None = None,
        current_cash: float = 0.0,
        cash_flow_months: int = 3,
        shock_income_drop_pct: float = DEFAULT_SHOCK_INCOME_DROP_PCT,
        shock_expense_increase_pct: float = DEFAULT_SHOCK_EXPENSE_INCREASE_PCT,
        fx_rates: dict[str, float] | None = None,
        use_sql: bool = True,
        account_id: str | None = None,
        account_activity_days: int = 30,
        tag: str | None = None,
        overview_anchor_date: str | None = None,
        overview_range_start: str | None = None,
        background_historical_drawdown: bool = False,
    ) -> QuantReport:
        """
        Execute a full scan with currency normalization.
        Tries Direct SQL first, falls back to API hydration.
        """
        _ = fx_rates

        # 0. SQL Fast Path
        if use_sql:
            try:
                logger.info("quant_deep_scan_start", mode="sql")
                sql_start = time.time()
                import asyncio

                # Pre-connect to ensure pool is warm
                connect_start = time.time()
                await self.sql_repo.connect()
                logger.debug(
                    "quant_pool_connected",
                    elapsed_ms=int((time.time() - connect_start) * 1000),
                )

                repo = self.sql_repo
                await repo.connect()

                # Execute queries in parallel (net_worth needs avg_expense, so fetch cash_flow first)
                query_start = time.time()
                tag_norm = (tag or "").strip() or None
                overview_anchor = (
                    date.fromisoformat(overview_anchor_date)
                    if overview_anchor_date
                    else None
                )
                overview_start = (
                    date.fromisoformat(overview_range_start)
                    if overview_range_start
                    else None
                )
                cash_flow_window = CashFlowWindow.resolve(
                    mode=CashFlowWindowMode.COMPLETE_MONTHS,
                    months=cash_flow_months,
                    as_of=ledger_business_date(),
                )
                analysis_scope = FinancialAnalysisScope.create(
                    window=cash_flow_window,
                    reporting_currency=await repo.get_reporting_currency(),
                    category_view=CategoryView.ROOT,
                )

                # Per-query timing wrapper. Wraps each repo coroutine so we can see
                # where the 35s elapsed budget actually goes. The asyncio.gather
                # concurrency is preserved — each task still races independently
                # and logs only when its own coroutine resolves. Strip after
                # diagnosis lands (see Linear-perf investigation 2026-05-28).
                async def _timed(name: str, coro):
                    t0 = time.time()
                    try:
                        result = await coro
                        logger.info(
                            "quant_subquery_complete",
                            query=name,
                            elapsed_ms=int((time.time() - t0) * 1000),
                        )
                        return result
                    except Exception:
                        logger.exception(
                            "quant_subquery_failed",
                            query=name,
                            elapsed_ms=int((time.time() - t0) * 1000),
                        )
                        raise

                async def _optional_timed(name: str, coro, default):
                    t0 = time.time()
                    try:
                        result = await coro
                        logger.info(
                            "quant_subquery_complete",
                            query=name,
                            elapsed_ms=int((time.time() - t0) * 1000),
                        )
                        return result
                    except Exception as exc:
                        logger.warning(
                            "quant_optional_subquery_unavailable",
                            query=name,
                            error=str(exc),
                            elapsed_ms=int((time.time() - t0) * 1000),
                        )
                        return default

                (
                    cash_flow,
                    expenses,
                    incomes,
                    expense_1m_raw,
                    expense_mtd_raw,
                    income_1m_raw,
                    income_mtd_raw,
                    necessary_cash_flow,
                    daily_cash_flow,
                    unexpected_cash_flow,
                    duplicate_candidate_payload,
                    resilience_floor_inputs,
                ) = await asyncio.gather(
                    _timed(
                        "monthly_cashflow",
                        repo.get_monthly_cashflow(
                            window=cash_flow_window,
                            tag=tag_norm,
                        ),
                    ),
                    _timed(
                        "category_breakdown_expense",
                        repo.get_category_breakdown(
                            "Expense", scope=analysis_scope, tag=tag_norm
                        ),
                    ),
                    _timed(
                        "category_breakdown_revenue",
                        repo.get_category_breakdown(
                            "Revenue", scope=analysis_scope, tag=tag_norm
                        ),
                    ),
                    _timed(
                        "expense_daily_windows_1m",
                        repo.get_expense_daily_windows_1m(
                            tag_norm,
                            anchor_date=overview_anchor,
                            range_start=overview_start,
                        ),
                    ),
                    _timed(
                        "expense_mtd_vs_prior",
                        repo.get_expense_mtd_vs_prior_mtd(tag_norm),
                    ),
                    _timed(
                        "income_daily_windows_1m",
                        repo.get_income_daily_windows_1m(
                            tag_norm,
                            anchor_date=overview_anchor,
                            range_start=overview_start,
                        ),
                    ),
                    _timed(
                        "income_mtd_vs_prior",
                        repo.get_income_mtd_vs_prior_mtd(tag_norm),
                    ),
                    _timed(
                        "necessary_fixed_cashflow",
                        repo.get_monthly_cashflow(
                            window=cash_flow_window,
                            tag="Fixed Expenses",
                        ),
                    ),
                    _timed(
                        "daily_cashflow",
                        repo.get_monthly_cashflow(
                            window=cash_flow_window,
                            tag="Daily Expenses",
                        ),
                    ),
                    _timed(
                        "unexpected_cashflow",
                        repo.get_monthly_cashflow(
                            window=cash_flow_window,
                            tag="Unexpected Expenses",
                        ),
                    ),
                    _optional_timed(
                        "duplicate_transaction_candidates",
                        repo.get_transaction_duplicate_candidates(
                            window=cash_flow_window
                        ),
                        {"transactions": [], "scan": {"unavailable": True}},
                    ),
                    _optional_timed(
                        "resilience_floor_inputs",
                        # Overview chart windows may pin overview_anchor to a
                        # historical period; floor/baseline stay as-of today.
                        repo.get_resilience_floor_inputs(as_of=None, horizon_days=30),
                        {},
                    ),
                )
                parallel_elapsed_ms = int((time.time() - query_start) * 1000)
                logger.info(
                    "quant_parallel_block_complete", elapsed_ms=parallel_elapsed_ms
                )

                from vestry.onboarding.baseline_resolver import (
                    FinancialBaselineResolver,
                )

                baseline_resolution = await FinancialBaselineResolver().resolve(
                    owner_user_id=getattr(repo, "_owner_user_id", None),
                    cash_flow=cash_flow,
                    tagged_cash_flow={
                        "Fixed Expenses": necessary_cash_flow,
                        "Daily Expenses": daily_cash_flow,
                        "Unexpected Expenses": unexpected_cash_flow,
                    },
                    as_of=None,
                )

                # Calculate avg_expense for net_worth calculation
                count = len(cash_flow)
                if count > 0:
                    avg_expense = sum(cf["expense"] for cf in cash_flow) / count
                else:
                    avg_expense = 0.0
                if baseline_resolution is not None:
                    avg_expense = float(baseline_resolution["monthly_expense"])

                # Now fetch net_worth with avg_expense for financial_structure calculation
                net_worth_start = time.time()
                net_worth = await repo.get_net_worth(avg_monthly_expense=avg_expense)
                logger.info(
                    "quant_subquery_complete",
                    query="net_worth",
                    elapsed_ms=int((time.time() - net_worth_start) * 1000),
                )

                query_elapsed_ms = int((time.time() - query_start) * 1000)
                total_elapsed_s = time.time() - sql_start
                logger.info(
                    "quant_sql_fetch_complete",
                    query_elapsed_ms=query_elapsed_ms,
                    total_elapsed_s=round(total_elapsed_s, 2),
                    net_worth=net_worth.get("total_assets", 0),
                    cash_flow_months=len(cash_flow),
                    expense_categories=len(expenses),
                    income_sources=len(incomes),
                )

                reporting_currency = (
                    str(net_worth.get("reporting_currency") or "").strip().upper()
                )
                if not reporting_currency:
                    raise RuntimeError("canonical ledger reporting currency is missing")
                if reporting_currency != analysis_scope.reporting_currency:
                    raise RuntimeError("analysis scope reporting currency changed")

                # Calculations
                if count > 0:
                    avg_income = sum(cf["income"] for cf in cash_flow) / count
                else:
                    avg_income = 0.0
                if baseline_resolution is not None:
                    avg_income = float(baseline_resolution["monthly_income"])

                avg_net = avg_income - avg_expense
                cash_flow_periods = [str(row.get("period") or "") for row in cash_flow]
                necessary_by_period = {
                    str(row.get("period") or ""): float(row.get("expense", 0.0) or 0.0)
                    for row in necessary_cash_flow
                }
                if cash_flow_periods:
                    necessary_monthly_expense = sum(
                        necessary_by_period.get(period, 0.0)
                        for period in cash_flow_periods
                    ) / len(cash_flow_periods)
                elif necessary_by_period:
                    necessary_monthly_expense = sum(necessary_by_period.values()) / len(
                        necessary_by_period
                    )
                else:
                    necessary_monthly_expense = 0.0
                if baseline_resolution is not None:
                    percentages = baseline_resolution["expense_tag_percentages"]
                    necessary_monthly_expense = (
                        avg_expense
                        * (
                            float(percentages["Fixed Expenses"])
                            + float(percentages["Daily Expenses"])
                        )
                        / 100
                    )

                target_months = resilience_floor_inputs.get("target_months")
                resilience_floor = None
                if target_months is not None:
                    target_months_float = float(target_months)
                    upcoming_30d = float(
                        resilience_floor_inputs.get(
                            "upcoming_deterministic_payments_30d", 0.0
                        )
                        or 0.0
                    )
                    debt_service_30d = float(
                        resilience_floor_inputs.get("minimum_debt_service_30d", 0.0)
                        or 0.0
                    )
                    floor_value = (
                        necessary_monthly_expense * target_months_float
                        + upcoming_30d
                        + debt_service_30d
                    )
                    resilience_floor = {
                        "value": round(floor_value, 2),
                        "currency": resilience_floor_inputs.get(
                            "currency", reporting_currency
                        ),
                        "necessary_monthly_expense": round(
                            necessary_monthly_expense, 2
                        ),
                        "target_months": target_months_float,
                        "upcoming_deterministic_payments_30d": round(upcoming_30d, 2),
                        "minimum_debt_service_30d": round(debt_service_30d, 2),
                        "horizon_days": int(
                            resilience_floor_inputs.get("horizon_days", 30) or 30
                        ),
                        "as_of": str(
                            resilience_floor_inputs.get(
                                "as_of",
                                ledger_business_date().isoformat(),
                            )
                        ),
                        "method": (
                            "necessary_monthly_expense * target_months "
                            "+ upcoming_deterministic_payments_30d "
                            "+ minimum_debt_service_30d"
                        ),
                    }

                burn_series = [max(-cf["net"], 0.0) for cf in cash_flow]
                if cash_flow_series:
                    burn_series = [float(x) for x in cash_flow_series]

                # Delegate to ScoringEngine for burn statistics (volatility, etc.)
                burn_stats = self.scoring_engine.calculate_burn_stats(burn_series)
                # Runway is the income-stable depletion rate: only positive
                # average net burn should deplete assets under the current
                # income assumption. Deficit-only burn_stats remain useful as
                # volatility context, but must not make a positive-net-flow
                # household look like it has finite income-stable runway.
                current_burn = abs(avg_net) if avg_net < 0 else 0.0

                # Extract liquid assets from net_worth (prioritizes financial_structure.liquid_assets)
                liquid_assets = self._extract_liquid_assets_from_net_worth(
                    net_worth, fallback_value=0.0
                )
                cash_for_runway = current_cash if current_cash > 0 else liquid_assets

                # Delegate to CashFlowEngine for runway projection
                runway_result = self.cashflow_engine.project_runway(
                    liquid_assets=cash_for_runway,
                    monthly_burn=current_burn,
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                )
                runway = {
                    "months": runway_result.months_until_zero,
                    "state": runway_result.base_scenario_state.value,
                    "horizon_months": runway_result.projection_horizon_months,
                    "status": runway_result.status,
                    "recommendation": runway_result.recommendation,
                    "monthly_burn": current_burn,  # Actual burn rate used for runway calc
                }
                # Delegate to CashFlowEngine for shock simulation
                shock_result = self.cashflow_engine.simulate_life_event(
                    event_type="income_shock",
                    liquid_assets=cash_for_runway,
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                    event_params={
                        "income_reduction_pct": shock_income_drop_pct,
                        "expense_increase_pct": shock_expense_increase_pct,
                    },
                )
                shock_case = {
                    "baseline_income": avg_income,
                    "baseline_expense": avg_expense,
                    "baseline_net": avg_net,
                    "shock_income": avg_income * (1 - shock_income_drop_pct),
                    "shock_expense": avg_expense * (1 + shock_expense_increase_pct),
                    "shock_net": shock_result.monthly_impact,
                    "shock_burn": abs(shock_result.monthly_impact)
                    if shock_result.monthly_impact < 0
                    else 0,
                    "income_drop_pct": shock_income_drop_pct,
                    "expense_increase_pct": shock_expense_increase_pct,
                    "recovery_months": shock_result.recovery_months,
                }

                rebalancing = calculate_rebalancing(
                    assets_breakdown=net_worth.get("assets_breakdown", []),
                    total_assets=net_worth.get("total_assets", 0.0),
                )

                # Delegate to CashFlowEngine for Monte Carlo simulation
                liquid_assets_for_mc = self._extract_liquid_assets_from_net_worth(
                    net_worth, fallback_value=0.0
                )
                mc_result = self.cashflow_engine.calculate_bankruptcy_probability(
                    liquid_assets=liquid_assets_for_mc,
                    monthly_income=avg_income,
                    monthly_expense=avg_expense,
                    num_simulations=1000,
                    months=60,
                )
                # Convert to MonteCarloResult format
                mc_success_rate = round(
                    (1 - mc_result.get("bankruptcy_probability", 0)) * 100, 1
                )
                monte_carlo = {
                    "iterations": mc_result.get("num_simulations", 1000),
                    "confidence_interval_95": (
                        mc_result.get("percentile_5", 0.0),
                        mc_result.get("percentile_95", 0.0),
                    ),
                    "median_outcome": mc_result.get("median_final_assets", 0.0),
                    "success_rate": mc_success_rate,
                    "simulated_paths": mc_result.get(
                        "yearly_paths", []
                    ),  # Yearly percentile paths for chart
                }

                duplicate_transactions = [
                    ExistingTransaction(
                        transaction_id=str(row["transaction_id"]),
                        account_id=str(row["account_id"]),
                        booked_on=row["booked_on"],
                        amount=Decimal(str(row["amount"])),
                        currency=str(row["currency"]),
                        description=str(row.get("description") or ""),
                        external_id=row.get("external_id"),
                        fingerprint=row.get("fingerprint"),
                        transaction_type=row.get("transaction_type"),
                    )
                    for row in duplicate_candidate_payload.get("transactions", [])
                ]
                duplicate_by_id = {
                    item.transaction_id: item for item in duplicate_transactions
                }
                all_duplicate_groups = detect_duplicate_review_groups(
                    duplicate_transactions
                )
                duplicate_groups = []
                for group in all_duplicate_groups:
                    current_members = [
                        duplicate_by_id[transaction_id]
                        for transaction_id in group.member_transaction_ids
                        if transaction_id in duplicate_by_id
                        and cash_flow_window.start_date
                        <= duplicate_by_id[transaction_id].booked_on
                        <= cash_flow_window.end_date
                    ]
                    if not current_members:
                        continue
                    representative = max(
                        current_members,
                        key=lambda item: (item.booked_on, item.transaction_id),
                    )
                    duplicate_groups.append(
                        {
                            "group_id": group.group_id,
                            "canonical_transaction_id": (
                                group.canonical_transaction_id
                            ),
                            "member_transaction_ids": list(
                                group.member_transaction_ids
                            ),
                            "strongest_match_kind": group.strongest_match_kind,
                            "confidence_tier": group.confidence_tier,
                            "confidence": group.confidence,
                            "disposition": group.disposition,
                            "representative_date": (
                                representative.booked_on.isoformat()
                            ),
                            "representative_description": (representative.description),
                            "representative_amount": float(representative.amount),
                            "currency": representative.currency,
                            "evidence_codes": [item.code for item in group.evidence],
                        }
                    )

                raw_duplicate_scan = dict(duplicate_candidate_payload.get("scan") or {})
                raw_duplicate_scan.update(
                    {
                        "group_count": len(duplicate_groups),
                        "high_confidence_group_count": sum(
                            item["confidence_tier"] == "high"
                            for item in duplicate_groups
                        ),
                        "review_only_group_count": sum(
                            item["confidence_tier"] == "review_only"
                            for item in duplicate_groups
                        ),
                    }
                )

                anomalies = {
                    "monthly_expense_spikes": detect_monthly_anomalies(cash_flow),
                    "duplicate_review_groups": duplicate_groups,
                }

                # 4. Historical Drawdown Analysis (New professional engine integration)
                # This provides the "What if 2020 happens again?" scenario data
                historical_drawdown = None
                try:
                    # Extract holdings and assets for risk engine
                    portfolio_holdings = (
                        self._extract_portfolio_holdings_from_net_worth(net_worth)
                    )
                    current_liquid_assets = self._extract_liquid_assets_from_net_worth(
                        net_worth, fallback_value=0.0
                    )
                    current_total_net_worth = float(net_worth.get("net_worth", 0))

                    if portfolio_holdings and current_total_net_worth > 0:
                        if background_historical_drawdown:
                            historical_drawdown = (
                                self._cached_historical_drawdown_or_schedule(
                                    portfolio_holdings=portfolio_holdings,
                                    current_net_worth=current_total_net_worth,
                                    current_liquid_assets=current_liquid_assets,
                                )
                            )
                        else:
                            historical_drawdown = (
                                await self._historical_drawdown_with_timeout(
                                    portfolio_holdings=portfolio_holdings,
                                    current_net_worth=current_total_net_worth,
                                    current_liquid_assets=current_liquid_assets,
                                )
                            )
                except Exception as e:
                    logger.warning("quant_deep_scan_drawdown_failed", error=str(e))

                account_activity_model: AccountActivitySeries | None = None
                aid = (account_id or "").strip()
                if aid:
                    try:
                        raw_act = await repo.get_account_activity_series(
                            aid,
                            max(7, min(365, int(account_activity_days))),
                        )
                        account_activity_model = AccountActivitySeries(
                            reporting_currency=raw_act["reporting_currency"],
                            account_id=raw_act["account_id"],
                            days=[
                                AccountActivityDayPoint(**pt) for pt in raw_act["days"]
                            ],
                            period_total_gross=raw_act["period_total_gross"],
                            today_vs_yesterday_delta=raw_act[
                                "today_vs_yesterday_delta"
                            ],
                            half_over_half_trend_pct=raw_act[
                                "half_over_half_trend_pct"
                            ],
                        )
                    except Exception as exc:
                        logger.warning(
                            "quant_account_activity_failed",
                            account_id=aid,
                            error=str(exc),
                        )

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
                    historical_drawdown=historical_drawdown,
                    account_activity=account_activity_model,
                    expense_overview_1m=expense_1m_raw,
                    expense_mtd_month=expense_mtd_raw,
                    income_overview_1m=income_1m_raw,
                    income_mtd_month=income_mtd_raw,
                    resilience_floor=resilience_floor,
                    baseline_resolution=baseline_resolution,
                    analysis_scope=analysis_scope.metadata(),
                    duplicate_scan=raw_duplicate_scan,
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
                    burn_stats={"mean": 0, "median": 0, "std": 0, "volatility": "N/A"},
                    runway={
                        "months": None,
                        "state": "unavailable",
                        "status": "error",
                        "recommendation": f"SQL failed: {e}",
                    },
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
                    anomalies={
                        "monthly_expense_spikes": [],
                        "duplicate_review_groups": [],
                    },
                    tx_count=-1,
                    net_worth=None,
                    rebalancing={"targets": [], "total_rebalance_amount": 0},
                    monte_carlo={
                        "iterations": 0,
                        "confidence_interval_95": (0.0, 0.0),
                        "median_outcome": 0.0,
                        "success_rate": 0.0,
                        "simulated_paths": [],
                    },
                    historical_drawdown=None,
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
            "Please ensure PostgreSQL ledger database is accessible."
        )

    async def simulate_spending_plan(
        self,
        expense_amount: float,
        expense_currency: str | None = None,
        fx_rate: float = 1.0,
        safety_margin_pct: float = 0.05,
        source: str = "sql",
    ) -> SpendingSimulationReport:
        """
        Simulate a specific spending plan with comprehensive risk assessment.

        Architecture (v2.0 - Clean Separation):
        - Data retrieval: analytics.get_financial_snapshot()
        - Calculations: CashFlowEngine.simulate_spending_with_risk()
        - This method: Coordination only

        Args:
            expense_amount: Amount of the expense
            expense_currency: Currency of the expense
            fx_rate: Exchange rate to reporting currency
            safety_margin_pct: Safety margin percentage
            source: Data source - "sql" (fast) or "api" (fallback, deprecated)

        Returns:
            SpendingSimulationReport with simulation result, metrics, and risk_assessment
        """
        total_start = time.time()
        reporting_currency = await detect_primary_currency()
        expense_currency = expense_currency or reporting_currency
        logger.info(
            "quant_simulate_spending_plan_start",
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
        )

        # =====================================================
        # Phase 1: Data Retrieval (via analytics layer)
        # =====================================================
        try:
            from vestry.agents.quant.analytics import get_financial_snapshot

            snapshot = await get_financial_snapshot(months=12)
            snapshot_reporting_currency = (
                str(
                    (snapshot.get("net_worth_data") or {}).get("reporting_currency")
                    or ""
                )
                .strip()
                .upper()
            )
            if not snapshot_reporting_currency:
                raise RuntimeError("canonical ledger reporting currency is missing")
            if snapshot_reporting_currency != reporting_currency:
                raise RuntimeError(
                    "financial snapshot reporting currency is inconsistent"
                )

            logger.debug(
                "quant_simulate_snapshot_complete",
                liquid_assets=snapshot.get("liquid_assets", 0),
                avg_expense=snapshot.get("avg_expense", 0),
            )
        except Exception as e:
            logger.error("quant_simulate_snapshot_failed", error=str(e))
            # Return minimal fallback report
            return SpendingSimulationReport(
                simulation=SimulationResult(
                    expense_original=expense_amount,
                    expense_currency=expense_currency,
                    reporting_currency=expense_currency,
                    fx_rate_used=fx_rate,
                    expense_reporting_amount=expense_amount * fx_rate,
                    expense_buffered_reporting_amount=expense_amount
                    * fx_rate
                    * (1 + safety_margin_pct),
                    safety_margin_pct=safety_margin_pct,
                    liquid_assets_pre=0,
                    liquid_assets_post=0,
                    emergency_coverage_pre_months=None,
                    emergency_coverage_post_months=None,
                    emergency_coverage_pre_state=RunwayState.UNAVAILABLE,
                    emergency_coverage_post_state=RunwayState.UNAVAILABLE,
                    net_burn_runway_pre_months=None,
                    net_burn_runway_post_months=None,
                    net_burn_runway_pre_state=RunwayState.UNAVAILABLE,
                    net_burn_runway_post_state=RunwayState.UNAVAILABLE,
                    status="Error",
                ),
                metrics={"error": str(e)},
                risk_assessment=None,
            )

        # =====================================================
        # Phase 2: Risk Assessment (via CashFlowEngine)
        # =====================================================
        risk_assessment = self.cashflow_engine.simulate_spending_with_risk(
            financial_snapshot=snapshot,
            expense_amount=expense_amount,
            expense_currency=expense_currency,
            fx_rate=fx_rate,
            safety_margin_pct=safety_margin_pct,
        )

        logger.info(
            "quant_simulate_risk_assessment_complete",
            status=risk_assessment.status,
            concentration_ratio=risk_assessment.concentration_ratio,
            recommendation=risk_assessment.recommendation,
            bull_factors_count=len(risk_assessment.bull_factors),
            bear_factors_count=len(risk_assessment.bear_factors),
        )

        # =====================================================
        # Phase 3: Build typed report
        # =====================================================
        sim_result = SimulationResult(
            expense_original=expense_amount,
            expense_currency=expense_currency,
            reporting_currency=snapshot.get("reporting_currency", expense_currency),
            fx_rate_used=fx_rate,
            expense_reporting_amount=expense_amount * fx_rate,
            expense_buffered_reporting_amount=risk_assessment.expense_amount,
            safety_margin_pct=safety_margin_pct,
            liquid_assets_pre=risk_assessment.liquid_assets_pre,
            liquid_assets_post=risk_assessment.liquid_assets_post,
            emergency_coverage_pre_months=(
                risk_assessment.emergency_coverage_pre_months
            ),
            emergency_coverage_post_months=(
                risk_assessment.emergency_coverage_post_months
            ),
            emergency_coverage_pre_state=(risk_assessment.emergency_coverage_pre_state),
            emergency_coverage_post_state=(
                risk_assessment.emergency_coverage_post_state
            ),
            net_burn_runway_pre_months=(risk_assessment.net_burn_runway_pre_months),
            net_burn_runway_post_months=(risk_assessment.net_burn_runway_post_months),
            net_burn_runway_pre_state=(risk_assessment.net_burn_runway_pre_state),
            net_burn_runway_post_state=(risk_assessment.net_burn_runway_post_state),
            recovery_months_to_restore_spend=(
                risk_assessment.recovery_months_to_restore_spend
            ),
            status=risk_assessment.status,
        )

        metrics = {
            "liquid_assets_breakdown": {
                "liquid_assets": snapshot.get("liquid_assets", 0),
                "breakdown": snapshot.get("net_worth_data", {}).get(
                    "assets_breakdown", []
                ),
            },
            "avg_monthly_income": snapshot.get("avg_income", 0),
            "avg_monthly_expense": snapshot.get("avg_expense", 0),
            "avg_monthly_net_flow": snapshot.get("avg_net", 0),
        }

        total_time = time.time() - total_start
        logger.info(
            "quant_simulate_spending_plan_complete",
            total_ms=int(total_time * 1000),
            status=sim_result.status,
            recommendation=risk_assessment.recommendation,
            emergency_coverage_pre_months=(sim_result.emergency_coverage_pre_months),
            emergency_coverage_post_months=(sim_result.emergency_coverage_post_months),
            concentration_ratio=risk_assessment.concentration_ratio,
            opportunity_cost_10yr=risk_assessment.opportunity_cost_10yr,
            liquidity_coverage_post=risk_assessment.liquidity_coverage_post,
            success_rate_impact=risk_assessment.success_rate_impact,
            bull_factors_count=len(risk_assessment.bull_factors),
            bear_factors_count=len(risk_assessment.bear_factors),
        )

        return SpendingSimulationReport(
            simulation=sim_result,
            metrics=metrics,
            risk_assessment=risk_assessment,
        )
