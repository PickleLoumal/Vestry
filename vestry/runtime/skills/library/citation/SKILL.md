---
name: citation
display_name: Evidence citation
domain: general
version: "8"
priority: 100
description: "Writes evidence-linked Vestry answers from VQL cells, calculated results, memory passages and web pages. Use for financial summaries, comparisons, timelines and sourced tables."
when_to_use: "Load before drafting claims from tools or memory."
allowed_tools:
  - Skill
  - tool_search
  - citation_check
  - tool_result_fetch
  - vql_query
  - analysis_exec
---

# Write the sourced Markdown

Bind each published claim to the field that establishes it. For a qualitative
outcome, cite the supporting field with its actual `[cite:ref]`.

## 1. Collect the fields you will publish

Match the claim's entity, time window, measure, currency and basis. A coincidentally equal amount from a parent category, another period or an unrelated transaction cannot support the claim. From `vql_query` take `items[output].rows[i][field].answer_token`. A one-relation query uses `selected` as its output. The evidence catalog calls a field's token `value_marker`. Copy the whole token, including its label. For a preference or source passage, take the matching `citation_marker`.

Use the cells and tokens already visible when their scope and units support the claim. For missing fields or semantic context, fetch the known paths from the same archive together with one `tool_result_fetch` call. A path list returns values keyed by path. To filter or aggregate beyond the displayed rows, use the original selected relation through `program.reuse`. Check its scope, limits, grain and columns first. In the Python SDK, print the selected cells themselves to keep their tokens.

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

In the actual answer, substitute only tokens returned in the current context. The link is the visible value. Use it once at that position. Preserve ASCII `[]()` even in Chinese, put bold around the complete token, and keep it outside inline code. A passage citation supports its clause. For an exact ledger or calculated figure, insert the matching value token. For a public web claim, end the supported clause with one [Source](URL) link per supporting page, using the exact returned URL. A captured passage reference can select a particular excerpt. Preserve the provider's native annotations when present. Do not add numbered line markers or repeat the URL beside a citation. Quote a public statistic only when the retrieved passage supports its value, unit, and meaning.

## 4. Check the exact draft, then submit it

- At each ledger or calculated amount, count, percentage, date and exact quoted field, point to the matching token **at that occurrence**. Replace bare or doubled displays with the token. Keep prose and punctuation outside its delimiters.
- A result token on its own line displays the table. For prose, bind the selected cells inline. For a requested breakdown, publish it once using a view with the intended rows and columns. Check each populated financial cell and the total row.
- If a source is missing, retrieve the field, state an explicit assumption for a scenario, or omit the unsupported claim. A reference for an entire script printout supports what the script printed. It cannot provide a verified value token for an individual number inside it.

The runtime checks the submitted answer. Use draft preflight when diagnosing a binding or checking a complex table while you still have access to the tools.

1. If needed, call `tool_search({"exact":"citation_check"})`. Pass the complete proposed Markdown as the `markdown` argument to `citation_check`.
2. For `needs_revision`, fix the identified occurrences. A `flagged` draft reports advisory findings. Cite relevant sources, and submit when the question is answered.

   | Diagnostic | Action |
   | --- | --- |
   | `BARE_QUANTITY` | Replace the reported occurrence with its cell's token, including repeats. For a computed amount without a token, run the metric from step 2 before checking again. |
   | `VALUE_LABEL_MISMATCH` | Retrieve the cell that owns the displayed result or use the original cell's display. |
   | `MALFORMED_ATTRIBUTION_MARKER` | Replace the visible marker with the exact `citation_marker` or `answer_token` copied from its source. Read back the surrounding Chinese sentence with the token in place. |
   | `UNCITED_VERIFIABLE_CLAIM` | Attach the supporting passage to that clause, narrow the claim to the evidence, or remove it. |
   | UNBOUND_WEB_RESEARCH | Link the supported claims to the retrieved pages. If the search did not answer the question, explain the gap. |
   | UNRESOLVED_WEB_CITATION | Use the exact retrieved page URL or the reference for its supporting passage. Remove unsupported source claims. |
   | UNSUPPORTED_WEB_QUANTITY | Check the cited passage for that number and unit, correct the claim, or omit it. |
   | Ledger figures shown but `checked_values` is zero | Inspect for code fences around the answer or full-width citation brackets. Restore the original tokens in ordinary Markdown. |

3. Deliver the corrected Markdown. If the same issue persists, retrieve its missing evidence or omit the unsupported assertion. The final check includes any text added after preflight.

For a focused table or an unreconciled comparison, read `examples.md` using `Skill` with `skill="citation"` and `resource="examples.md"`.
