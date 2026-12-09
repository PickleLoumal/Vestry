---
name: citation
display_name: Evidence citation
domain: general
version: "10"
priority: 100
description: "Writes evidence-linked Vestry answers from VQL cells, calculated results, memory passages and web pages. Use for financial summaries, comparisons, timelines and sourced tables."
when_to_use: "Load before drafting claims from tools or memory."
allowed_tools:
  - Skill
  - tool_search
  - vql_query
  - analysis_exec
---

# Write the sourced Markdown

Bind each published claim to the evidence that establishes it.

## 1. Collect the fields you will publish

Match the claim's entity, time window, measure, currency and basis. A coincidentally equal amount from a parent category, another period or an unrelated transaction cannot support the claim. From `vql_query` take `items[output].rows[i][field].answer_token`. A one-relation query uses `selected` as its output. Copy the whole token, including its label. For a preference or source passage, take the matching `citation_marker`.

Use the visible cells when their scope and units support the claim. To filter, aggregate or read more rows of the same selection, pass its `result_id` to `vql_query` through `program.reuse`. Query the original relation for additional columns, broader scope or current state. In the Python SDK, print the selected cells themselves to keep their tokens.

## 2. Compute claims that do not have a cell yet

For a subtotal, difference, share or rate, take **the output cell's own token**. If all operands already have refs, compute directly from them now. For example, given a lodging total with ref `v71` and a booked night count with ref `v72`, call `vql_query` with the following arguments. Substitute the two actual refs.

```json
{"program":{"inputs":[{"name":"charge","kind":"reference","ref":"v71"},{"name":"nights","kind":"reference","ref":"v72"}],"metrics":[{"name":"nightly","expression":"charge / nights"}],"outputs":["nightly"]}}
```

Copy `items.nightly.rows[0].value.answer_token` into the average row. A missing operand calls for a source read. A display-only change calls for the decimal cell's `format()`.

Keep the same inclusion rules for a total and its breakdown. Reconcile in one currency at source precision before rounding. If comparing contract cost with posted cash, calculate their difference and compare it with the proposed adjustment. When the numbers differ, give the residual or leave its cause open. A matching date or merchant alone does not establish a duplicate, a trip expense or a personal motive.

## 3. Substitute into the sentence

**Example tool fields**

```json
{"total":{"answer_token":"[860.50 HKD](value:v41)"},"count":{"answer_token":"[4](value:v42)"},"passage":{"citation_marker":"[cite:v43]"}}
```

**Corresponding final Markdown**

```markdown
本月共 [4](value:v42) 笔，合计 **[860.50 HKD](value:v41)**。你习惯单列住宿费 [cite:v43]。
```

Keep the token's ASCII punctuation in every language. Put bold around the complete token and keep it outside inline code. A value token displays the value at that position. A citation marker attaches the captured passage or attachment to the supported clause. File offsets and spreadsheet addresses locate material inside a source.

For web claims, keep the provider's native citation when supplied. Otherwise cite the captured passage or link the source title to its exact returned URL. Cite each supporting page once per claim. Quote a statistic only when the retrieved passage establishes its value, unit and meaning.

## 4. Submit the sourced answer

- At each ledger or calculated amount, count, percentage, date and exact quoted field, point to the matching token **at that occurrence**. Replace bare or doubled displays with the token. Keep prose and punctuation outside its delimiters.
- For a ledger breakdown or time series, publish the returned table answer_token once. The selected VQL rows and columns are the answer table. Compute missing measures in VQL before publication. Put explanations outside the table. A result link in conversation history represents the table already displayed to the user. For a format-only correction, use that link or its selected cell coordinates in their original order. Reuse the original period and calculated fields without a new ledger read. For a prose-only request use individual cell tokens.
- If a source is missing, retrieve the field, state an explicit assumption for a scenario, or omit the unsupported claim. A reference for an entire script printout supports what the script printed. It cannot provide a verified value token for an individual number inside it.

Submit the sourced Markdown. The runtime checks the draft against the collected evidence. Edit the flagged claims using their own entity, period and field. Remove unsupported details. For a completed action, confirm it from the committed receipt.

For a focused table or an unreconciled comparison, read `examples.md` using `Skill` with `skill="citation"` and `resource="examples.md"`.
