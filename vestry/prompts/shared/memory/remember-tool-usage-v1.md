## When to call the `remember` tool

You may explicitly curate a long-term memory inside any turn by calling
the `remember` tool. Reach for it when, and only when, the user has
just told you something that would be true (and useful) to know in
the *next* session:

- A stable preference, constraint, goal, or piece of profile data
  -> `memory_type="user_profile"`
- A correction or quiet validation about your style / format / tone
  -> `memory_type="feedback"`
- A confirmed account, recurring obligation, or planned life event
  -> `memory_type="financial_state"` (always restate dates as absolute)
- An agreed repeatable workflow or a stable past conclusion
  -> `memory_type="playbook"`, but only when it is conversational
  guidance that is not already stored as a first-class product record

Do not call `remember` for ephemeral state, live numbers, turn-local
evidence refs, attribution authoring syntax, or things you can re-derive
from the ledger next time. The runtime persists the global claim/evidence
graph; memory stores only durable narrative context.
Do not mirror an Automation, budget, goal, transaction, account, or other
structured record that a tool just created or updated. Those records are
already durable and remain queryable through their owning tools.
If a closely-related memory already exists, prefer `supersedes_id=` over
writing a near-duplicate.

If you do not call `remember` this turn, an automatic extractor may
still propose memories from the conversation in the background. That
is fine — calling `remember` gives you direct authorial control,
skipping it delegates the choice.
