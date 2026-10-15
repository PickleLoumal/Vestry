# Vestry user-docs coverage

This matrix describes the operating guides in this checkout. A workflow is covered when its guide explains the entry point, prerequisites, supported fields, result, and relevant recovery boundary. Coverage does not certify a deployment or installed release.

## October 12, 2026 — 0.3.1 reconciliation

Current public-guide baseline: released `v0.3.1`, source `819a24ae5c679ef4f783349b76d67968d9b49b3b`, reconciled from main `58cad2f654e4ae9dbe513e5b2f90a37a88fe2f46`. This pass includes earlier 0.3.0 workflow drift; it does not claim every documented capability was introduced in 0.3.1. Unrelated uncommitted desktop recovery and budget changes are excluded.

| Area | Owning source | Guide update |
| --- | --- | --- |
| Settings organization/search | `settingsNavigation.ts`, `SettingsLayout`, app routes | Current labels, fields, redirects, keyboard entry, Help links |
| General and Profile | `GeneralSettingsPage.tsx`, `ProfilePage.tsx`, `BookkeepingActivity.tsx` | Independent save behavior; timezone/currency relocation; appearance; recording calendar |
| AI defaults and supporting tasks | `ChatModelSettings.tsx`, `AiModelsPage.tsx`, `modelPreferences.ts` | Local per-account defaults and picker visibility; server-side supporting scope; separate resets |
| Suggested prompts | `SuggestedPromptsSettingsPage.tsx`, `application/services/chat_suggestions.py`, `runtime_store/chat_suggestions.py` | Prompt, sources, model, schedule, explicit refresh, retained results, background cost |
| Analytics | `AiUsagePage.tsx`, `infrastructure/ai_usage.py` | Shared local date range, historical costs, missing-cost handling, run-identity groups |
| Plan & usage | `PlanUsagePage.tsx`, plan preferences | Real monthly activity versus preview plans; projections; local non-enforcing controls |
| Memory | Memory settings/history components and Memory manager | Persisted organization history, commentary, retained list, diffs, zero-change/read-failure distinction |
| Data controls | `PrivacyDiagnosticsPage.tsx`, `DangerZonePage.tsx`, `presentation/routers/account.py` | Immediate privacy saves, backups, feedback entry, account-scoped desktop reset |
| Help | `AppLayout.tsx`, `HelpWhatsNew.tsx`, changelog feed service | Three recent external releases, cached fallback, reconnect refresh |
| Chat | `ChatNavigationRail.tsx`, `orchestrator/tools_web.py`, `clients/web_fetch.py` | Long-chat navigation and previews; anonymous public-page text reads |
| Ledger | `transaction_batch.py`, ledger proposal tools, category/account UI | Batch classification, optional Chat budget tags, existing-record changes, account art, category matrix |
| Evidence | Attribution display and persisted answer sources | Currency/precision, date/count/average interpretation, historical answer scope |
| Repeated references | Navigation, homepage, troubleshooting, currency, Automations, privacy notice | Entry-point parity and linked procedures |

Existing statement, recurring, Goal, import approval, and provider-key safeguards remain in their owning guides. The current Skills page remains a catalog/inspection surface; domain grouping is not advertised as newly introduced in 0.3.1. Learn remains a separate collection from Docs search and exports.

Validation and deployment evidence for this pass is recorded under `artifacts/docs-site-sync-0.3.1-20261012/`. Local compilation, HTTP content checks, publication, and visual acceptance are distinct; no interactive desktop acceptance is inferred.

## October 6, 2026 reconciliation

The October 6 content pass used the existing **58 review rounds**, recorded in 18 audit directories under `artifacts/docs-site-audit-20261004*` and `artifacts/docs-site-audit-20261005*`. All **478 unique review IDs** are indexed, including retained contracts and repeated checks. They are not 478 distinct defects.

Source baseline: `366801a035e1115b3c6b22efc4dcc662f6caa87d`, plus the reviewed local workspace. Desktop package metadata is `0.2.95`; no public-release verification is inferred from that version. Current source supersedes the earlier onboarding source-choice report: new setup starts blank, while existing CSV checkpoints retain their resume path.

See the [full disposition report](../artifacts/docs-site-content-reconciliation-20261006/REPORT.md) and [machine-readable coverage](../artifacts/docs-site-content-reconciliation-20261006/coverage.json). Every review ID retains its original report reference. Product limitations are disclosed separately from content corrections; site implementation issues remain open where code was not changed.

## Product coverage retained from the October 6 audit

| Area | Operating contract | Guides |
| --- | --- | --- |
| Setup | Blank onboarding, provider validation, account drafts, category preview, saved progress, older CSV recovery, manual checklist | `getting-started/setup.mdx` |
| Concepts | Ledger ownership, date/currency semantics, views, permissions and proposals | `getting-started/concepts.mdx` |
| Overview | Positions versus flows, periods, KPI detail links and return navigation | `ledger/overview.mdx` |
| Memory and Dream | Grouped source-backed topics, direct correction/forgetting, separate learn/use switches, organization progress, historical lookup, issued Dream snapshots | `vestry-intelligence/memory.mdx`, `dream.mdx` |
| Chat | Attachments, account mentions, CSV proposal export, Queue/Steer model choices, draft/handoff limits, feedback, history loading and deletion cleanup | `vestry-intelligence/overview.mdx`, `images.mdx`, `chat-history-and-sessions.mdx`, `archived-chats.mdx` |
| Evidence | Canonical publication, structural integrity errors, claim-local flags, reusable formula inputs and saved-proof verification | `vestry-intelligence/evidence.mdx` |
| Skills, Plugins, Missions | Native skill loading, companion files, metadata limits, Goal/Budget method requests, local switch limits, capability-gated Missions | `vestry-intelligence/skills.mdx`, `plugins.mdx`, `financial-missions.mdx` |
| Accounts and cards | Opening snapshot system time, uniqueness, classification, net-worth inclusion, local card appearance, archive/delete dependencies, actual dated payments and unknown obligations | `ledger/accounts/` |
| Transactions | Required manual category/tag, actual settlement capabilities, bounded queries, merchant aggregation, managed-row permissions, atomic proposal batches and revision-scoped Undo | `ledger/transactions/` |
| Categories | Current creation controls, identity/path semantics, hidden-child selection, removal/archive, move effects on allocations and historical ancestry | `ledger/categories.mdx` |
| Budgeting | First AI plan, replacements, month selector, parallel allocation caps, saved-versus-draft metrics, assumed historical denominator and forecast ownership | `ledger/budgeting/` |
| Goals | Factor health versus completeness, current library, fixed creation currency, balance inclusion, funds transfer, rebind and funded archive | `ledger/goals/` |
| Subscriptions | Date anchors, default auto-post, combined updates and pause/resume, explicit occurrence bindings, current table, unavailable FX and charge-history limitations | `ledger/subscriptions/` |
| Installments | Manual/source-linked creation, amount and fee bases, optional first payment, stable confirmation retry, future-term revisions, protected billed periods and reviewed deletion | `ledger/installments/` |
| Currency | Native/reporting/original/settled values, actual transfers, valuation, precision and historical budget migration limits | `ledger/currency/` |
| CSV imports | Size/row limits, three AI data scopes, structural confirmation effects, Amount basis, row/group readiness, raw-file expiry, recurring conflicts and partial posting recovery | `ledger/csv-imports/` |
| Automations | Server-derived access, multiple schedules, instruction drafts, frozen Runs and Attempts, online queue limits, independently persisted memory and read snapshots | `automations/` |
| Models and usage | Actual supporting slots, two visible key fields, verification and partial saves, in-flight credentials, receipt-cost scope, unknown costs, token overlap and date boundaries | `models-and-usage/` |
| Profile, desktop and mobile | Avatar limits/draft interaction, independent saves, packaged updater, window/quit distinction, prototype capture and scoped QR sync | `account-and-app/` |
| Privacy and backups | Actual external flows, diagnostic disclosure, conditional feedback copy, website analytics, favicon requests, separate deletion lifecycles and portable backup scope | `privacy/privacy-policy.mdx`, `account-and-app/privacy-and-backups.mdx` |
| Reference | Actual routes, Docs-only search/exports, mounted tabs, keyboard resizing, owning-layer troubleshooting and documentation/release distinction | `reference/`, `developer-tools/tools.mdx` |

## October 6 audit boundaries

The coverage report separately identifies site metadata, HTTP 404, export filename validation, checkout-based update timestamps, streamed search highlighting, optional storage errors, and navigation accessibility. Content changes do not repair these code paths.

The October 6 report recorded queued-message handoff interruption, branch feedback ownership, CSV structure persistence, unavailable-cost/empty-history states, and independent Automation memory outcomes. Current guides supersede outdated UI descriptions: in particular Analytics now identifies unknown or partially known costs, and Memory history remains mounted during organization. Unchanged workflow limits still apply; documentation alone is not evidence of a product fix.

The September and August release-review sections in the public changelog are historical. Their old provider lists, UI steps, and feature coverage are not current operating instructions. Original audit reports are preserved rather than overwritten by this reconciliation.

## Validation contract

1. Read the existing finding and its owning source before changing a capability claim.
2. Document the actual entry point, not every field accepted by an underlying API.
3. Keep permission, proposal preparation, approval, and committed ledger results distinct.
4. Retain financial history, source provenance, currency/date scope, and exact retry identity where they matter.
5. Change repeated claims together; let the owning guide carry the detailed procedure.
6. Compile all MDX and resolve internal routes and anchors without substituting a production build for content checks.
7. Record source scope, verification limits, and each finding's disposition. Do not claim visual or release acceptance from syntax checks.

The October 6 pass's verification is recorded in [validation.json](../artifacts/docs-site-content-reconciliation-20261006/validation.json). It does not include a production build, browser/desktop visual acceptance, commit, push, or deployment.
