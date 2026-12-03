# SEC filing research

This skill researches SEC filings through Vestry's cited `web_search` boundary
and calculates filing ratios and changes through `vql_query`. It owns no EDGAR client,
package dependency, shell workflow, or network credential.

Use `SKILL.md` for the execution contract. The companion references describe
form selection, the minimum source record to preserve, and repeatable research
workflows. The authoritative source should normally be SEC.gov or the issuer's
investor-relations filing copy.

Every extracted value must retain issuer, form, accession or filing URL, filing
date, reporting period, unit, currency when applicable, and whether it was
reported or calculated. Missing facts remain unavailable; they are never filled
from an uncited model estimate.
