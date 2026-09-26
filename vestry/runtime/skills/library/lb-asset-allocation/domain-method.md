# Asset allocation domain method

## Scope and required inputs

- Define investor objective, horizon, base currency, liquidity needs, required
  return, risk tolerance, drawdown capacity, liabilities, account/tax context,
  investable universe, current holdings, and policy constraints.
- Require user-authorized positions and cash plus synchronized total-return and
  FX histories for every included asset. Estimated-return models, benchmark
  weights, views, and macro scenarios are explicit inputs.
- Record rebalancing costs, turnover limits, minimum/maximum weights, shorting or
  leverage rules, lot sizes, illiquidity, and excluded assets.
- If current holdings, liabilities, or constraints are incomplete, provide a
  framework comparison or illustration rather than a personalized allocation.

## Canonical domain definitions

- Strategic allocation is the long-run policy mix. Tactical tilts are
  time-bounded deviations. Current holdings, target weights, and implementable
  trades are distinct states.
- Expected return, volatility, covariance, and correlation are model estimates
  for a stated horizon and currency basis.
- MPT chooses weights under expected-return and covariance assumptions.
  Black-Litterman combines equilibrium returns with explicit views and
  confidence. Risk parity targets risk contributions. All-weather analysis maps
  exposures across growth/inflation regimes.
- Diversification means reducing dependence on common risk drivers, not merely
  owning many securities.
- Nominal, real, hedged, and unhedged returns are separate. Portfolio risk must
  use the same basis as expected return.

## Ordered analysis workflow

1. Reconcile holdings, cash, liabilities, objectives, horizon, currency, and
   implementability constraints.
2. Define asset buckets and exposures, including look-through, duration, credit,
   geography, FX, inflation sensitivity, and liquidity where supported.
3. Align total-return histories and estimate returns, volatility, covariance,
   drawdowns, and stability under more than one reasonable window.
4. Establish a current-policy baseline, concentration, risk contributions, and
   scenario exposures.
5. Apply only the frameworks relevant to the user's objective: minimum
   variance/tangency or constrained MPT, Black-Litterman with supplied views,
   covariance-based risk parity, and/or regime-balanced all-weather exposure.
6. Compare candidate allocations on expected return, volatility, drawdown,
   risk contribution, concentration, liquidity, turnover, costs, taxes, and
   scenario outcomes.
7. Select a conditional policy range and rebalancing logic; keep trade execution
   outside the analysis.

## Formulas and decision rules

- Portfolio expected return = w'mu. Portfolio variance = w'Σw; volatility is
  its square root.
- Sharpe ratio = (portfolio expected return - matched risk-free rate) /
  portfolio volatility.
- Marginal contribution to volatility = (Σw)_i / portfolio volatility.
  Component contribution = w_i(Σw)_i / portfolio volatility; contributions
  reconcile to total volatility.
- Minimum-variance and tangency solutions require a positive-semidefinite
  covariance estimate and explicit constraints. Numerical optimum does not
  imply economic certainty.
- Simplified inverse-volatility weights are proportional to 1/sigma_i, but are
  not full risk parity when correlations are nonzero. Full risk parity equalizes
  declared risk budgets using the covariance matrix.
- Black-Litterman posterior mean follows the stated equilibrium prior,
  view matrix, view returns, prior uncertainty, and view-error covariance. Show
  all views and confidence; absent views means no Black-Litterman tilt.
- Rebalancing drift = current weight - target weight. Rebalance bands must
  reflect user policy, costs, taxes, and risk—not a universal threshold.
- Regime-balanced allocation is evaluated through factor sensitivities across
  growth up/down and inflation up/down; fixed historical weights are examples,
  not canonical targets.

## Validation and reconciliation

- Tie current values and weights to one valuation timestamp and base currency;
  weights and allocation subtotals must reconcile to documented coverage.
- Align return dates, calendars, dividends, FX, missing observations, and asset
  inception. Avoid survivorship and look-ahead bias.
- Check covariance symmetry, scale, condition, and positive semidefiniteness.
  Document any estimator or regularization rather than silently repairing it.
- Recalculate return, variance, risk contributions, and constraints for every
  candidate; verify weights, gross exposure, and budgets sum correctly.
- Compare results across estimation windows and perturb expected returns.
  Flag unstable weights and corner solutions.
- Include fees, spreads, taxes, minimum lots, illiquid holdings, and cash needs
  in implementability; otherwise label the result unconstrained.

## Scenario interpretation and limitations

- Historical means and covariances are noisy and regime-dependent. MPT is
  especially sensitive to expected returns; risk parity remains sensitive to
  covariance and leverage.
- Black-Litterman output reflects view selection and confidence; it does not
  make subjective views objective.
- All-weather labels simplify complex factor exposures. Bonds, equities,
  commodities, inflation-linked assets, and cash may behave differently from
  historical quadrants under valuation or policy shocks.
- Stress scenarios should include correlated drawdowns, FX, rate, inflation,
  credit, liquidity, and rebalancing friction. Scenario loss is conditional,
  not a probability unless calibrated.
- Allocation analysis cannot guarantee return, drawdown, liquidity, or tax
  outcomes and does not authorize orders.

## Evidence-bearing output requirements

- State investor scope, accounts, objective, horizon, base currency, constraints,
  history window, return basis, benchmark, and coverage.
- Show current allocation and risk contributions, estimation assumptions, and
  candidate weights for every applied framework.
- For each candidate provide expected return/volatility, concentration,
  drawdown or stress results, liquidity, turnover, costs/tax assumptions, and
  before/after risk contributions.
- Separate verified holdings and market observations from user views,
  equilibrium assumptions, model estimates, and judgment.
- Explain why a framework fits, why others were omitted, result sensitivity,
  and invalidation conditions. Any implementation roadmap remains conditional
  and separate from a write or trade workflow.
