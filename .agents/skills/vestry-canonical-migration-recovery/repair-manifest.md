# Repair manifest

Create a local, mode-`0600` Markdown or JSON manifest before any semantic repair.
It is both the user's approval surface and the drift guard for the live run.

## Header

- run ID and timestamp;
- installed app version/build;
- exact app path and resolved data home;
- PostgreSQL major version;
- Ledger and RAG revisions before repair;
- intended target revisions;
- fatal error and matching source predicate;
- pre-repair snapshot path, size, SHA-256, manifest result, dump-list result;
- isolated clone path/port without credentials.

## Findings

For each finding include:

- stable finding ID;
- affected owner/ledger IDs in a private local copy;
- object IDs and exact count;
- before values;
- all reference surfaces inspected;
- proposed action;
- classification: structural, lifecycle, category, or financial;
- evidence and confidence;
- semantic effect on balances, history, classification, and projections;
- rollback point;
- user decision and timestamp.

## Mapping tables

Category repairs require the table in `parent-category-repair.md`.

FX repairs require:

```text
Transaction ID | Date | Account currency | Original amount/currency |
Settlement amount/currency | Rate | Rate source | Rounding |
Old balance effect | New balance effect | Approval
```

Ledger deletion/merge proposals require all direct and indirect reference
counts, reporting currencies, business-row counts, and an explicit statement
that no financial data is merged. A non-empty ledger is never a routine repair.

## Execution record

- exact repair artifact digest;
- clone before assertions and changed row counts;
- clone migration/cutover output;
- clone integrity/startup results;
- explicit live-write approval;
- live before assertions and changed row counts;
- live migration/cutover output;
- post-repair snapshot and digest;
- live integrity/startup results;
- retained recovery points and cleanup decision.

Approval must name the manifest or digest. If the manifest changes, approval is
invalid and must be requested again.
