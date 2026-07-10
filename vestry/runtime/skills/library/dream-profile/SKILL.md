---
name: dream-profile
display_name: "Dream profile consolidation"
version: "1"
priority: 90
enabled_by_default: false
description: "Consolidate the current user's latest financial evidence into the independent Dream profile through the unified Chat tool. Use only for Dream Automation turns or an explicit user request to refresh their Dream profile."
when_to_use: "Use for the built-in Dream Automation or when the current user explicitly asks to consolidate or refresh their Dream financial profile."
context: inline
allowed_tools:
  - memory_dream_consolidate
---

# Dream profile consolidation

Use `memory_dream_consolidate` exactly once. Do not recreate the consolidation
logic in prose and do not request a `user_id`, provider, or model: the runtime
supplies those values from the current Chat turn.

Keep `force=false` for scheduled Automation turns so the evidence and timing gate
remains authoritative. Use `force=true` only when the current user explicitly asks
to bypass normal eligibility and the tool permission is approved for that call.

After the tool returns, summarize only its status, reason, applied-operation count,
and whether a profile revision was created. Do not repeat raw transaction or Chat
evidence. The `application/vnd.vestry.dream-audit+json` artifact is the audit record;
do not duplicate its JSON in the answer.
