# Vestry frontend contracts

Use the relevant surface module after reading the actual component and shared
owner. Read foundations only for the primitives being changed. Do not load the
whole frontend collection for one UI task. Cross-links identify dependencies;
follow them only when that dependency is affected.

[SKILL.md](SKILL.md) owns scope, authorization, and validation. Current session
instructions and named repository contracts take precedence. A specific surface
contract governs its explicit exception to a general visual default. Historical
examples and review checklists do not override those contracts.

| Surface | Module and useful sections |
| --- | --- |
| Shared cards, dialogs, buttons, typography, icons, copy | [Foundations](frontend-foundations.md): Surfaces, Typography, Shared-component rules, Icon policy |
| Login, desktop shell/sidebar/tabs, Overview, Goals, Budget | [Workspaces](frontend-workspaces.md): Page architecture and the named page |
| Selection, categories, cascade/scroll behavior, toolbar | [Selection](frontend-selection.md): Selection language, Category picker, Toolbars |
| Transaction composer, transfer, date/calendar, journal, suggestion pills | [Transactions](frontend-transactions.md): named composer/picker/date section |
| CSV mapping, confirm stages, queue and detail sidebar | [CSV](frontend-csv.md) |
| Model/effort picker, Profile, Dream, Automations, AI usage, diagnostics | [Settings](frontend-settings.md): named surface |
| Account tables, repayment, physical cards, empty states | [Accounts](frontend-accounts.md): Account detail, Accounts KPI/card section, Empty states |
| Screenshot refinement and visual acceptance | [Validation](frontend-validation.md) |
| Chat answers, Working timeline, citations, Evidence L1/L2 | [Chat experience](chat-experience.md) |

Fix the shared owner when several states drift. Preserve the exact icon,
component, label, and interaction the user identifies. Keep current screenshots
or measured geometry as acceptance evidence; static checks do not prove rendered
parity. Stop tuning when the requested relationship is correct.

When a durable design change is authorized, replace the superseded rule in its
owning module. Avoid appending another competing version to this index or a
checklist. Product-surface facts here must be checked against current source
when changing that surface; the skill is not proof of runtime state.
