# Vestry user-docs coverage

This matrix is the acceptance checklist for the public product documentation. A feature is covered only when the linked page explains where to find it, prerequisites, the exact workflow, the expected result, and relevant recovery paths.

## Commit-review baseline

The 2026-08-07 documentation sync used Git history rather than file timestamps alone:

- public guide content was last materially updated across `6b3ffb07` through `3ba010e8` on 2026-07-24–25; **224 later commits** were reviewed through `fc17fae2`;
- `VESTRY_TECH_ARCHITECTURE.md` was last updated by `cc9a0fac`; **299 later commits** were reviewed;
- `docs/architecture/vestry-loop.md` was last updated by `bcde66e0`; its **nine later commits** were reviewed individually;
- `reference/navigation.mdx` had one later targeted update in `80250b57`; the full product audit still used the earlier public-guide baseline so changes were not excluded merely because one navigation file moved later.

The 2026-08-13 Goals and Chat follow-up reviewed the **68 committed changes** after the `87d90084` documentation sync through `14dc506b`. It updated the public contract for unified factor/funding Goals, canonical turn/item replay, acknowledged read cursors, and the local cross-window Queue/Steer workflow. Uncommitted workspace experiments were excluded from the published product contract.

Merge-only commits, version bumps, generated-contract refreshes, and tests were compared with their owning feature commits. They are evidence that a contract shipped, but do not create a second user workflow by themselves.

## Commit-to-document reconciliation

| Change area | Commit evidence reviewed | Documentation result |
| --- | --- | --- |
| Desktop local runtime, backup, updater, observability | `db23897e`, `5c869c33`, `dfd74391`, `2646ed36`, `0bdf3b05` | Local sidecar, embedded PostgreSQL, encrypted backups, startup readiness, and consented telemetry remain covered; Desktop README now names `just vestry` as the normal development path. |
| Desktop release integrity | `08fd90bf`, `e7088087`, `995d40d4`, `56426f70`, `413cdc24` | Release runbook now records the self-hosted recovery model, serial release-critical UI tests, and the workflow-owned Apple upload timeout. These commits do not alter public product steps. |
| Providers and credentials | `3ba010e8`, `3b09ca54`, `534ad0f7`, `05504e94` | API Keys, navigation, usage, and troubleshooting now agree that xAI, Gemini, GLM / Z.ai, DeepSeek, Voyage, and Qwen can use actor-scoped encrypted credentials. |
| Profile, feedback, and supporting models | `a997a45f`, `f98790ce`, `ab095d69`, `5b1df8ad` | Profile, Chat history, Evidence, and troubleshooting now cover trusted avatar sources, multi-reason answer feedback, Decimal-safe Dream values, catalog-default model reset, valid reasoning-mode recovery, and invocation-time Memory extractor resolution. |
| Runtime compaction and recovery | `717fc9a8`, `45830ccf`, `5b13366d`, `faecfdb3`, `a99ecef8`, `bcde66e0` | Chat history now covers active-objective retention, provider-reported active context, full Evidence outside the compact model view, one pinned ledger business date, idempotent tool checkpoints, permission-frontier recovery, and visible Thinking/timeline behavior during maintenance. |
| Answer and Evidence liveness | `d7e54629`, `661a4ce9`, `c1f69a13`, `e3136376`, `447feac3`, `20cd4651`, `471aac0e`, `cb103d83`, `b7ee939f`, `a0dbedbd`, `32991e36`, `c63dda2e` | Evidence and Tool Playground guides cover explicit value bindings, duplicate-marker collapse, formula-envelope and lossy-Decimal failure states, complete typed tool results, sibling-evidence preservation, private-reference stripping, and answer-preserving claim-local verification. |
| Accounts and card payments | `0cb44ab4`, `1be54b0b`, `a8e6b4bb`, `5e9d7fa3`, `505ac377`, `516459be`, `f5b22981` | Accounts and statement guides cover reversible archive/restore, protected deletion, step-valid creation flow, persistent statement breakdowns, neutral lifecycle labels, read-before-propose card-payment options, the separate permission/approval gates, exact FX settlement, drift rejection, and idempotent history. |
| Transactions, categories, and merchant analysis | `b070834e`, `55c18467`, `e81b4b39`, `98d079aa`, `2d8a05e3`, `b84dada2`, `18e05a11` | Transaction guides cover one editor for type/currency/date/amount/direction, stale FX clearing, scoped server-side merchant aggregation, complete ranked metrics and pagination, repeated-small-charge signals, and recurring-series normalization. Categories removes obsolete drag-and-drop and records primary navigation. |
| Overview and global search | `a7ab9c76`, `c72c5985`, `5d4cb553`, `80250b57`, `40a0f1f1`, `65e1e4f2` | Overview states the canonical period contract across positions, flows, comparisons, detail routes, recent activity, and Automation preview; it also records the spending-owned activity placement and recency ordering for verified expert work. Navigation retains actor-scoped global search and primary Budgeting/Categories ownership. |
| Budgeting | `3466e491`, `5dad6237` | Pace guide now explains the batched history read, completed-month reference average, current-period projection, and read-only assumed totals. |
| Automations | `d9ee9785`, `0757c2dd`, `fbd05b59`, `1389b571`, `4d548353`, `64307e0b` | Automation guide now distinguishes idempotently provisioned starter experts from creation suggestions; existing run, attempt, permission, memory, and verified-result contracts remain current. |
| Subscriptions | `2c47f7f7`, `0f740d6e`, `c4cc84e8`, `4289c296`, `e5238a5a`, `4c0f40f4` | Subscription guides now cover typed weekly/monthly/quarterly/yearly rules, specific-day and end-of-month intent, leap-year behavior, effective-dated revisions, optimistic versions, pause intervals, canonical occurrence states/navigation, source-bound proposals/Evidence, CSV/onboarding parity, traceable auto-posts, and versioned CLI actions. |
| CSV review and resolution | `42e0caab`, `3d3c9ddc`, `408d16ca`, `5d62f931`, `deddebb0`, `02a9598b`, `54303e0b`, `7529c301`, `14bf7698`, `f73eb79d`, `13f595ad`, `956b5278` | CSV guides now cover complete typed review actions, immediate deterministic fixes, focused model escalation, pending accounts/categories, atomic transfers, exact Decimal display, semantic confirmation invalidation, model/run pinning, AI usage attribution, currency provenance, in-place session upgrades, authenticated reconnecting streams, stale/business conflicts, selective retries, and valid partial outcomes. |
| Unified Goals | `7d17e4cc`, `9bd1ff30`, `d838b680`, `5446be19`, `45da6174`, `afda61d3`, `445e81d2`, `991fdd08`, `17fb6cbe` | Goal guides now use one revisioned model that can be factor-only, funding-only, or combined; distinguish Primary/Supporting presentation from Required/Informational health effects; document current windows, boundaries, health, history, five-level priority, active-on-create behavior, separate funding bindings, composer-backed transfers, proposals, and atomic funded archive. |
| Canonical Chat and queued follow-ups | `b252727a`, `4d81fa5d`, `558ec1ba`, `0e19c40f`, `138e945c`, `bad8f5f7`, `5cb2dc56`, `9ec7807a`, `8a3a4458` | Session guides now identify canonical turn/item records as the live-and-replay transcript, describe authoritative terminal and acknowledged read-cursor behavior, and separate server history from the actor-local IndexedDB/BroadcastChannel/Web-Locks Queue/Steer workflow. |
| Tool-result completeness | `32991e36`, `c63dda2e`, `0d4d2ee5` | Evidence and Tool Playground now state that complete validated results and supporting snapshots are retained without fixed character ceilings, model-facing projection can remain bounded, internal references are stripped from public presentation, and local tool failures do not discard valid sibling Evidence. |
| Release/version/generated-only commits | release merges, `chore(release)`, `chore(api)`, `chore(contracts)`, fixture-only tests | Public changelog records the owning release once. No duplicate procedural text was added for generated files, merge commits, or version metadata. |
| Presentation-only polish | responsive width thresholds, shadows, borders, compact account-pill geometry, and release-test serialization | The current guides describe the resulting navigation, status, amount, and interaction semantics where they affect a decision. Breakpoints, shadows, borders, and test scheduling remain release notes or implementation detail rather than permanent operating steps. |

## Current product coverage

| Product area | User-facing capabilities | Documentation |
| --- | --- | --- |
| Product concepts | Deterministic ledger, Intelligence, currencies, dates, direct permissions, proposals, and derived views | `getting-started/concepts.mdx` |
| Overview | Canonical period KPIs, net worth, cash flow, spending, budget pace, recent activity, and Intelligence follow-up | `ledger/overview.mdx` |
| Vestry Intelligence | Chat workflow, prompts, model/effort choice, files, history, skills, Memory, Dream, tools, and controlled actions | `vestry-intelligence/overview.mdx` |
| Chat Evidence | Value and claim Evidence, generation-time proofs, answer-preserving verification, post-hoc replay, and source boundaries | `vestry-intelligence/evidence.mdx` |
| Sessions | Canonical live/replay turns, local Queue/Steer follow-ups, questions, permission continuation, acknowledged read state, rename, pin, archive, delete, restore, and branch history | `vestry-intelligence/chat-history-and-sessions.mdx`, `vestry-intelligence/archived-chats.mdx` |
| Accounts | Create assets, liabilities, and cards; opening snapshots; balances; currencies; archive, restore, and protected deletion | `ledger/accounts/` |
| Credit cards | Limits, statements, open forecasts, obligations, payment options, FX settlement, carry-forward, and reminders | `ledger/accounts/credit-cards.mdx`, `ledger/accounts/credit-card-statements.mdx` |
| Transactions | Period summaries, create/classify, detail editing, transfers, matching, merchant analysis, proposals, and troubleshooting | `ledger/transactions/` |
| Categories | Primary navigation, hierarchy, search, stable IDs/paths, explicit group moves, bulk actions, and dependency blocks | `ledger/categories.mdx` |
| Budgeting | Effective plans, allocations, assumptions, batched history, pace KPIs, forecasts, run-out risk, and Intelligence | `ledger/budgeting/` |
| Goals | Unified factor/funding definitions, health and availability, metric history, funding bindings and transfers, lifecycle, proposals, atomic archive, and troubleshooting | `ledger/goals/` |
| Subscriptions | Versioned schedules, pause intervals, canonical occurrences, calendar, auto-post, FX, proposals, and troubleshooting | `ledger/subscriptions/` |
| Installments | Contracts, schedules, payments, fees, statement/card exposure, auto-post, Intelligence, and troubleshooting | `ledger/installments/` |
| CSV imports | Upload, mapping, entity confirmation, semantic filters, live Intelligence Resolve, review actions, partial outcomes, import, and recovery | `ledger/csv-imports/` |
| Automations | Starter experts, creation, triggers, frozen run definitions, attempts, access, results, memory, retries, and operations | `automations/` |
| Profile and desktop | Identity, timezone, reporting currency, menu behavior, privacy controls, feedback, and encrypted backup/restore | `account-and-app/` |
| Privacy | Invited-access data handling, third-party processing, diagnostics, retention, rights, security, and contact details | `privacy/privacy-policy.mdx` |
| AI settings and credentials | Supporting-feature models, reasoning, all actor-scoped provider credentials, metered usage, and troubleshooting | `models-and-usage/` |
| Developer tools | Tool catalog, schemas, arguments, typed results, Evidence, and controlled execution | `developer-tools/tools.mdx` |
| Reference | Current navigation, owning-layer troubleshooting, release summary, and documentation/release distinction | `reference/` |

## Documentation validation contract

Before publishing a docs change:

1. verify every internal `/docs/...` target resolves to a current MDX route;
2. compare changed labels and paths with the current product source;
3. check that read, direct-permission, proposal, and ledger-write boundaries remain distinct;
4. check that local-first and provider-data statements agree with `desktop/DATA_PROCESSING.md` and current credential resolution;
5. run the docs type/content check when authorized, without substituting a production build for that check;
6. update this matrix when a commit changes a documented workflow or proves that no public workflow change was required.
