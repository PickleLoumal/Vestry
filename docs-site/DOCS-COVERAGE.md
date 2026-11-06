# Documentation coverage

The site contains **93 Docs guides** and **22 Learn lessons**. Docs and Learn have separate navigation. Docs search and Markdown/LLM exports index the Docs collection.

## Content ownership

| Area | Primary implementation references | Guide coverage |
| --- | --- | --- |
| Setup and navigation | `frontend/src/App.tsx`, `features/onboarding/CsvOnboardingFlow.tsx`, `components/layout/AppLayout.tsx` | Mounted routes, setup, account identity, settings |
| Managed AI | `vestry/infrastructure/clients/inference_transport.py`, `vestry/presentation/routers/provider_credentials.py`, `services/inference-gateway/src/index.js` | Sign-in, model availability, service errors, processing flow |
| Models and usage | `pages/AiModelsPage.tsx`, `components/settings/ChatModelSettings.tsx`, `pages/PlanUsagePage.tsx` | Defaults, saved feature settings, usage versus billing |
| Plugins, Gmail and Messages | `pages/PluginsPage/`, `vestry/plugins/gmail/`, `vestry/plugins/messages/`, `pages/ChatPage/GmailSourceDetail.tsx` | Catalog, connection, tool permissions, preview, attachments, macOS access, reading and sending policies, disconnect |
| PDF | `vestry/orchestrator/tools/pdf.py`, `vestry/runtime/skills/library/pdf/`, `components/chat-workspace/PdfPreview.tsx` | Page coverage, OCR, tables, creation, forms, viewer, publication |
| Spreadsheets | `vestry/orchestrator/tools/spreadsheets.py`, `vestry/runtime/skills/library/spreadsheets/`, `vestry/analysis_runtime/spreadsheets.py` | Cells, formulas versus cached values, recalculation, compatibility, exports |
| Chat and Evidence | `pages/ChatPage/AnswerFollowUps.tsx`, `StructuredStrategistRow.tsx`, `ThinkingBlock.tsx`, `vestry/attribution/` | Suggestions, activity, verification, saved results, partial execution |
| Accounts and financial workflows | `components/accounts/AccountLiquidityField.tsx`, account/transaction/budget/Goal pages, `vestry/vql/` | Identity, liquidity, dates, currency, plans, posting and recovery |
| Skills and Automations | `pages/SkillsPage.tsx`, Automation editor and services | Discovery, protocol previews, assigned methods, capability permissions |
| Data controls | `pages/PrivacyDiagnosticsPage.tsx`, desktop data operations, connected-service stores | Diagnostics, backup scope, reset, connection and file lifecycle |

Frontend paths above are relative to `frontend/src/` unless prefixed otherwise. Verify the owning source and mounted route before changing a user procedure. A retained component alone does not establish a supported interface.

## Editorial rules

Write for the current user journey: entry point, prerequisites, supported inputs, outcome, and relevant recovery. Keep one canonical explanation for each control and link to it from related workflows. Avoid migration narration, internal audit logs, duplicate warnings, and implementation detail that does not help the reader act.

Use explicit editorial dates on changed guides. Product release notes belong in the release history; implementation and validation evidence belongs in task artifacts. A guide can describe implemented functionality without certifying its deployment, regional availability, or installed-package acceptance.

## Validation

Run `npm run types:check` and `npm run test:unit`. Check MDX syntax, frontmatter, sidebar coverage, links and fragments, Learn targets, and source export contents. Production rendering and HTTP acceptance use `scripts/check_site.py` after an authorized build or deployment. Static checks do not establish interactive visual acceptance.
