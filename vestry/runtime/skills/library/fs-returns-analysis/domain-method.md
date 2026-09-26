# Private-equity returns analysis method

## Scope and required inputs

Establish transaction date, entry and exit measurement dates, reporting
currency, acquisition perimeter, security and ownership structure, enterprise
and equity purchase price, net debt and debt-like items, fees, financing sources
and terms, rollover or co-invest, operating plan, capex and working capital,
taxes, interim distributions, exit assumptions, carry or other economics, and
the day-count convention. Inputs must identify whether they are reported deal
facts, financing commitments, user assumptions, or calculated outputs.

## Canonical domain definitions

- Sources and uses determine sponsor cash invested. Purchase equity value,
  transaction fees, refinanced debt, required cash, and financing proceeds are
  not interchangeable.
- Gross returns are before fund-level fees, carry, and investor-specific costs;
  net returns include only economics actually modeled and evidenced.
- MOIC measures total realized and residual value relative to invested capital;
  IRR incorporates the timing of every cash flow.
- Exit enterprise value, exit net debt, and exit equity value are separate.
- A value-creation bridge is an accounting decomposition whose components
  reconcile exactly to total equity value creation under a stated ordering.

## Ordered analysis workflow

1. Reconcile entry enterprise value to purchase equity value and build complete
   transaction sources and uses, including rollover, fees, refinancing, and
   minimum cash.
2. Build the financing schedule by tranche: beginning balance, cash interest,
   PIK, mandatory amortization, optional sweep, draws, repayments, fees, and
   ending balance.
3. Project revenue, EBITDA, taxes, capex, working capital, and cash available
   for debt service under the operating case.
4. Construct the exact dated sponsor or investor equity cash-flow schedule,
   including initial contributions, follow-ons, dividends, recap proceeds, and
   exit proceeds.
5. Calculate exit enterprise value from the matching operating metric, bridge
   to exit equity value, and allocate proceeds under the actual ownership and
   security waterfall.
6. Calculate gross and supportable net MOIC and IRR, then reconcile a value-
   creation bridge.
7. Run coherent operating scenarios and two-way sensitivities across the
   drivers the user needs tested.
8. Interpret downside, liquidity, covenant, refinancing, and timing risks and
   identify missing deal terms.

## Formulas and decision rules

- `Entry purchase equity value = entry EV - entry net debt - other senior
  claims + evidenced non-operating assets`.
- `Sponsor equity invested = transaction uses attributable to sponsor - debt
  and other non-sponsor financing - rollover/co-invest credited to others`,
  following the stated sources-and-uses convention.
- `Ending debt = beginning debt + draws + PIK - mandatory amortization - cash
  sweep - other repayments` by tranche.
- `Exit EV = exit metric * exit multiple`; `exit equity value = exit EV - exit
  net debt - other senior claims + non-operating assets`.
- `Gross MOIC = total gross positive sponsor proceeds / total gross sponsor
  contributions` under the stated treatment of recycled or follow-on capital.
- IRR solves `sum(CF_i / (1+r)^year_fraction_i) = 0`; use exact dates for
  irregular cash flows and disclose multiple-root or non-convergent cases.
- A simple annualized return `(exit proceeds / entry equity)^(1/years)-1` is
  valid only when there are exactly two cash flows.
- Value-creation components for operating growth, multiple change, debt paydown,
  distributions, dilution, and fees must follow a disclosed sequential order
  and sum exactly to equity value creation; path dependence is disclosed.

## Validation and reconciliation

Sources equal uses at close. Entry EV bridges to purchase equity and sponsor
cash. Debt balances, interest, PIK, amortization, cash sweep, and exit net debt
tie by period and tranche. Operating cash flow reconciles to debt paydown and
distributions. The exit metric period matches the exit multiple. Ownership and
waterfall allocations sum to total proceeds. MOIC components and dated IRR use
the same cash-flow schedule. Gross-to-net differences reconcile to modeled
fees, carry, taxes, or other deductions. Every scenario and sensitivity center
reproduces the base case.

## Scenario interpretation and limitations

Stress entry price, growth, margins, capex, working capital, leverage, interest,
refinancing, cash sweep, exit multiple, hold period, interim distributions, and
downside liquidity together where economically linked. Do not substitute generic
fees, tax elections, leverage, amortization, or exit assumptions for missing
terms. Negative EBITDA, covenant breach, minimum-cash constraints, debt balances
below zero, preferred waterfalls, partial exits, recapitalizations, and multiple
IRR roots require explicit handling. Returns are scenario outputs, not promised
performance or probabilities unless a probability basis is supplied.

## Evidence-bearing output requirements

Return input classification, sources and uses, entry and exit bridges, operating
and debt schedules, exact dated equity cash flows, gross and net returns,
reconciled value-creation waterfall, scenarios, sensitivities, downside cases,
and missing terms. Every cash flow, multiple, MOIC, IRR, and attribution amount
retains date, unit, currency, formula, and source/assumption status. A workbook
artifact must preserve formulas and checks and must not overwrite a supplied
model.
