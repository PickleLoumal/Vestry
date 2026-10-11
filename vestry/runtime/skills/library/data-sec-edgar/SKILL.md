---
name: data-sec-edgar
display_name: SEC filing research
domain: markets
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
