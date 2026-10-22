# Vestry user-docs coverage

This matrix describes the operating guides in this checkout. A workflow is covered when its guide explains the entry point, prerequisites, supported fields, result, and relevant recovery boundary. Coverage does not certify a deployment or installed release.

## October 17, 2026 — mounted settings and account-menu audit

Confirmed Skills and Suggested prompts are mounted in App routes and included in Settings sections/search. Traced their actual controls, queries and mutations. Checked Help → Contact us against Data controls' status-only action, and suggestion consumption after successful Chat send. Updated three guides plus documentation changelog. Evidence: `artifacts/docs-site-settings-audit-20261017/`.

## October 17, 2026 — capability and preview audit

Checked App routes and AppLayout navigation, MobilePage's unconditional Coming soon overlay and runtime branches, config/auth capability exposure through ChatPage and ChatInput, and AccountMentionPlugin's current Goal/Budget catalog. Removed prototype mobile operating instructions. At the user’s direction, removed Mission entirely from public guides, navigation, search, exports and changelog references; retained only a legacy URL redirect to ordinary Chat. Current collection: 87 guides and 18 Learn lessons. No feature availability was inferred from a component's existence alone. Evidence: `artifacts/docs-site-availability-audit-20261017/`.

## October 17, 2026 — user-entry-point correction

Current coverage is 88 Docs guides and 18 Learn lessons. Earlier audits below record their historical scope and are superseded where they treated retained implementations as visible features. App routes, Settings sections/search, Skills visibility and starter Automation provisioning now determine current instructions. Removed seven manual CSV guides and the Dream guide; moved their historical source copies into the audit artifact. Rewrote Learn around Memory and current PDF/CSV Chat workflows. Old guide URLs redirect; old Markdown/preview endpoints no longer publish retired manuals. Evidence: `artifacts/docs-site-entrypoints-audit-20261017/`.

## October 17, 2026 — backup and diagnostic-control audit

Traced PrivacyDiagnosticsPage through desktop main/sidecar handlers and Python backup verification, replacement and rollback. Checked telemetry identity reset and AI-settings draft/reset behavior. Updated two operating/reference guides plus changelog; retained matching AI-settings descriptions. Evidence: `artifacts/docs-site-backup-audit-20261017/`.

## October 17, 2026 — CSV import recovery audit

Checked the mounted CsvImportReviewWorkspace rather than legacy card controls, upload selection and parser limits, service failure recovery, raw-source cleanup and history deletion. Corrected four operating/reference guides and the documentation changelog. Evidence: `artifacts/docs-site-csv-audit-20261017/`.

## October 17, 2026 — subscription reconciliation source audit

Traced occurrence bindings and payment reads, frontend history queries through the shared 500-row limit, and detail-page deletion through repository version checks. Corrected three subscription guides and the documentation changelog. Evidence: `artifacts/docs-site-subscriptions-audit-20261017/`. This documents the current history limit; it does not fix the product query.

## October 17, 2026 — account controls and search cross-check

Checked global search destinations and entity limits, authenticated keyboard handlers and onboarding entry points; retained matching descriptions. Traced account archive/restore/delete controls and forecast inputs/calculation. Corrected six guides including cross-guide timezone wording and documentation changelog. Evidence: `artifacts/docs-site-accounts-audit-20261017/`.

## October 17, 2026 — Evidence and usage source audit

Rechecked StructuredStrategistRow verification requests and stored-result handling, FinancialMissionPlanChip state projection and its processing gate, AiUsagePage grouping/pagination/token segments, planUsagePresentation calendar averaging and AiModelsPage draft/save/reset behavior. Updated six guides. Source findings and deployment evidence: `artifacts/docs-site-evidence-audit-20261017/`.

## October 17, 2026 — Automation and history source audit

Traced AutomationForm editor serialization through schedule and trigger validation, including anchored intervals, manual transaction and signal conditions, five-minute coalescing and the 24-hour AND window. Rechecked ArchivedChatsPage search, Unarchive, error Retry and deferred deletion, plus MemoryManagerPage confirmation and ten-second restoration action. Corrected six guides; retained the old restore heading anchor. Evidence: `artifacts/docs-site-automation-audit-20261017/`.

## October 17, 2026 — transaction and Settings source audit

Checked transaction query limits, pagination controls, daily group calculations and full-period analytics; tag picker options, stored-tag extraction and update preservation; Profile refresh behavior; encrypted backup format; and dated FX lookup windows. Corrected eight guides including the documentation changelog. Evidence: `artifacts/docs-site-transactions-audit-20261017/`.

## October 17, 2026 — lifecycle source audit

Rechecked account balance snapshot predicates and archive writes; installment serialization, active-only posting and detail timeline grouping; Goal badge labels and editor boundaries; notification source navigation; and CSV resolution limits. Corrected the corresponding operating guides, retaining older Goal heading anchors. Source and deployment evidence: `artifacts/docs-site-lifecycle-audit-20261017/`.

## October 17, 2026 — second source audit

The collection now contains **96 Docs guides** and **18 Learn lessons**. This pass checks cross-guide assertions against current callers and persistence, rather than treating the earlier editorial date as proof of accuracy.

| Verified source | Corrections |
| --- | --- |
| `DesktopApiKeysCard.handleSubmit`, onboarding caller and tests | Both provider keys are required; removed the nonexistent setup-skip instruction |
| `ProposalService.create_group`, approval unit of work, runtime execution setup | Manual versus automatic proposal approval; Automation proposals use account preferences, while interactive Unlimited access is not inherited |
| `AnalysisRuntimeService`, attachment upload router, workspace storage and Chat file controls | Dedicated PDF/CSV statement-review workflow, readable-source checks, precise write scope and partial-execution recovery |
| `AutomationService.complete_attempt/fail_attempt`, PostgreSQL completion writes | Run success and Memory persistence are separate; failure-memory errors can prevent retry |
| `project_budget_execution_for_model`, budget handlers and shared pace | Chat receives canonical health and selected metrics, not an identical copy of every product chart |
| `useSidebarPreferences`, `FavoriteAccounts` | Local favorite storage, archived-account filtering and storage-failure boundary |
| Credit-card payment and projection services | Closing-date balances versus bank-confirmed amounts, and remaining minimum due |
| Chat defaults and existing Docs headings | Removed stale picker-visibility instruction and restored four earlier public anchor targets |

The source sweep also checked CSV file/row limits and raw expiry, transaction category/tag controls, Settings shortcuts, desktop update policy, and the related operating guides. Historical dated reviews below retain their original scope. Search validation now includes the statement-review, category-budget and setup guides. Evidence lives in `artifacts/docs-site-audit-20261017/`.

## October 17, 2026 — 0.3.32 reconciliation

Current baseline: Desktop 0.3.32, source `2be01cda94fbc6d282e83ffdc004147e557f5bb6`, with this documentation overlay. The collection contains **95 Docs guides** and **18 Learn lessons**. Changed guides carry October 17 editorial dates. Earlier sections below describe historical baselines.

| Source inspected | Documentation outcome |
| --- | --- |
| Current CONTEXT, credit-card payment and statement projection services | Current-issued payment eligibility, statement-specific payment curves, carry-forward exclusions and later statement anchors |
| Account detail and favorites components | Date controls, transaction balances, pagination and favorite previews |
| Budget history, health, pace and category components/services | Today-anchored history, assumed budgets, shared health labels, fixed commitments, refunds and category forecast guide |
| Notification detail components | Budget month scope, installment event attribution, monthly usage and revision-bound Memory references |
| Memory organization and history | Explicit continuation allowance, historical references and missing-source behavior |
| Chat model settings, session controls and Plan usage | Actual default controls, pinned ordering, timestamps and distinct context/monthly usage indicators |
| Feedback provider and Privacy settings | Automatic feedback diagnostics, available controls and accurate privacy disclosure |

Learn adds complete statement and notification reviews and updates account-history and interrupted-work lessons. Validation and publication evidence is retained in `artifacts/docs-site-update-20261017/`. Learn remains separate from Docs search and Markdown exports.

## October 15, 2026 — practical guides and Learn expansion

The current collection now contains **94 Docs guides** and **16 Learn lessons** across three chapters. This extends the earlier 88-guide reconciliation without changing the Desktop 0.3.2 source baseline. Six dedicated guides cover global/Settings/Docs search, feedback and offline delivery, AI failures, public webpage research, comparable financial metrics, and a completed-month review. Provider-key errors, Quick suggestions, and Goal/Budget mentions now include the actual request controls and recovery steps.

The Learn course describes all three Chat execution modes, independent Automation access, publication limits, partial writes, and durable-file ownership. Four new lessons connect account history, saved outputs, interrupted work, and monthly review. Learn remains outside the Docs search and Markdown exports.

| Source inspected | Documentation outcome |
| --- | --- |
| `AppGlobalSearch.tsx`, ledger/runtime search repositories, `global_search.py` | Supported result groups, three-per-group menu limit, actual destinations, archived/paused exclusions, partial lookup failures |
| `BetaFeedbackProvider.tsx`, `betaFeedback.ts`, `PrivacyDiagnosticsPage.tsx` | Category/reason controls, per-report diagnostics and context, receipt versus queued state, account ownership, 20-report/seven-day outbox and non-retryable failures |
| `DesktopApiKeysCard.tsx`, `AiProviderKeysPage.tsx` | Verification errors, sequential replacement, saved status, both-provider onboarding requirement, independent Settings updates |
| `AccountTransactionCreateForm.tsx`, transaction `api.ts` | Explicit Quick suggestions request, optional amount for assistance, new-input invalidation, save versus suggestion distinction |
| `tools_web.py`, `infrastructure/clients/web_fetch.py` | Anonymous text reads, unsupported binary/script/login flows, blocked destinations and redirects, truncation, actual publication dates |
| `CONTEXT.md`, account forecasts, budget and Goal guides and source inspected in the 0.3.2 review | Positions versus flows, factor assessments, actual/partial/unknown data and forecast comparability |

The site now tolerates unavailable optional browser storage for search selection and sidebar width. Search highlights mount with the loaded document rather than racing asynchronous MDX content; matching retains original Unicode offsets. Active guide links expose current-page semantics, and invalid Learn URLs return a server 404. Focused state/matching tests and full Docs/Learn route checks cover these boundaries; they do not replace interactive browser acceptance.

Evidence for this extension is retained in `artifacts/docs-site-deepening-20261015/`. Earlier reports remain historical records of their own publication.

## October 15, 2026 — 0.3.2 reconciliation

Operating-guide baseline: Desktop `0.3.2`, source `52723b26c38d0d026d91d1e039a930c462fcbe4c` plus this documentation-only overlay. This pass compares the intervening source changes with the October 12 baseline, retains its established financial procedures, and adds six dedicated guides. **88 Docs pages** are included in full-site validation. Learn remains a separate collection.

| Source inspected | Current guide outcome |
| --- | --- |
| `ChatApprovalModeControl.tsx`, `proposal_models.py`, `proposals.py`, `tool_pool.py`, `analysis_runtime/service.py`, `ledger_bridge.py`, `ledger_client.py` | Three execution modes, durable preference, new/pending distinction, direct network/database execution, partial-write recovery |
| `workspace_store.py`, agents artifact routes, `ChatSourcesBrowsePanel.tsx`, `ChatCsvPreview.tsx`, `chatWorkspaceFiles.ts` | Published versus scratch files, Artifacts, original/CSV download, session deletion and backup scope |
| `NotificationsPage.tsx`, `NotificationMenu.tsx`, hooks, notification router/store, `AutomationNotificationDetails.tsx` | Filters, loaded-item read acknowledgement, favorites, snooze, deletion, source detail and Run boundaries |
| `AccountDetailPage/index.tsx`, `AccountBalanceHero.tsx`, `account_balance_history.py` | Overview/Historical Data, range, last available balance, first/last difference, sampled observations and unknown history |
| `calculateSpendingForecast.ts`, `AccountSpendingForecastPanel.tsx` | Five past/current/five future months, covered-month average, native settlement and statement-charge scope |
| `ledger_diagnostics.py`, `ledger_history_action.py` | Rehearsal, reviewed repair, balance preservation, source-bound historical interpretation |
| Memory config/service/store/publication/recovery, organization history and activity components | Durable budgets and restart recovery, published revisions and historical diffs |
| `PlanUsagePage.tsx`, `useAccountUsage.ts`, `ai_usage.py`, `config.py` | Server-configured allowance, preview catalog, account/session totals, timezone and provider boundaries |
| `DesktopBackupNotifications.tsx` and backup status types | Stage/terminal state, renderer-refresh reconnect, no whole-process recovery promise |
| `ThinkingBlock.tsx`, final-answer and attribution contracts | Publication versus capture date, excerpt interpretation, canonical final/replay |
| `chat_suggestions.py` | Retry classification, permanent input-budget failure, retained cached suggestions |
| `pf-intertemporal-planning/SKILL.md` and companion inventory | Life-cycle consumption request, explicit assumptions, separate Goal/Budget action |
| `MobilePage.tsx` | Actual Mobile entry, authenticated QR preparation, visible Coming soon layer |
| Docs route/export/image loaders, Fumadocs last-modified implementation | True 404s, correct export filenames, stable editorial dates instead of filesystem mtimes |

Changed content has explicit October 15 editorial dates; retained content takes its last committed revision date. Dates survive fresh checkouts and deployment copies. The expanded review also corrects Expense-only manual tag requirements, installment leaf-category and 3/6/12/24-period controls, subscription overdue-filter semantics, exact CSV limits, recurring-posting authority, and cross-feature lifecycle interpretation. New practical guides cover the first financial review, data/history lifecycles, and actual keyboard shortcuts. The existing Privacy Policy and in-app notice are retained; no new third-party disclosure claim is introduced here.

Source review and validation/deployment evidence live in `artifacts/docs-site-update-20261015/`. Existing dirty backend changes are preserved and excluded from publication. Compilation, HTTP acceptance, interactive browser behavior, and Electron visual acceptance remain distinct evidence boundaries.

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
| Transactions | Required category and Expense tag, optional Income tag, actual settlement capabilities, bounded queries, merchant aggregation, managed-row permissions, atomic proposal batches and revision-scoped Undo | `ledger/transactions/` |
| Categories | Current creation controls, identity/path semantics, hidden-child selection, removal/archive, move effects on allocations and historical ancestry | `ledger/categories.mdx` |
| Budgeting | First AI plan, replacements, month selector, parallel allocation caps, saved-versus-draft metrics, assumed historical denominator and forecast ownership | `ledger/budgeting/` |
| Goals | Factor health versus completeness, current library, fixed creation currency, balance inclusion, funds transfer, rebind and funded archive | `ledger/goals/` |
| Subscriptions | Date anchors, default auto-post, combined updates and pause/resume, explicit occurrence bindings, current table, unavailable FX and charge-history limitations | `ledger/subscriptions/` |
| Installments | Manual/source-linked creation, amount and fee bases, optional first payment, stable confirmation retry, future-term revisions, protected billed periods and reviewed deletion | `ledger/installments/` |
| Currency | Native/reporting/original/settled values, actual transfers, valuation, precision and historical budget migration limits | `ledger/currency/` |
| CSV imports | Size/row limits, three AI data scopes, structural confirmation effects, Amount basis, row/group readiness, raw-file expiry, recurring conflicts and partial posting recovery | `ledger/csv-imports/` |
| Automations | Server-derived access, multiple schedules, instruction drafts, frozen Runs and Attempts, online queue limits, independently persisted memory and read snapshots | `automations/` |
| Models and usage | Actual supporting slots, two visible key fields, verification and partial saves, in-flight credentials, receipt-cost scope, unknown costs, token overlap and date boundaries | `models-and-usage/` |
| Profile, desktop and mobile | Avatar limits/draft interaction, independent saves, packaged updater, window/quit distinction, companion information with pairing still covered by Coming soon | `account-and-app/` |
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
