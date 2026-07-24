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
| Transactions | Create income/expense/transfer, cross-currency, tags, categories, filters, edit/delete | `ledger/transactions.mdx` |
| Categories | Hierarchy, search, create, edit, reorder, bulk move/delete, dependency blocks | `ledger/categories.mdx` |
| Budgeting | Month, global budget, category/tag allocations, monthly exception, forward template | `ledger/budgeting.mdx` |
| Goals | Savings and metrics, statuses, funding, progress, pause/complete/archive | `ledger/goals.mdx` |
| Subscriptions | Create/edit, frequency, account, auto-post, filters, detail, manual posting, delete | `ledger/subscriptions.mdx` |
| Installments | Settle, policy preview, fees, dates, confirmation, auto-post, edit, close | `ledger/installments.mdx` |
| CSV import | Upload, analysis, mapping, account/category matching, row review, import, history | `ledger/csv-imports.mdx` |
| Automations | Manual/AI creation, instructions, cron, tools, skills, web, access review | `automations/create.mdx` |
| Automation operations | Run, pause/resume, edit, run history, linked chat, memory reset | `automations/manage.mdx` |
| Profile | Photo, name, username, timezone, reporting currency | `settings/profile.mdx` |
| AI models and keys | Feature model slots, enable flags, chat model picker, encrypted provider keys | `settings/ai-models-and-keys.mdx` |
| AI usage | Date range, request/token/cost metrics, cache/reasoning, table pagination | `settings/ai-usage.mdx` |
| Skills | Search, domain filters, preview, triggers, allowed tools | `settings/skills.mdx` |
| Memory | Filters, create, inspect, edit, history, delete; Dream profile and diffs | `settings/memory.mdx` |
| Privacy and backup | Data flow, analytics/crash/diagnostics, feedback, ID, encrypted export/restore | `settings/privacy-and-backups.mdx` |
| Desktop | Menu bar preference, local-only behavior | `settings/desktop.mdx` |
| Archived chats | Restore and permanently delete | `settings/archived-chats.mdx` |
| Tool playground | Developer catalog, filters, schemas, execute, evidence and output | `settings/tools.mdx` |
| Product concepts | Deterministic ledger, AI advisor, currencies, dates, auto-post, safety | `concepts/how-vestry-works.mdx`, `concepts/ledger-principles.mdx` |
| Reference | Navigation, status glossary, troubleshooting, changelog | `reference/*.mdx` |
