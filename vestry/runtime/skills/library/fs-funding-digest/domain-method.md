# Funding and capital-markets digest method

## Scope and required inputs

Define the coverage period, as-of cutoff, sectors, geography, transaction types,
company watchlist, reporting currency, and whether coverage should be exhaustive
or illustrative. Preserve legal company name, parent or subsidiary status,
event type, round or security, announcement and close dates, disclosed amount
and currency, pre- and post-money values when available, investors, terms,
transaction status, primary source URL, and access date.

Read `references/sector-seeds.md` before building the coverage universe; it
defines current discovery and entity-separation rules rather than an
authoritative static company list.

## Canonical domain definitions

- Candidate discovery identifies possible events; a verified event requires a
  primary issuer, investor, regulator, exchange, or transaction announcement.
- Announcement, signing, pricing, effectiveness, first close, final close, and
  rumor are different states and dates.
- Operating company, brand, legal entity, fund, parent, and subsidiary are
  distinct. A subsidiary financing is not automatically a parent financing and
  vice versa.
- Amount raised, offering size, pre-money valuation, post-money valuation,
  enterprise value, and total capital raised are different quantities.
- Undisclosed terms remain undisclosed. A press estimate or rumor is not
  presented as transaction consideration.

## Ordered analysis workflow

1. Translate the requested sector and period into a documented coverage rule,
   beginning with user-named entities.
2. Discover candidate companies and transactions from current sources; resolve
   legal identities, aliases, parent/subsidiary relationships, and operating
   status.
3. Verify each event against a primary announcement and capture both
   announcement and close dates when available.
4. Deduplicate using legal entity, event type, security or round, date, amount,
   and primary source while preserving amendments and multiple closes.
5. Normalize stage, transaction status, currency, units, and disclosed valuation
   basis. Keep estimated, rumored, announced, and closed populations separate.
6. Enrich material events with company context, prior rounds, investors, terms,
   and comparable transactions only when cited.
7. Aggregate the verified population by sector, stage, geography, status, or
   investor and identify concentration, repeat raises, down rounds, and other
   supported patterns.
8. Publish notable events, trends, unresolved entities, and coverage limitations
   with a complete source table.

## Formulas and decision rules

- Aggregate capital includes only disclosed amounts in the stated event-status
  population. Do not treat undisclosed amounts as zero.
- Currency normalization uses a cited date and FX convention; show both original
  and converted amounts.
- Round-size statistics disclose sample count and exclude undisclosed values.
- Valuation change compares like-for-like pre- or post-money values for the same
  legal entity and adjusts for round structure when disclosed.
- A down round, up round, or flat round requires comparable share-price or
  valuation evidence; it is not inferred from amount raised.
- Repeat-raiser and investor-activity claims state the lookback period and
  entity-resolution rule.
- No-activity means no verified event found within the defined coverage, not
  proof that no transaction occurred.

## Validation and reconciliation

Confirm legal entity, event status, dates, original currency, amount, valuation
basis, round/security, and primary source for every row. Reconcile aggregate
counts and amounts to the detailed event table, including the denominator of
stage or sector shares. Check duplicates, amended announcements, tranches,
multiple closes, subsidiary events, and currencies. Verify every notable-event
claim against its source and every converted amount against the cited FX input.
Disclose unresolved aliases and expected events that could not be verified.

## Scenario interpretation and limitations

Private financing disclosure is incomplete and biased toward announced deals;
coverage should not be described as a complete market census unless the source
set supports it. Announced transactions can fail to close, rumored valuations
can be wrong, and stages are not standardized. Sector classification, legal-
entity changes, undisclosed extensions, secondary components, and structured
securities can distort comparisons. Trend statements need a comparable prior
period and coverage method; otherwise describe the current observed population
without claiming market acceleration or slowdown.

## Evidence-bearing output requirements

Return the coverage rule and cutoff, verified event table, original and any
normalized amounts, notable transactions, status-separated aggregates, trend
interpretation, unresolved candidates, and source appendix. Each event row
includes legal entity, event/security type, announced and closed dates, amount,
currency, valuation basis, investors, status, and primary source. Separate
reported terms, press estimates, rumors, and analysis, and state incomplete
coverage beside headline totals.
