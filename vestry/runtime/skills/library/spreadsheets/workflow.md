# Spreadsheet workflow

## Inspect and answer

Determine whether the user wants a read-only answer, a new workbook or a scoped
edit. Preserve their template, locale, units, fiscal calendar and requested
output. Inspect sheet names, dimensions and relevant ranges first; examine the
formulas, headers, dates, source notes and denominators behind each requested
result. Search operates only inside its explicit range. Continue through relevant
ranges/sheets; never claim whole-file coverage from a sample or search snippet.

`spreadsheet_read` returns original formula text and the last saved value
separately. A missing cache is unknown, not zero; a cache can be stale. For a
read-only answer, report this limitation instead of silently recalculating.
Use canonical cell evidence in the answer, retaining sheet/address and units.
For visual meaning (charts, merged headers, conditional formatting), render a
scratch copy to PDF and render its pages with `pdftoppm` and inspect the PNGs with `view_image`; disclose that Calc may
recalculate while rendering and do not substitute its output for the source's
saved values. Do not create an edited workbook as a read-only answer.

For CSV/TSV, use the attachment's canonical table metadata and all supplied
PyArrow ReadOptions, ParseOptions and ConvertOptions before converting to pandas.
Do not guess delimiters, headers or preamble rows. These formats have no formulas,
styles or multiple sheets. Normalize legacy XLS/ODS to a separate XLSX with
LibreOffice only when needed; record the conversion and feature limitations.

## Plan the workbook

Keep source inputs, assumptions, calculations, outputs and checks identifiable.
These are roles, not mandatory tabs: a compact task may need only one or two
sheets. Separate tabs for distinct datasets, refresh/review needs or complex
builds. Do not add redundant dashboards, sources-only tabs, scaffolding or unused
controls. Large models flow from Inputs/Assumptions through Builds to Outputs;
Checks validate results and must not feed business calculations.

Keep original records intact. Record source identity, extraction date, period,
units, exclusions and necessary source links once beside the input area; add
row-level provenance where required. Clearly mark estimates and assumptions.
Do not fabricate data, source citations, clinical thresholds or accounting plugs.
Vestry ledger observations remain linked to VQL result IDs/evidence, with their
scope and currencies. Reuse returned results instead of querying them again.

## Create or edit

Choose OpenPyXL for targeted edits to supported existing workbooks; XlsxWriter
for new files needing charts/tables/sparklines. Inspect ZIP parts and the existing
features before round-tripping a template. OpenPyXL/Calc can lose or transform
unsupported shapes, pivots, slicers, external links, macros or advanced formulas.
If preservation cannot be established, explain the specific feature and produce
a separate supported workbook only when within the user's requested scope.
Never silently flatten formulas or discard unsupported content.

Use typed numbers and dates. Keep input assumptions editable and calculations as
formulas referencing those inputs. Write formulas with English function names and
commas, regardless of display locale; quote sheet names and use absolute/mixed
references intentionally. Prefer simple, bounded SUMIFS/COUNTIFS/IF/INDEX/MATCH
and readable intermediate calculations over giant formulas or modern functions
whose Calc/Excel compatibility is unverified. Do not use IFERROR(...,0) to hide
bad references, missing inputs or invalid denominators. Avoid whole-column array
work, accidental circular references and volatile formulas. A requested iterative
model needs documented settings, convergence checks and a reproducibility caveat.

For scenarios use one editable selector, one active-assumption mapping and one
shared calculation build. Link the selected case visibly on output/build areas.
Changing the selector must actually change the outputs. Static comparison cases
must be labeled snapshots; do not present pasted case results as live formulas.
Use validation lists, meaningful named ranges and dynamic conditional formatting.
Native What-If data tables are not supported by this integration: for requested
sensitivities use clearly labeled recalculated scenario results, verify base and
non-base cases, and disclose the difference. Do not duplicate the business model
into an independent sensitivity grid.

Charts must reference the workbook's actual data, retain meaningful units, legends,
periods and comparison basis, and update when relevant inputs change. Prefer a
simple trend/comparison chart when it helps. Chart-specific support and preserved
features require export/reopen checks; do not use a screenshot as an editable chart.

## Validate and deliver

1. Save a new working file. Recalculate with LibreOffice into a different directory.
   Open that output both with `data_only=False` and `data_only=True`; retain formulas,
   inspect caches and scan relevant ranges for Excel error cells. File export alone
   and workbook calcMode flags do not prove recalculation.
2. Check totals, bridges, signs, date ranges, currency/scale, missing data and source
   controls. Test representative normal, empty/zero and invalid-denominator cases.
   For a live model, change an input in a scratch copy, recalculate and confirm the
   intended dependent output changes; restore the intended delivery scenario.
3. Set useful print areas, page orientation/scale and repeat headers as appropriate.
   Render the final workbook to PDF and register that preview. Inspect every affected
   sheet/region via actual PDF page images. Fix clipped text, ambiguous labels,
   empty pages, excessive whitespace and charts before delivery. A PDF's existence
   or extracted text does not constitute visual review. Mention unavailable fonts.
4. Reopen the final XLSX and verify formulas, number formats, validations, names,
   table/chart counts and intended editable controls. Check unchanged ranges/features
   for narrow edits. Leave original attachments unchanged.
5. Place the final editable XLSX under `$VESTRY_OUTPUTS_DIR` and register it through
   `VESTRY_RESULTS_PATH` or analysis artifacts. Register PDF only as a useful preview.
   Use Vestry artifact references in the answer, not Codex sandbox links/directives.
   Summarize content, important assumptions and concrete verification limits.
