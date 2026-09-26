# Three-statement modeling method

## Scope and required inputs

Define the entity, consolidation perimeter, fiscal calendar, historical and
forecast periods, reporting currency and scale, model purpose, scenario set,
and whether an existing template must be preserved. Required source inputs are
the income statement, balance sheet, cash-flow statement, accounting notes,
share basis, debt terms and maturities, tax disclosures, segment data, and any
explicit management or user assumptions. Capture each observation's period,
unit, currency, sign, reported or adjusted status, and instant or duration
semantics.

For an existing workbook, first inventory sheets, named ranges, actual versus
forecast columns, input cells, formulas, cross-sheet links, hidden content, and
calculation dependencies. Read `references/sec-filings.md` when public filings
provide historicals, `references/formulas.md` for schedule linkages, and
`references/formatting.md` before authoring a workbook artifact.

## Canonical domain definitions

- Historical reported observations, external benchmarks, user assumptions,
  formulas, and model outputs are separate layers.
- The income statement measures performance over a duration; the balance sheet
  is an instant; the cash-flow statement explains the change between cash
  instants.
- Supporting schedules own their balances: working capital owns AR, inventory,
  and AP; fixed assets own PP&E and depreciation; debt owns borrowings,
  repayments, and interest; equity owns retained earnings, issuances, buybacks,
  and dividends.
- A projection cell is a formula driven by a cited historical observation or an
  explicit assumption. It is not a hard-coded calculated result.
- Scenario selection changes assumption drivers while preserving one statement
  and schedule architecture.

## Ordered analysis workflow

1. Map the source or template architecture and lock the period, unit, sign, and
   account-mapping conventions.
2. Normalize historical statements and reconcile them before forecasting.
3. Derive operating drivers such as price, volume, mix, margins, working-capital
   days, capital intensity, tax basis, financing, and share changes.
4. Define scenario assumptions with a single selected-driver layer; do not
   scatter scenario logic through downstream formulas.
5. Project revenue and the income statement, then working capital, fixed assets,
   debt and interest, taxes, equity, and other required schedules.
6. Build the cash-flow statement from the projected schedules, calculate ending
   cash, and link that cash into the balance sheet.
7. Complete the balance sheet and run every cross-statement and roll-forward
   check for every period and scenario.
8. Publish model outputs only after the historical baseline, selected drivers,
   schedules, statements, and checks agree.

## Formulas and decision rules

- `Gross profit = net revenue - cost of revenue`.
- `EBITDA = EBIT + D&A`; use the issuer's definition when presenting an
  adjusted EBITDA measure.
- `NOPAT = EBIT - cash taxes attributable to EBIT` under the stated tax method.
- `NWC = operating current assets - operating current liabilities`; define
  included accounts before using changes in cash flow.
- `DSO = average AR / revenue * days`, `DIO = average inventory / COGS * days`,
  and `DPO = average AP / purchases or COGS * days`, with one stated convention.
- `Ending net PP&E = beginning net PP&E + capex - depreciation - disposals +/-
  other evidenced movements`.
- `Ending debt = beginning debt + borrowings + PIK - repayments +/- other
  evidenced movements`; interest uses the chosen beginning, average, or
  iterative balance convention.
- `Ending retained earnings = beginning retained earnings + net income -
  dividends +/- direct retained-earnings adjustments`. Keep stock compensation
  in the appropriate equity account and do not double count it.
- `CFO + CFI + CFF + FX/other cash effects = change in cash` under the issuer's
  cash-flow presentation.
- Current tax law, NOL limits, covenant thresholds, and rates require current
  evidence or user assumptions; no static example is authoritative.

## Validation and reconciliation

For every period and scenario test:

- `assets - liabilities - equity = 0`;
- cash-flow ending cash equals balance-sheet cash and beginning cash equals the
  prior ending balance;
- net income, D&A, capex, working-capital changes, debt activity, dividends, and
  equity issuance tie to their owning statement or schedule;
- every roll-forward satisfies `beginning + additions - reductions +/- other =
  ending`;
- historical subtotals reconcile to filed statements and forecast formulas are
  consistent across periods;
- units, currency, signs, fiscal dates, diluted shares, and reported/adjusted
  definitions remain consistent;
- no broken reference, formula error, unexplained plug, pasted-over formula, or
  unintended circular dependency remains.

Quantify each failed check by period and trace it to the first divergent
schedule rather than balancing the model with an unexplained plug.

## Scenario interpretation and limitations

Bear, base, and bull are coherent driver sets, not mechanical percentage shifts.
Test revenue, margin, working capital, capex, financing, tax, and share effects
together. Expected directional hierarchies are diagnostics, not proof: a
financing or tax interaction can legitimately invert one output and must be
explained. Handle negative revenue bases, losses, net cash, exhausted borrowing
capacity, zero or negative growth, covenant breaches, acquisitions, disposals,
and circular interest explicitly. Missing source inputs remain assumptions or
unavailable fields; they are never filled with generic industry defaults.

## Evidence-bearing output requirements

Deliver the historical baseline, assumptions, driver schedules, three
statements, scenarios, and a check summary. Every output must retain period,
unit, currency, precision, and reported/assumed/derived status. A workbook must
preserve the source template where applicable, contain live formulas for
projections and linkages, identify source observations and assumptions, and
show checks beside the model. The narrative must state the principal drivers,
failed or waived reconciliations, sensitivities, and evidence gaps rather than
presenting a balanced-looking model without its audit trail.
