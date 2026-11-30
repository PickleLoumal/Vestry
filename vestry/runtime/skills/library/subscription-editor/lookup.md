# Find a subscription

For a known ID, bind `subscription_id` and `as_of`
in this lookup. It includes paused plans:

```python
from ledger_client import read

table = read(
    "subscription",
    parameters={"as_of": as_of, "active_only": False},
    where=[{"field": "id", "value": subscription_id}],
    columns=["id", "name", "amount", "currency", "frequency",
             "schedule.timezone", "schedule.subscription_date"],
)
for row in table["rows"]:
    print(row)
```

For a name or source URL, change the predicate to that field and retain the
matching IDs. Select the fields needed for the edit.
