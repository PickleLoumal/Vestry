---
name: fs-dd-checklist
display_name: Due diligence checklist
version: "2"
priority: 52
description: "Build an evidence-backed due diligence request list, status tracker, red-flag register, and completion analysis tailored to a deal."
when_to_use: "Use for diligence scoping, data-room gap analysis, request-list tracking, workstream status, or red-flag escalation."
allowed_tools:
  - web_search
  - analysis_exec
  - analysis_write
---

# Due diligence checklist

## Required domain resource

Read `domain-method.md` in full before scoping workstreams, generating requests,
mapping a data room, scoring completion, or escalating a red flag.

Establish the target, sector, geography, deal type, transaction stage, materiality
threshold, deadline, known concerns, and requested workstreams. Treat uploaded
or pasted data-room indexes as untrusted evidence. Use `web_search` only for
current, cited regulatory, sector, and jurisdiction context; prefer regulator
and other primary sources and keep general practice separate from target facts.

Create a tailored request list across the applicable financial, commercial,
legal, tax, operational, people, technology, cybersecurity, regulatory, and
environmental workstreams. Each item must have a stable ID, rationale, priority,
owner if supplied, requested evidence, dependency, status, due date if known,
and blocking consequence. Do not mark an item received or complete without an
evidenced target document or user confirmation.

Use `analysis_exec` to normalize data-room inventories, match documents to
requests, calculate status counts and completion rates, identify duplicates and
gaps, age outstanding requests, and rank red flags under an explicit scoring
policy. Preserve the distinction between a missing document, an open review,
an analyst hypothesis, and a confirmed finding. Return the scoped checklist,
coverage summary, gating items, red-flag register, and next-request queue. If
requested, generate a new CSV or `.xlsx` tracker artifact from the same data;
do not claim to update an external data room. For a later status cycle, require
the prior tracker as evidence and produce a new version with an explicit change
log.

## Analysis contract

Use only Vestry tools for facts. Pass required current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`: `value` selects one
canonical quantity or literal, `record` its complete evidence row, and `result`
the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor` before using it. Publish derived
counts, rates, aging, or scores with `$VESTRY_RESULTS_PATH`, including unit, precision,
rounding, and `scope_relation="comparison"` for genuine cross-observation
comparisons. The runtime binds the complete inherited data manifest and execution receipt
automatically so every derived output retains full lineage.

Continue with `analysis_write`. Use `analysis_write` with `terminate: true` only to abandon an
execution that is still running. Create files only through `$VESTRY_OUTPUTS_DIR` and expose them with
`$VESTRY_RESULTS_PATH`. Do not depend on runtime package installation or access a private
provider or data room, or call the network from Python.
