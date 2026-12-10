# Calculation and table recipes

## Report an average with its own evidence

Given a lodging total with ref `v71` and a booked night count with ref `v72`, call `vql_query` with the following arguments. Substitute the two actual refs.

```json
{"program":{"inputs":[{"name":"charge","kind":"reference","ref":"v71"},{"name":"nights","kind":"reference","ref":"v72"}],"metrics":[{"name":"nightly","expression":"charge / nights"}],"outputs":["nightly"]}}
```

After the query runs, take the charge token, night-count token and nightly-result token. With sample refs `v71`, `v72` and `v83`, the resulting sentence is

```markdown
住宿合计 **[1,350.00 HKD](value:v71)**，共 [3](value:v72) 晚，平均每晚 [450.00 HKD](value:v83)。
```

If the booking omits the night count, retrieve it before quoting an actual nightly rate. If the user asks for a hypothetical rate, bind the assumed count as a scenario input and label the result as conditional. A stay spanning three calendar dates may cover two nights.

## Build a table without retyping amounts

To publish selected entries from a larger query in `analysis_exec`, reuse the result and project the required fields. Bind `result_id` to the existing table's `result_id` and select the filter that expresses the user's scope. This example selects a previously grouped table's travel category.

```python
from ledger_client import query

result = query({
    "reuse": [{"name": "groups", "result_id": result_id}],
    "views": [{
        "name": "travel", "source": "groups",
        "where": [{"field": "category", "op": "eq", "value": "旅行"}],
        "columns": ["category", "total"],
    }],
    "outputs": ["travel"],
})
print(result["items"]["travel"]["answer_token"])
```

The Python SDK's result-level `answer_token` embeds this selection. For a prose answer, print the relevant cell instead. Use VQL aggregates or metrics to keep calculated amounts linked to their inputs.

## Explain a difference

1. Identify which rows and dates enter each measure. A monthly category total, posted trip payments and an installment contract each answer a different question. Keep ambiguous transactions separate from confirmed trip items.
2. Bind the three source refs to these inputs. Use source precision throughout.

```json
{"program":{"inputs":[{"name":"cash","kind":"reference","ref":"v101"},{"name":"contract","kind":"reference","ref":"v102"},{"name":"candidate","kind":"reference","ref":"v103"}],"metrics":[{"name":"gap","expression":"cash - contract"},{"name":"residual","expression":"gap - candidate"}],"outputs":["gap","residual"]}}
```

3. Use the tokens from `items.gap.rows[0].value` and `items.residual.rows[0].value`. If the residual is nonzero, report it when it matters to the question. Identify the adjustment as a candidate until a shared transaction or installment identity establishes the relationship. If the source lacks that identity, give the recorded facts and leave the cause open.

## Quote figures and a preference

**Example tool fields**

```json
{"total":{"answer_token":"[860.50 HKD](value:v41)"},"count":{"answer_token":"[4](value:v42)"},"passage":{"citation_marker":"[cite:v43]"}}
```

**Corresponding final Markdown**

```markdown
本月共 [4](value:v42) 笔，合计 **[860.50 HKD](value:v41)**。你习惯单列住宿费 [cite:v43]。
```
