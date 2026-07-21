---
name: goal-builder
display_name: Goal builder
version: "1"
priority: 96
enabled_by_default: true
description: "Builds or edits Vestry Goals from plain language by reading live Goals, accounts, balances, and cashflow; collecting only material unknowns; and producing one approval-safe Goal proposal. Use for 想存钱, 想建goal, 为旅行攒钱, emergency funds, or Goal funding."
when_to_use: "Use when a user says 想存钱, 想建goal, 为旅行攒钱, create/set up/fund a Goal, contribute to or release money from a Goal, build an emergency fund, edit a savings target, or wants an existing-vs-virtual Goal account recommendation."
allowed_tools:
  - Skill
  - ask_user_question
  - quant_get_goals
  - ledger_accounts_read
  - quant_get_balance
  - quant_get_cashflow
  - quant_account_snapshot
  - quant_deep_scan
  - market_fx_rates
  - propose_goal_change
  - propose_goal_funds_transfer
context: inline
---

# Goal builder

Operational protocol for turning a simple natural-language intent into one safe, editable Vestry Goal proposal. This skill owns **Goal construction and Goal-funds proposals**. Keep `pf-savings-goals` for analytical savings projections; do not use it as a ledger-write protocol.

## Hard constraints

1. Read existing Goals and real ledger accounts before asking the user anything. Follow the system's inline attribution contract for exact tool quantities and evidence-backed qualitative/comparative claims. Read cashflow or Quant posture when it changes the recommendation.
2. Never ask for a Goal, account, balance, currency, or cashflow fact that an allowed read tool can retrieve.
3. In interactive Chat, collect every unresolved, material user choice with `ask_user_question`, normally one atomic question per call. Never collect it in prose. An unattended Automation run is non-interactive: its instruction must already freeze every material choice; if not, stop for review instead of guessing or causing another permission prompt.
4. Put a ledger-grounded **Recommended** option first and explain why. Do not invent a recommendation when the ledger does not support one.
5. Treat savings Goal money as real transferred money, never an allocation or duplicate balance. A contribution reduces the source account immediately when the proposal posts.
6. Distinguish account modes:
   - **Existing** binds one dedicated real asset account; its whole live balance is Goal progress and ordinary account activity can change that progress.
   - **Virtual** creates a system-managed Goal asset account at zero; every movement must use the Goal workflow.
7. For cross-currency movement, preserve source amount, the Goal proposal backend's business-date frozen preview (or a bank actual supplied by the user), rate, and fee as separate facts. Fee amount and currency are a pair in the debited currency. Use `market_fx_rates` only when a pre-proposal estimate materially helps the user choose; it is never the execution-preview source of truth.
8. Finish with exactly one `propose_goal_change` **or** one `propose_goal_funds_transfer` call. These proposal tools have no extra chat tool-permission gate. The user confirms the financial action once through the single ProposalCard.
   Both proposal tools are searchable capabilities, not direct tools: resolve the schema with `tool_search` (`exact` name lookup) — ideally in parallel with reads early in the flow — and invoke through `use_tool`.
9. Never use generic transaction proposal tools for a virtual Goal account or spoof internal Goal source fields.
10. Reaching the savings target reports `funded` progress only and never auto-completes the Goal. Never claim completion unless the user explicitly chose a supported status change. Savings-Goal archive / virtual-funds return must use the dedicated archive workflow; never set `status=archived` through `propose_goal_change`. This skill does not archive Goals.

## Companion files

Read these files from this skill's base directory before the relevant action:

- `workflow.md` — mandatory read → clarify → validate → propose sequence and branch rules.
- `output-contract.md` — question cards, account-balance choices, and the single-proposal response contract.
- `validation-checklist.md` — stopping conditions and final checks before any proposal call.

Read all three before calling either Goal proposal tool.

## Mandatory summary

1. Call `quant_get_goals` and `ledger_accounts_read` first; use `quant_get_cashflow`, `quant_get_balance`, `quant_account_snapshot`, or `quant_deep_scan` only when needed for a material recommendation.
2. Infer what the user already supplied. Ask only for unresolved choices that change the Goal representation or money movement.
3. Resolve quantified vs savings, target/date policy, existing vs virtual funding, and any initial real transfer. Derive a clear title from the user's intent; use `active` and standard priority as non-material defaults unless their meaning is genuinely disputed.
4. Show exact source-account availability when asking the user to choose a source. Never count money already moved into another Goal as still spendable in its former source.
5. Validate balance, provenance, currency precision, settlement, and fee semantics.
6. Produce one editable proposal card and stop. Do not ask for or simulate a second confirmation.

For an Automation, its confirmed capability grant permits only preparation of that same pending card. It does not resolve missing Goal choices and does not authorize ledger execution.
