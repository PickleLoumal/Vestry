# Vestry user-docs coverage

This matrix is the acceptance checklist for the public product documentation. A feature is covered only when the linked page explains where to find it, prerequisites, the exact workflow, the expected result, and relevant recovery paths.

| Product area | User-facing capabilities | Documentation |
| --- | --- | --- |
| Onboarding | Language, financial profile, accounts, cards, installments, subscriptions, categories, budget, review | `getting-started/onboarding.mdx` |
| Overview | KPIs, net worth, cash flow, spending, budget pace, recent activity, Ask Vestry dock | `ledger/overview.mdx` |
| Vestry Intelligence | Financial context, chat workflow, prompts, models, files, history, skills, Memory, Dream, and automations | `vestry-intelligence/overview.mdx` |
| Controlled actions | Direct-change permissions, financial proposals, item editing, approve/reject, conflicts | `vestry-intelligence/overview.mdx`, owning Ledger pages, `vestry-intelligence/memory.mdx`, `vestry-intelligence/dream.mdx`, `automations/*.mdx`, `reference/troubleshooting.mdx` |
| Chat evidence | Sources, verification, session history, rename, archive, delete, restore | `vestry-intelligence/sources-and-history.mdx` |
| Accounts | Create assets, liabilities, credit cards; balances; currencies; opening balance | `ledger/accounts.mdx` |
| Account details | Activity, edit, reconcile, credit-card settings, statements, repayment | `ledger/account-details.mdx` |
| Transactions | Workspace summaries, create/classify, transfers and settlement, constrained matching, managed-record protection, Vestry Intelligence proposals, and troubleshooting | `ledger/transactions/` |
| Categories | Hierarchy, search, create, edit, reorder, bulk move/delete, dependency blocks | `ledger/categories.mdx` |
| Budgeting | Month, global budget, category/tag allocations, monthly exception, forward template | `ledger/budgeting.mdx` |
| Goals | Savings and metrics, statuses, funding, progress, pause/complete/archive | `ledger/goals.mdx` |
| Subscriptions | Workspace and calendar, create/manage, canonical schedules, auto-post, charge matching, cost analysis, Vestry Intelligence, troubleshooting | `ledger/subscriptions/` |
| Installments | Workspace totals, statement conversion, immutable contracts, schedules, final-period rounding, fees, source evidence, card exposure, auto-post, Vestry Intelligence, troubleshooting | `ledger/installments/` |
| CSV import | Upload, analysis, mapping, account/category matching, row review, import, history | `ledger/csv-imports.mdx` |
| Automations | Concepts, uses, state model, control boundaries | `automations/index.mdx` |
| Automation creation | Manual/AI creation, durable instructions, model, capabilities, skills, web, access review, testing | `automations/create.mdx` |
| Automation triggers | Recurring/one-time schedules, profile timezone, ledger events, conditions, aggregation, coalescing, catch-up | `automations/triggers-and-schedules.mdx` |
| Automation runs and memory | Run/Attempt lifecycle, retries, approvals, unread results, trigger Evidence, execution memory | `automations/runs-and-memory.mdx` |
| Automation operations | Run now, edit, pause/resume, reset, delete, and failure diagnosis | `automations/manage-and-troubleshoot.mdx` |
| Profile | Photo, name, username, timezone, reporting currency | `settings/profile.mdx` |
| AI settings and API keys | Supporting-feature model and reasoning controls, provider responsibility, encrypted xAI/Gemini keys | `models-and-usage/ai-settings.mdx`, `models-and-usage/provider-keys.mdx` |
| AI usage | Date range, token activity, shadow Credits, operation types, pagination, and usage investigation | `models-and-usage/ai-usage.mdx` |
| Skills | Search, domain filters, preview, triggers, allowed tools | `settings/skills.mdx` |
| Memory | Filters, create, inspect, edit, history, delete; Dream profile and diffs | `settings/memory.mdx` |
| Privacy and backup | Data flow, analytics/crash/diagnostics, feedback, ID, encrypted export/restore | `settings/privacy-and-backups.mdx` |
| Desktop | Menu bar preference, local-only behavior | `settings/desktop.mdx` |
| Archived chats | Restore and permanently delete | `settings/archived-chats.mdx` |
| Tool playground | Developer catalog, filters, schemas, execute, evidence and output | `settings/tools.mdx` |
| Product concepts | Deterministic ledger, AI advisor, currencies, dates, auto-post, safety | `concepts/how-vestry-works.mdx`, `concepts/ledger-principles.mdx` |
| Reference | Navigation, status glossary, troubleshooting, changelog | `reference/*.mdx` |
