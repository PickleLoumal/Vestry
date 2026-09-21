---
name: data-sec-edgar
display_name: SEC filing research
version: "2"
priority: 44
description: "Research SEC filings and issuer financial disclosures through cited public sources."
when_to_use: "Use for 10-K, 10-Q, 8-K, proxy, insider filing, or US issuer disclosure questions."
allowed_tools:
  - web_search
  - analysis_exec
  - analysis_write
---

# SEC filing research

## Required domain resources

Read `domain-method.md` in full before performing any filing research or
calculation. Use `reference/form-types.md` to select the owning filing family,
`reference/objects.md` to preserve the filing and fact identity, and
`reference/workflows.md` for filing-event, peer, insider, ownership, or offering
analysis. `README.md` summarizes the skill boundary and is optional background.

Use `web_search` to find the exact filing on SEC.gov or the issuer investor
relations site. Record issuer, form type, filing/accession date, reporting period,
and source URL before analyzing it. Prefer filed statements and notes over
aggregators. Distinguish reported facts from management guidance and analyst
interpretation.

Use `analysis_exec` only after the required filing values have current evidence
refs. It may calculate period changes, margins, ratios, reconciliations, or tables;
it may not download filings or query EDGAR directly. Cite every filing-derived
claim and identify missing periods or incomparable accounting scopes.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. read each
input with `$VESTRY_DATA_DIR`; publish answerable results with
`$VESTRY_RESULTS_PATH` including unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for intentional cross-scope work. The runtime
binds the complete inherited data manifest and execution receipt explicitly. Continue a running
execution with `analysis_write`.

If a required observation is unavailable, say so and narrow the conclusion.
Never substitute an uncited value, a stale profile claim, or a model estimate.
