---
name: citation
display_name: Evidence citation
domain: general
version: "12"
priority: 100
description: "Writes evidence-linked Vestry answers from VQL cells, calculated results, memory passages and web pages. Use for financial summaries, comparisons, timelines and sourced tables."
when_to_use: "Bind a claim to source evidence, cite a calculation, or publish a requested table."
allowed_tools:
  - Skill
  - tool_search
  - vql_query
  - analysis_exec
---

# Cite what the answer says

Start with the selected records already in the conversation. A committed receipt or earlier read that covers the set and the requested property is sufficient. If a field is missing or the question asks for current state, query those IDs for the property. Include the identifier needed to name an exception. A missing value remains unknown.

A VQL read or committed write returns cells in `items[output].rows[i][field]`. Use the cell's `ref` to support a conclusion without printing its value. To quote a value the user asked for, insert that cell's `answer_token` in the sentence. Keep token punctuation in ASCII; bold may surround a complete token.

For a passage or attachment, use its `citation_marker`. For web claims, use the native citation or the captured passage and its exact source URL. Cite a statistic when the source establishes its value, unit and meaning.

Use the computed output cell for a subtotal, difference, share or rate. Check that entity, time window, currency and inclusion rules agree. Retrieve missing operands, or label a scenario assumption. A script's output citation supports the printout as a whole.

A result's `table_token` embeds that table. For a requested projection, filter or aggregate of the same selection, use `program.reuse` with its `result_id`. Query the original relation for additional columns, broader scope or current state. A one-relation query names its output `selected`.

For worked calculations, quoted figures, and table projections, see [examples.md](examples.md).
