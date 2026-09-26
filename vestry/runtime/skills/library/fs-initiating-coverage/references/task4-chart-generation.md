# Chart generation

Create only charts that materially support the thesis, forecast, valuation, or
risk discussion. Typical useful charts include:

- aligned canonical share-price performance;
- revenue, growth, margins, free cash flow, and return on capital;
- segment mix and operating drivers;
- balance-sheet, debt maturity, or liquidity trends;
- forecast bridge and bear/base/bull outcomes;
- peer growth-versus-margin and valuation comparisons;
- DCF or multiple sensitivity.

Use `market_quote_history` for public price series, `web_search` for cited
company observations, and `analysis_exec` with installed Python plotting
libraries for transformations and files. Pass only current-turn evidence inputs, read
selected JSON from `$VESTRY_DATA_DIR`, create output paths through
`$VESTRY_OUTPUTS_DIR`, and expose them with `$VESTRY_RESULTS_PATH`.

Every chart must state metric, period, unit/currency, source basis, and scenario
status. Align dates and definitions. Do not require a fixed chart count, install
packages, download data from Python, or create decorative charts that add no
decision information.
