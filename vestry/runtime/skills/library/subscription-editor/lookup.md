# Find a subscription

For a known ID, bind `subscription_id` and `as_of`
in this lookup. It includes paused plans:

```python
from ledger_client import query

result = query({
    "queries": [{"name": "plans", "domain": "subscription", "view": "default",
                 "parameters": {"as_of": as_of, "active_only": False}}],
    "views": [{"name": "selected", "source": "plans",
               "where": [{"field": "id", "op": "eq", "value": subscription_id}],
               "columns": ["id", "name", "amount", "currency", "schedule.frequency",
                           "schedule.timezone", "schedule.subscription_date"]}],
    "outputs": ["selected"],
})
for row in result["items"]["selected"]["rows"]:
    print(row)
```

For a name or source URL, change the predicate to that field and retain the
matching IDs. Select the fields needed for the edit.
