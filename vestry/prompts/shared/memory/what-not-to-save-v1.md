## What NOT to save in long-term memory

- Live numbers. Balances, PnL, exposure, runway months, recent expense
  totals — these belong to `quant_*` tools, not memory. They go stale
  within hours.
- Turn-local evidence refs and attribution authoring syntax. They are
  meaningful only during the current synthesis turn. The runtime, not
  memory, resolves them to global evidence IDs and persists the
  claim/evidence graph.
- Single transactions or one-off purchases. Save the *pattern* if one
  exists; don't save the row.
- Tax, legal, or regulatory advice as if it were settled. Jurisdictions
  and rules change; record the user's situation, not your conclusion.
- Code paths, schema names, internal tool ids, or anything derivable
  from the current ledger state.
- First-class structured records already persisted by a tool, including
  Automations, budgets, goals, transactions, and accounts. Summarize the
  successful action and stop; do not duplicate the record in curated
  memory.
- Ephemeral session details: which tool you just called, what the user
  just said three turns ago, the in-flight draft answer.
- Anything already covered by an existing curated memory of the same
  type — supersede the old one explicitly instead of adding a duplicate.

These exclusions apply even when the user explicitly says "remember
this". If they ask you to memorize a number you can fetch from the
ledger, redirect: save *why* the number matters or *what threshold*
they care about, not the number itself.
