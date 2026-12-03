# Find a subscription

Call `vql_query` with the selected ID and business date. Include paused plans.

```json
{
  "domain": "subscription",
  "parameters": {"as_of": "2026-11-17", "active_only": false},
  "where": [{"field": "id", "value": "<subscription_id>"}],
  "columns": ["id", "name", "amount", "currency", "frequency",
              "schedule.timezone", "schedule.subscription_date"]
}
```

For a name or source URL, filter that field and retain the matching IDs.
