"""
Valuation Engine: Professional debt analysis and financial calculations.

Replaces simple ratio calculations with:
- DSCR (Debt Service Coverage Ratio)
- Complete amortization schedules
- NPV/IRR comparisons for prepayment decisions
"""

from __future__ import annotations

import math

import numpy_financial as npf

from vestry.agents.quant.engines.models import DebtProfile

# mortgage library uses different import pattern
try:
    from mortgage import Loan
except ImportError:
    Loan = None


class ValuationEngine:
    """Professional valuation engine using numpy-financial and mortgage libraries."""

    def __init__(self):
        """Initialize valuation engine."""
        self._has_mortgage = Loan is not None

    def calculate_dscr(
        self, monthly_income: float, monthly_debt_service: float
    ) -> float:
        """
        Calculate Debt Service Coverage Ratio (DSCR).

        DSCR = Income / Debt Service
        - DSCR > 2.0: Excellent
        - DSCR 1.5-2.0: Good
        - DSCR 1.0-1.5: Marginal
        - DSCR < 1.0: Dangerous (cannot cover debt)

        Args:
            monthly_income: Monthly income
            monthly_debt_service: Total monthly debt payments

        Returns:
            DSCR ratio (infinity if no debt)
        """
        if monthly_debt_service <= 0:
            return float("inf")
        return monthly_income / monthly_debt_service

    def calculate_mortgage_schedule(
        self, principal: float, annual_rate: float, term_years: int
    ) -> list[dict[str, float]]:
        """
        Generate complete amortization schedule.

        Uses mortgage library if available, otherwise uses numpy-financial.

        Args:
            principal: Loan principal amount
            annual_rate: Annual interest rate (as percentage, e.g., 3.5 for 3.5%)
            term_years: Loan term in years

        Returns:
            List of monthly payment records with principal, interest, balance
        """
        if not self._has_mortgage:
            # Fallback: Calculate using numpy-financial
            return self._calculate_schedule_npf(principal, annual_rate, term_years)

        try:
            loan = Loan(principal=principal, interest=annual_rate / 100, term=term_years)

            # mortgage library's schedule() returns a generator of named tuples
            # Each item has: number, payment, interest, principal, total_interest, balance
            result = []
            for idx, item in enumerate(loan.schedule()):
                result.append(
                    {
                        "month": idx + 1,
                        "principal": float(item.principal),
                        "interest": float(item.interest),
                        "balance": float(item.balance),
                        "total_payment": float(item.payment),
                    }
                )
            return result
        except Exception:
            # Fallback on error
            return self._calculate_schedule_npf(principal, annual_rate, term_years)

    def _calculate_schedule_npf(
        self, principal: float, annual_rate: float, term_years: int
    ) -> list[dict[str, float]]:
        """
        Calculate amortization schedule using numpy-financial.

        Fallback when mortgage library is unavailable.
        """
        monthly_rate = annual_rate / 100 / 12
        n_payments = term_years * 12

        # Calculate monthly payment using npf.pmt
        monthly_payment = -npf.pmt(monthly_rate, n_payments, principal)

        result = []
        balance = principal

        for month in range(1, n_payments + 1):
            interest = balance * monthly_rate
            principal_payment = monthly_payment - interest
            balance = balance - principal_payment

            result.append(
                {
                    "month": month,
                    "principal": round(principal_payment, 2),
                    "interest": round(interest, 2),
                    "balance": round(max(0, balance), 2),
                    "total_payment": round(monthly_payment, 2),
                }
            )

        return result

    def calculate_comprehensive_debt_score(
        self,
        mortgage_principal: float,
        mortgage_rate: float,  # Annual rate as percentage
        mortgage_term_years: int,
        other_debt_monthly: float,
        monthly_income: float,
    ) -> DebtProfile:
        """
        Calculate comprehensive debt quality score using DSCR and amortization.

        Replaces simple ratio: (mortgage_debt / total_liabilities * 100)

        Args:
            mortgage_principal: Mortgage principal amount
            mortgage_rate: Annual mortgage rate (percentage)
            mortgage_term_years: Mortgage term in years
            other_debt_monthly: Other monthly debt payments
            monthly_income: Monthly income

        Returns:
            DebtProfile with DSCR, quality score, and amortization schedule
        """
        # 1. Calculate exact monthly mortgage payment using numpy-financial
        monthly_rate = mortgage_rate / 100 / 12
        n_payments = mortgage_term_years * 12
        monthly_mortgage = -npf.pmt(monthly_rate, n_payments, mortgage_principal)

        # 2. Calculate DSCR
        total_debt_service = monthly_mortgage + other_debt_monthly
        dscr = self.calculate_dscr(monthly_income, total_debt_service)

        # 3. Calculate quality score based on DSCR (regulatory standards)
        # DSCR > 2.0 = Excellent (100)
        # DSCR 1.5-2.0 = Good (80-100)
        # DSCR 1.0-1.5 = Marginal (50-80)
        # DSCR < 1.0 = Dangerous (0-50)
        if dscr >= 2.0:
            quality_score = 100.0
        elif dscr >= 1.5:
            quality_score = 80.0 + (dscr - 1.5) * 40.0  # Linear interpolation
        elif dscr >= 1.0:
            quality_score = 50.0 + (dscr - 1.0) * 60.0
        else:
            quality_score = max(0.0, dscr * 50.0)

        # 4. Generate amortization schedule
        amortization_schedule = self.calculate_mortgage_schedule(
            mortgage_principal, mortgage_rate, mortgage_term_years
        )

        return DebtProfile(
            monthly_mortgage_payment=float(monthly_mortgage),
            total_debt_service=float(total_debt_service),
            dscr=float(dscr),
            quality_score=round(quality_score, 2),
            amortization_schedule=amortization_schedule,
        )

    def compare_prepay_vs_invest(
        self,
        prepay_amount: float,
        mortgage_rate: float,  # Annual rate as percentage
        expected_return: float,  # Expected investment return (annual, as decimal)
        years: int,
        remaining_principal: float | None = None,
        remaining_term_years: int | None = None,
    ) -> dict[str, float | str]:
        """
        Compare prepaying mortgage vs investing using proper NPV/IRR analysis.

        Uses numpy-financial for professional-grade calculations.

        Args:
            prepay_amount: Amount to prepay or invest
            mortgage_rate: Mortgage interest rate (annual, percentage)
            expected_return: Expected investment return (annual, as decimal, e.g., 0.07 for 7%)
            years: Time horizon in years
            remaining_principal: Optional remaining mortgage principal
            remaining_term_years: Optional remaining mortgage term

        Returns:
            Dictionary with NPV comparison and recommendation
        """
        if not math.isfinite(prepay_amount) or prepay_amount <= 0:
            raise ValueError("prepay_amount must be a positive finite number")
        if not math.isfinite(mortgage_rate) or mortgage_rate < 0:
            raise ValueError("mortgage_rate must be a non-negative finite number")
        if not math.isfinite(expected_return) or expected_return <= -1:
            raise ValueError("expected_return must be finite and greater than -1")
        if years < 1:
            raise ValueError("years must be at least 1")

        # === OPTION A: PREPAY MORTGAGE ===
        # Calculate NPV of interest savings from prepayment
        # Interest savings is a stream of reduced interest payments

        monthly_mortgage_rate = mortgage_rate / 100 / 12
        discount_rate = expected_return / 12  # Monthly discount rate

        if remaining_principal is not None and remaining_term_years is not None:
            if remaining_principal <= 0 or remaining_term_years < 1:
                raise ValueError("remaining mortgage inputs must be positive")
            if prepay_amount > remaining_principal:
                raise ValueError("prepay_amount cannot exceed remaining_principal")
            # Detailed calculation with actual amortization impact
            # Calculate monthly payment reduction from prepayment
            remaining_months = remaining_term_years * 12
            original_payment = -npf.pmt(
                monthly_mortgage_rate, remaining_months, remaining_principal
            )
            new_principal = remaining_principal - prepay_amount
            new_payment = -npf.pmt(
                monthly_mortgage_rate,
                remaining_months,
                new_principal,
            )
            monthly_savings = original_payment - new_payment

            horizon_months = years * 12
            payment_months = min(horizon_months, remaining_months)
            prepay_cashflows = [-prepay_amount] + [0.0] * horizon_months
            for month in range(1, payment_months + 1):
                prepay_cashflows[month] = monthly_savings

            if horizon_months < remaining_months:
                def _remaining_balance(
                    principal: float,
                    payment: float,
                    elapsed_months: int,
                ) -> float:
                    if monthly_mortgage_rate == 0:
                        return max(0.0, principal - payment * elapsed_months)
                    growth = (1 + monthly_mortgage_rate) ** elapsed_months
                    balance = principal * growth - payment * (
                        (growth - 1) / monthly_mortgage_rate
                    )
                    return max(0.0, balance)

                terminal_principal_benefit = _remaining_balance(
                    remaining_principal,
                    original_payment,
                    horizon_months,
                ) - _remaining_balance(
                    new_principal,
                    new_payment,
                    horizon_months,
                )
                prepay_cashflows[-1] += terminal_principal_benefit
            prepay_npv = float(npf.npv(discount_rate, prepay_cashflows))
            prepay_irr = float(npf.irr(prepay_cashflows)) * 12  # Annualized
        else:
            # Simplified: interest saved is approximately prepay_amount * rate * time
            # But calculate as stream of monthly interest savings
            monthly_interest_saved = prepay_amount * monthly_mortgage_rate
            prepay_cashflows = [-prepay_amount] + [monthly_interest_saved] * (
                years * 12
            )
            prepay_cashflows[-1] += prepay_amount
            prepay_npv = float(npf.npv(discount_rate, prepay_cashflows))
            prepay_irr = float(npf.irr(prepay_cashflows)) * 12

        # === OPTION B: INVEST ===
        # Calculate NPV of investment returns
        monthly_return = (1 + expected_return) ** (1 / 12) - 1
        investment_value = prepay_amount * ((1 + monthly_return) ** (years * 12))

        # Cash flows from investing: negative initial, positive final value
        invest_cashflows = [-prepay_amount] + [0.0] * (years * 12 - 1) + [investment_value]
        invest_npv = float(npf.npv(discount_rate, invest_cashflows))
        invest_irr = expected_return  # By definition

        # === COMPARISON ===
        recommendation = "invest" if invest_npv > prepay_npv else "prepay"
        net_benefit_invest_over_prepay = invest_npv - prepay_npv
        if not all(
            math.isfinite(value)
            for value in (
                prepay_npv,
                invest_npv,
                prepay_irr,
                invest_irr,
                net_benefit_invest_over_prepay,
                investment_value,
            )
        ):
            raise ArithmeticError("valuation engine produced a non-finite result")

        return {
            "prepay_npv": round(prepay_npv, 2),
            "invest_npv": round(invest_npv, 2),
            "prepay_irr_percent": round(prepay_irr * 100, 2),
            "invest_irr_percent": round(invest_irr * 100, 2),
            "recommendation": recommendation,
            "net_benefit_invest_over_prepay": round(
                net_benefit_invest_over_prepay, 2
            ),
            "investment_final_value": round(investment_value, 2),
            "calculation_method": "npv_monthly_cash_flow",
            "assumption_source": "explicit",
        }
