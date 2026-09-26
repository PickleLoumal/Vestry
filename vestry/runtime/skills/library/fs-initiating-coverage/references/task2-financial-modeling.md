# Financial modeling

Use sourced statements and notes as the historical baseline. Reconcile fiscal
periods, units, currency, instant-versus-duration facts, discontinued operations,
restatements, and diluted shares.

In `analysis_exec`:

1. normalize income statement, balance sheet, and cash-flow history;
2. derive operating drivers without overwriting reported facts;
3. define bear/base/bull assumptions for volume, price, margins, working capital,
   capital expenditure, taxes, financing, and shares;
4. project integrated statements and supporting schedules;
5. validate that cash, debt, retained earnings, depreciation, and the balance
   sheet reconcile;
6. emit key forecast observations with units, periods, currency, precision, and
   comparison scope.

A requested workbook is created through `$VESTRY_OUTPUTS_DIR` with raw inputs,
assumptions, schedules, statements, scenarios, and checks, then exposed through
`$VESTRY_RESULTS_PATH`. Missing inputs remain explicit assumptions or unavailable;
never use silent industry defaults.
