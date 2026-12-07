export type ChangeType = 'Highlights' | 'Added' | 'Changed' | 'Fixed' | 'Security'

export interface ChangeItem {
  title: string
  description: string
}

export interface ChangeGroup {
  type: ChangeType
  items: ChangeItem[]
}

export interface ChangelogEntry {
  version: string
  date: string
  tags: string[]
  title: string
  description: string
  groups: ChangeGroup[]
  link?: {
    text: string
    url: string
  }
}

const item = (title: string, description: string): ChangeItem => ({ title, description })

const group = (type: ChangeType, items: ChangeItem[]): ChangeGroup => ({ type, items })

const release = (
  version: string,
  date: string,
  tags: string[],
  title: string,
  description: string,
  groups: ChangeGroup[]
): ChangelogEntry => ({ version, date, tags, title, description, groups })

/**
 * Product-only release history.
 *
 * Every entry is reconstructed from the exact previous-tag-to-current-tag Git
 * range. Tags without a stable, user-visible product change are intentionally
 * omitted. Mixed tags include only the product changes that reached users.
 */
export const CHANGELOG_DATA: ChangelogEntry[] = [
  release(
    '0.1.0',
    'May 27, 2026',
    ['Core', 'Chat UI', 'Quant', 'Memory'],
    "Introducing Vestry",
    "Vestry brings accounts, transactions, budgets, Goals, subscriptions, installments, and credit-card statements into one multi-currency ledger. You can enter transactions manually or prepare financial changes in Chat, review the affected values, and approve them before they are applied. Quant provides net-worth, cash-flow, spending, runway, and account-activity views with inspectable inputs and formulas. Chat supports account mentions, web research, model selection, saved conversations, and branches, with separate views for answers, facts, and sources. Memory and Dream preserve personal context that you can review and edit. Profile settings, hierarchical categories, tags, and reporting currency let you organize the workspace around your finances, while account permissions keep records and conversations scoped to their owner.",
    [
      group('Highlights', [
        item(
          'One financial system of record',
          'Accounts, transactions, categories, subscriptions, installments, goals, and budgets now share one multi-currency journal. Balances, FX, transfers, and reconciliation follow the same accounting rules wherever they appear.'
        ),
        item(
          'Chat over live financial data',
          'Ask about the financial data already in your workspace, compare scenarios, or bring in current web research when it is enabled. When an answer leads to a change, Vestry can prepare it for review without taking you out of the conversation.'
        ),
        item(
          'Answers with inspectable evidence',
          'Important figures stay connected to the facts, sources, and calculations behind them. You can inspect that evidence from the answer, and Vestry checks the connections again before the final response is published.'
        ),
        item(
          'A personal financial memory',
          'Memory and Dream profiles preserve preferences, goals, and useful personal context between conversations. These records remain private to the signed-in workspace and can be reviewed or changed as your situation evolves.'
        ),
        item(
          'Quant analysis built from the ledger',
          'Quant turns the same journal into net-worth, cash-flow, runway, spending, resilience, and account-activity views. Formula details and cited inputs make the analysis inspectable instead of presenting a number without its construction.'
        ),
        item(
          'Review before Vestry changes your finances',
          'Chat can prepare transactions, subscriptions, budgets, installments, and other ledger changes, but it cannot silently apply them. Each write becomes a proposal with the affected records and values visible before approval.'
        ),
        item(
          'A workspace for every recurring commitment',
          'Subscriptions, installment plans, credit-card statements, budgets, and savings goals each have a dedicated workspace while remaining connected to the journal entries that fund or settle them.'
        ),
      ]),
      group('Added', [
        item(
          'Accounts hub and account activity',
          'Accounts are grouped by financial role and open into a detail workspace with balances, recent activity, trend periods, editable identity, and a direct path into AI-assisted bookkeeping.'
        ),
        item(
          'Manual and AI-assisted transaction entry',
          'Create ordinary income, expenses, and transfers through a focused form, or describe a transaction in one sentence and review the parsed amount, account, category, date, and direction before saving.'
        ),
        item(
          'Full transaction editing',
          'Transaction details can update the date, amount, description, account, category, tags, and other supported fields. Future-dated entries remain visible in the period where they belong.'
        ),
        item(
          'Hierarchical categories',
          'Categories support ordered parent and leaf relationships instead of one flat list. Transaction and budget workflows use stable category identity, allowing the same leaf name under different parents without mixing their financial history.'
        ),
        item(
          'Tag-scoped journal views',
          'Business and personal activity can be separated with normalized tags and inclusion rules, while journal views and Quant analysis keep the requested scope intact.'
        ),
        item(
          'Subscription management and calendar',
          'Create and edit recurring charges with cadence, amount, account, category, tags, icon, and auto-post behavior. A calendar view shows upcoming charges and currency totals alongside the subscription list.'
        ),
        item(
          'Installment schedules and settlement',
          'Installment plans include frequency-aware schedules, fees, remaining obligations, previews, and confirmation snapshots. Settlement proposals show what will post before the plan is marked paid.'
        ),
        item(
          'Credit-card profiles and statement facts',
          'Credit cards carry network identity, statement settings, installment exposure, and account-specific metadata. Statement reads derive charges and payment context from the ledger instead of a separate card balance model.'
        ),
        item(
          'Scoped monthly budgets',
          'Budget plans allocate monthly amounts to categories or tags and derive weekly and daily guidance from the editable month. Diagnostics can identify pressure points and prepare a reallocation for review.'
        ),
        item(
          'Account-backed savings goals',
          'Savings goals link to real accounts and progress through ledger transfers rather than synthetic earmarks. Goal views can compare the target with actual linked balances and prepare funding actions.'
        ),
        item(
          'Account mentions in Chat',
          'Type @ to bring a specific account into a question. Mentions preserve their position in the message and scope the relevant account preview and Quant analysis to that account.'
        ),
        item(
          'Conversation history and branches',
          'Chat sessions persist messages, tool activity, approvals, titles, and the active branch. You can return to earlier work, regenerate from a previous point, and continue from the selected branch without merging incompatible histories.'
        ),
        item(
          'Automatic conversation titles',
          'New conversations receive a short generated title in the sidebar, with a deterministic fallback and a visible pending-to-ready transition while the title is being prepared.'
        ),
        item(
          'Ask-user-question cards',
          'When Vestry needs one missing decision, it can pause the active response and ask a focused question in the transcript. The answer resumes the same strategist message instead of creating a disconnected run.'
        ),
        item(
          'Approval-based financial actions',
          'Related ledger writes are grouped into one reviewable proposal with editable values and explicit approve or reject actions. Approval state persists across reconnects and failed continuation attempts.'
        ),
        item(
          'Answer, Facts, and Sources views',
          'Completed responses separate the narrative from extracted financial facts and external sources. You can inspect the evidence without losing your reading position in the answer.'
        ),
        item(
          'Formula transparency',
          'Quant can attach readable formulas and input values to calculated metrics. Calendar-aware periods, month-to-date comparisons, and quarter budget comparisons make it clear which dates a result covers.'
        ),
        item(
          'Runway and spending guidance',
          'Runway distinguishes stable income from net burn, while spending guidance exposes the inputs used for daily allowance and risk. Shock percentages and deep-scan windows are normalized before results reach the interface.'
        ),
        item(
          'Account-specific Quant analysis',
          'Open an account to see activity derived from its journal postings, including selected-period movement and comparison context, rather than statistics reconstructed from the currently loaded transaction rows.'
        ),
        item(
          'Professional skills and travel analysis',
          'A discoverable Skills page extends Chat with structured financial, investing, budgeting, citation, and affordability workflows. Travel tools compare budget, recovery, and scenario trade-offs using assumptions you can inspect.'
        ),
        item(
          'Personal skill controls',
          'The Skills workspace lists the protocols available to Chat and lets each signed-in user control which optional capabilities can be loaded for their conversations.'
        ),
        item(
          'Read-only Tool Playground',
          'Configuration includes an authenticated playground for inspecting financial tool schemas, entering arguments, running eligible read-only tools, and reviewing their summary, facts, and raw result. Write, destructive, interactive, and session-bound tools remain blocked with an explicit reason.'
        ),
        item(
          'Provider and model choice',
          'Choose between supported Gemini, DeepSeek, xAI, and Grok profiles from the composer. Each integration preserves streaming reasoning, tool calls, continuation, and model-specific usage behavior.'
        ),
        item(
          'Optional web search',
          'Web search can be enabled when a question needs current information. Gemini search, Scout grounding, and ordinary web results enter the same source and citation presentation as financial facts.'
        ),
        item(
          'Feedback tied to real outcomes',
          'Thumbs feedback records the answer and validated success context needed to improve retrieval and future responses, rather than storing an isolated rating with no conversation context.'
        ),
        item(
          'Memory Manager',
          'Review, edit, and remove saved memories from a dedicated workspace. Memory combines short-lived conversation context, retrieved personal facts, and opt-in curated narratives without treating remembered text as verified financial evidence.'
        ),
        item(
          'Dream profiles and revision history',
          'Dream synthesizes a user-owned financial profile from approved personal context and supporting transaction evidence. Manual runs show progress, can be canceled, and preserve evidence and merge details for later review.'
        ),
        item(
          'Profile, reporting currency, and avatar settings',
          'A signed-in user can manage profile details, avatar, and reporting currency. The selected currency flows into ledger responses, account views, and Overview metrics instead of changing only a frontend label.'
        ),
      ]),
      group('Changed', [
        item(
          'Ledger-native calculations',
          'Net worth, cash flow, runway, spending summaries, and account activity now derive from journal postings instead of browser-side reconstruction or legacy finance adapters.'
        ),
        item(
          'One multi-currency journal',
          'The product moved away from split legacy ledgers to one durable journal. Transfers keep both sides of the movement, FX writes capture reporting values, and settlement differences can be represented instead of silently discarded.'
        ),
        item(
          'Reconciliation and system accounts',
          'Ledger reconciliation uses explicit targets and rejects invalid matches. System accounts and exclusion flags keep balancing entries and out-of-scope balances from being mistaken for ordinary spending.'
        ),
        item(
          'Streaming from question to final answer',
          'Questions now stream reasoning, tool activity, facts, references, and answer text as they happen. Stopping a response cancels the active request instead of leaving an unseen run writing into the session.'
        ),
        item(
          'One verification path',
          'Financial facts from tools, Quant, market snapshots, and generated formulas use the same extraction and citation checks. The verifier checks number-to-fact binding before the answer is presented as complete.'
        ),
        item(
          'Persistent tool results and continuation',
          'Tool results and permission decisions remain attached to the conversation so a reconnect or approval does not require Vestry to repeat completed work. Deferred tools can be discovered when needed without loading every capability into every prompt.'
        ),
        item(
          'A desktop-first workspace shell',
          'Navigation, account views, Chat history, settings, and financial pages were consolidated into a consistent desktop workspace. The collapsible rail keeps account access and session search available while leaving more room for the active financial view.'
        ),
        item(
          'Consistent financial presentation',
          'Money, currency totals, account identity, category icons, charts, tabs, loading states, and empty states now follow shared patterns across Accounts, Transactions, Subscriptions, Installments, Budgeting, and Quant.'
        ),
        item(
          'A calmer Chat reading model',
          'The composer, transcript, Thinking activity, facts, sources, and tool results use coordinated scrolling. New activity follows the run when appropriate without repeatedly pulling the reader away from an earlier part of the answer.'
        ),
      ]),
      group('Fixed', [
        item(
          'Stale streams stop cleanly',
          'Starting a new request or leaving an active session cancels the previous stream so late events cannot overwrite the current conversation.'
        ),
        item(
          'Approvals resume the full conversation',
          'A tool permission decision resumes with the complete Chat turn and persisted history, preventing approved work from losing its question, tool output, or answer continuation.'
        ),
        item(
          'Proposal conflicts recover safely',
          'When a proposal changes before approval, Chat refreshes the latest version and preserves an actionable card instead of treating every conflict as an unrecoverable failure.'
        ),
        item(
          'Gemini financial tools stay available',
          'Vestry adapts supported financial tool inputs to the forms Gemini accepts, preventing otherwise valid capabilities from disappearing or failing before they run.'
        ),
        item(
          'Reasoning activity remains readable',
          'Thinking rows deduplicate repeated events, preserve elapsed time, and complete with the correct label and shimmer state instead of stalling or exposing raw internal fragments.'
        ),
        item(
          'Reporting currency stays consistent',
          'Overview cards, transaction responses, account totals, and Quant requests use the saved reporting currency instead of silently falling back to a different display basis.'
        ),
        item(
          'Budget scope and category depth agree',
          'Budget calculations normalize business tags and accept the intended category depth, preventing valid recurring charges or scoped plans from being omitted.'
        ),
        item(
          'Transaction dates persist correctly',
          'Edited dates are saved to the ledger and future-dated rows appear in the correct period instead of vanishing after an edit.'
        ),
        item(
          'Quant periods use calendar boundaries',
          'Deep scans, month-over-month comparisons, month-to-date metrics, and quarterly budget views use calendar-aware windows rather than approximate day counts.'
        ),
        item(
          'Travel tables render as native results',
          'Affordability and scenario tables appear as structured Chat artifacts instead of broken Markdown or unformatted tool output.'
        ),
        item(
          'Account mentions survive restoration',
          'Inline account mentions preserve their identity and exact placement after session replay, regeneration, and permission continuation.'
        ),
        item(
          'Session titles and history recover',
          'Automatic titles, selected sessions, branch history, and pending question cards restore without duplicating stale activity or returning to the wrong conversation.'
        ),
      ]),
      group('Security', [
        item(
          'User-scoped data boundaries',
          'Authentication, ledger access, Memory, profiles, avatars, sessions, and proposals are isolated by signed-in owner so one user cannot read or change another user’s workspace.'
        ),
        item(
          'Cookie-based signed-in sessions',
          'The product uses server-managed sessions for authenticated workspace access, with profile and ledger ownership checked again on protected reads and writes.'
        ),
        item(
          'Private Memory and Dream evidence',
          'Memory records, Dream profiles, supporting evidence, and model-generated revisions require the current user and cannot be retrieved through another workspace identity.'
        ),
        item(
          'Authenticated financial tools',
          'Tool permissions, proposal resumes, market reads, and account access carry the current user identity through execution instead of trusting identifiers supplied by the interface.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.1',
    'May 27, 2026',
    ['Transactions', 'Frontend'],
    "Subscription billing calendars",
    "Subscription calendars now calculate billing dates from each subscription's recurrence rules. Automatic posting can catch up on missed occurrences while recognizing charges already recorded. Paid, upcoming, and overdue states are matched against ledger activity, including older entries, so the calendar reflects the payments in your transaction history.",
    [
      group('Changed', [
        item(
          'Recurrence-anchored schedules',
          'Subscription calendar dates are anchored to each subscription’s real recurrence instead of an editable next-date guess. Auto-post can backfill missed anchored occurrences while deduplicating charges already represented by the subscription reference.'
        ),
        item(
          'Ledger-derived status',
          'Paid, upcoming, and overdue states are derived from matching ledger activity by source reference, merchant description, amount, currency, account, and subscription charge identity, so the calendar agrees with recorded transactions even for older entries.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.5',
    'May 27, 2026',
    ['Frontend', 'Transactions'],
    "Subscription icons",
    "Subscription icons now persist across forms, cards, lists, details, timelines, and calendars. Busy billing days show a stack of service icons, with initials for services without artwork. Matching has been improved for more services, and long selection lists now scroll within the available space.",
    [
      group('Added', [
        item(
          'Persistent source icons',
          'Subscription records retain source URLs and resolved App Store artwork or favicon identity so forms, cards, lists, details, timelines, and calendar cells show the same service across sessions.'
        ),
        item(
          'Calendar-first service icons',
          'Busy billing days use a stack of recognizable service marks, with deterministic initials when no curated or source icon is available.'
        ),
      ]),
      group('Fixed', [
        item(
          'Better icon matching and picker scrolling',
          'Domain-first and token-bounded matching recognizes more AI, collaboration, streaming, education, gaming, and VPN services without broad substring false positives. Long shared selection lists now scroll within the available viewport.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.6',
    'May 28, 2026',
    ['Core', 'API'],
    "Faster Quant queries",
    "Quant category analysis now loads categories once per scan, reducing repeated database requests when reviewing many transactions. Ledger and Memory connections use settings suited to local or hosted workspaces. Concurrent sign-in refreshes also share one account lookup, reducing duplicate requests and stale profile updates during startup.",
    [
      group('Changed', [
        item(
          'Faster Quant category analysis',
          'Deep scans load the ledger’s category set once instead of performing one hosted database lookup for every returned row, removing the dominant high-latency step from category-based analysis.'
        ),
        item(
          'Database profiles match their environment',
          'Ledger and Memory connections now share explicit local, hosted, and custom profiles. Local connections keep prepared-statement caching, while hosted transaction poolers use compatible settings.'
        ),
      ]),
      group('Fixed', [
        item(
          'Duplicate session checks are collapsed',
          'Concurrent authentication refreshes share one in-flight profile request, avoiding repeated account lookups and stale updates during application startup.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.7',
    'May 29, 2026',
    ['Chat UI', 'Transactions'],
    "Subscription editing in Chat",
    "You can now find subscriptions and propose changes from Chat. Approval cards show the affected subscription and updated values before you apply them. Names resolve to existing ledger records, repeated results are deduplicated, and pause or resume actions update the subscription's status. Invalid references return an error that identifies the problem.",
    [
      group('Added', [
        item(
          'Subscription search and change tools',
          'Chat can locate subscriptions with Unicode, Chinese, Latin-token, and fuzzy matching, then group up to ten create, update, pause, resume, or delete actions behind one approval.'
        ),
        item(
          'Subscription proposal cards',
          'Before applying a change, Chat shows the affected subscription, action type, before-and-after values, and editable fields in the permission flow. Partial edits accumulate without discarding an earlier change.'
        ),
        item(
          'Names resolve to ledger records',
          'A proposed subscription can refer to an account or category by its visible name; Vestry resolves it to the correct ledger record before constructing the change.'
        ),
      ]),
      group('Fixed', [
        item(
          'Stable subscription names and deduplication',
          'Active records no longer appear twice, and proposal cards consistently show user-facing names instead of internal identifiers.'
        ),
        item(
          'Pause and resume own subscription status',
          'Subscription updates no longer expose a second active toggle. Pause and resume are explicit actions, keeping approval copy and resulting state unambiguous.'
        ),
        item(
          'Invalid references fail clearly',
          'Blank accounts, categories, malformed subscription identifiers, unsupported fields, and invalid amounts or dates are rejected with actionable feedback before approval.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.8',
    'May 29, 2026',
    ['Architecture', 'Strategist'],
    "Financial answer verification",
    "Financial quantities now use the same extraction and comparison rules in tool results, verification, and final answers. Chat also receives consistent definitions for the full intended financial toolset, improving how it selects capabilities and checks the figures returned by them.",
    [
      group('Changed', [
        item(
          'Shared number verification',
          'Financial quantities use the same extraction and comparison rules across tool output, verification, and final answers.'
        ),
        item(
          'Complete financial capabilities',
          'Chat receives consistent definitions for the full intended financial toolset instead of an incomplete or mismatched selection.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.9',
    'May 29, 2026',
    ['Chat UI', 'Transactions'],
    "Subscription approval cards",
    "Subscription approval cards now bring the service, next due date, amount, billing cadence, account, category, and tags into one compact layout. Changed values appear inline with their previous values, and the proposal status sits beside the approval controls so you can review the change before deciding.",
    [
      group('Changed', [
        item(
          'Focused proposal presentation',
          'A branded service card places the next due date, subscription name, amount and cadence, account, category, and tags in one scan path. Changed values appear inline, including struck previous amounts and before-to-after facts, while group status sits beside the final decision controls.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.10',
    'May 30, 2026',
    ['Chat UI', 'Streaming'],
    "Chat session recovery",
    "Active Chat responses now continue across navigation and reconnects, including their tool activity and proposals. Switching conversation history keeps each conversation's events and follow-ups separate. New sessions appear in the sidebar as soon as work begins, so you can return to a running conversation before its answer is complete.",
    [
      group('Fixed', [
        item(
          'Session continuity',
          'Streaming now stays with a resident session actor, so route changes no longer interrupt an active turn or orphan its tool and proposal events.'
        ),
        item(
          'Running turns cannot attach to another session',
          'Replay cursors and in-flight buffers are scoped by conversation, preventing a history selection from receiving the events or follow-up intended for another active Chat.'
        ),
        item(
          'Active conversations appear immediately',
          'A session is registered when its turn begins, allowing the history sidebar to show running work before the final answer has completed.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.11',
    'May 30, 2026',
    ['Strategist', 'Quant'],
    "Financial citations",
    "Financial citation checks now cover Quant, web research, widgets, tools, and final answers. Figures retain their units and financial scope, related facts are grouped for inspection, and repeated facts appear once. Uncited financial numbers are flagged, making it easier to distinguish supported values from claims that still need evidence.",
    [
      group('Changed', [
        item(
          'End-to-end citation enforcement',
          'Derived financial claims must retain the facts and calculation context required for verification and display. Quant tools give the model a facts-only view while the interface retains the complete result.'
        ),
        item(
          'Financial facts use complete units and scope',
          'Net worth, assets, liabilities, liquidity, runway, spending simulations, market change, valuation, volatility, exchange rates, and research price breakdowns carry the unit, currency, and scenario identity needed to bind the right number.'
        ),
        item(
          'Evidence lists group related facts',
          'The Chat evidence panel groups facts by their financial scope and aligns numeric values for comparison, while preserving a simple list when only one scope exists.'
        ),
      ]),
      group('Fixed', [
        item(
          'Repeated facts no longer multiply',
          'Equivalent facts are canonicalized before they enter the answer context, preventing repeated tool calls from creating duplicate evidence rows.'
        ),
        item(
          'Uncited financial numbers are flagged',
          'The verifier identifies fact-backed numbers written without a citation marker so the answer can expose the attribution issue instead of presenting the value as fully supported.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.12',
    'May 30, 2026',
    ['Chat UI', 'Foundation', 'LLM'],
    "Finance and investing skills",
    "Chat can now discover a larger catalog of finance and investing skills and show which skills are active. Skills provide guidance while the available tools remain accessible. Saved activity is carried into conversation context, and cash-flow requests support more flexible date ranges. This release also improves restored sessions, Gemini streaming defaults, and recognition of fact markers in model responses.",
    [
      group('Added', [
        item(
          'Finance and investing skills',
          'The skill catalog now includes professional analysis, valuation, portfolio, market, and personal-finance workflows.'
        ),
        item(
          'Adaptive skill discovery',
          'Relevant skills remain discoverable without shrinking the available tool set or overloading every prompt.'
        ),
        item(
          'Visible skill activation',
          'The Thinking timeline reports how many relevant skills were loaded for the turn, making specialized finance and investing guidance visible without exposing its internal protocol text.'
        ),
      ]),
      group('Changed', [
        item(
          'Saved activity as conversation context',
          'Longer sessions rebuild model context from the saved Chat activity stream, keeping prior tool work and answers available without relying on a separate transcript representation.'
        ),
        item(
          'Flexible cash-flow range requests',
          'Quant accepts the supported cash-flow month naming used by Chat and the interface, preventing a valid requested range from falling back to the default window.'
        ),
        item(
          'Skills advise rather than restrict tools',
          'A loaded skill can recommend the capabilities appropriate to its workflow without removing other tools the conversation may still need, and skill activation does not leak into unrelated later turns.'
        ),
      ]),
      group('Fixed', [
        item(
          'Cleaner restored sessions',
          'Chat history no longer flashes the welcome state, and fact markers tolerate the Markdown variations produced by supported models.'
        ),
        item(
          'Updated Gemini streaming defaults',
          'Gemini streaming uses the current Flash profile and preserves tool-compatible output behavior.'
        ),
        item(
          'Fact markers tolerate model formatting',
          'Cited facts remain attached when a supported model wraps or spaces the reference token differently in Markdown.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.16',
    'May 31, 2026',
    ['Chat UI', 'Transactions'],
    "Conversation and branch restoration",
    "Returning to a saved conversation now restores the selected branch, active work, and context from long sessions. Replayed events appear once, preserving the order of the conversation. Subscription views have also been aligned so their controls and state remain consistent as you navigate away and return.",
    [
      group('Fixed', [
        item(
          'Active conversation recovery',
          'Restored history keeps the active branch and avoids duplicating replayed events after reconnect or reload.'
        ),
        item(
          'Replay events appear only once',
          'Restoring a saved session reconciles live and persisted activity before rendering it, so an answer, tool result, or approval does not appear twice when Chat reconnects.'
        ),
        item(
          'Long-session context',
          'Extended conversations retain the context needed to continue subscription and ledger workflows.'
        ),
        item(
          'Subscription interface consistency',
          'Subscription cards and detail flows stay aligned with the latest stored record after a Chat-driven change.'
        ),
        item(
          'Active branch survives history restoration',
          'Returning to a branched conversation restores the selected continuation rather than silently placing the user on a superseded answer path.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.17',
    'May 31, 2026',
    ['Core', 'Memory', 'Security'],
    "Account data isolation",
    "Proposals, ledger changes, profiles, Memory, and Dream now use the signed-in account's ownership rules consistently. Memory searches and edits resolve the current user from the authenticated workspace. Profile images and file operations also check ownership before reading or replacing content, keeping each account's financial and personal records separate.",
    [
      group('Security', [
        item(
          'Private proposals',
          'Proposal reads and writes are rejected before execution when they do not belong to the signed-in user.'
        ),
        item(
          'User-owned ledger and profile operations',
          'Ledger mutations, product authentication, profiles, avatars, Memory, and Dream data share one user-owned service boundary.'
        ),
        item(
          'Private Memory reads and writes',
          'Memory search, creation, updates, and deletion require the current workspace identity rather than accepting a user supplied by the request body.'
        ),
        item(
          'Protected files and profile media',
          'Profile and avatar operations validate ownership and constrain file access before reading or replacing user media.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.18',
    'Jun 03, 2026',
    ['Transactions', 'Frontend', 'Quant'],
    "Credit-card statements and budget pace",
    "Credit-card statements now track closing, payment, and their underlying charges. You can inspect statement breakdowns, review minimum-payment rules, and record payments through the statement flow, including payments during an open cycle. Monthly budgets show calendar-aware spending pace, a changing daily allowance, and run-out risk. This release also improves subscription previews and fixes duplicate payment effects from credits or late transfers, repeated fixed expenses, and differences between statement activity and ledger totals.",
    [
      group('Highlights', [
        item(
          'Credit-card statement lifecycle',
          'Statements now derive charges, payments, carried balances, minimum payments, due state, and the open cycle from ledger activity. A payment changes the statement it actually belongs to instead of only reducing a surface-level balance.'
        ),
        item(
          'Budget pace and run-out risk',
          'Budgeting now shows a daily allowance, days remaining, current pace, and estimated run-out timing based on actual spending. This makes it easier to distinguish a temporarily high day from a plan that is genuinely at risk.'
        ),
      ]),
      group('Added', [
        item(
          'Statement payment flow',
          'Users can review and pay an open or closed statement through a funding-to-card transfer without double-counting prior payments.'
        ),
        item(
          'Subscription preview',
          'Calendar and list interactions open a compact preview with cadence, next charge, linked account, paid totals, and recent matches.'
        ),
        item(
          'Statement amount breakdown',
          'Each cycle explains the previous balance, new charges, payments and credits, carried amount, and remaining balance. Charges and payments are grouped with their own counts and subtotals for easier review.'
        ),
        item(
          'Minimum-payment rules',
          'Credit-card profiles can use a fixed minimum or the issuer-default remaining amount. The statement exposes the applicable minimum alongside the full amount still owed.'
        ),
      ]),
      group('Changed', [
        item(
          'Statement status follows ledger facts',
          'Statement progress, timeline nodes, subtotals, and payment state come from the recorded ledger lifecycle instead of amount guesses made in the interface.'
        ),
        item(
          'Open-cycle payments use the statement flow',
          'The current open cycle is represented as a payable statement instead of a separate headline balance. Vestry refreshes the live cycle before payment and refuses reconciliation while the cycle is still open.'
        ),
        item(
          'Dynamic daily allowance',
          'Today’s budget compares actual spend with the amount remaining per calendar day, not the original monthly total divided by a fixed number of days.'
        ),
      ]),
      group('Fixed', [
        item(
          'No double payment after credits or late transfers',
          'Statement payment uses the larger of dated inflows and explicit statement payments as the paid baseline, preventing an open or late-paid cycle from being settled twice.'
        ),
        item(
          'Fixed expenses no longer repeat every day',
          'Monthly pace and run-out estimates treat front-loaded fixed expenses consistently instead of projecting the same fixed charge as recurring daily spend.'
        ),
        item(
          'Statement activity matches ledger totals',
          'Reconciliation transfers are excluded from charge rows, and statement views refresh after transaction changes so subtotals and status agree with the latest ledger.'
        ),
        item(
          'Curated subscription icons win',
          'Recognized services such as Apple Music and OpenAI use the intended app identity even when an older stored icon would otherwise override the match.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.19',
    'Jun 10, 2026',
    ['Savings', 'Chat UI', 'Transactions'],
    "Quantified Goals and conversation replay",
    "Chat can now prepare quantified Goals with the current financial values needed to review a proposal. An account category matrix provides another way to inspect activity, and budget-plan reviews show more allocation detail. Saved conversations restore tool activity, approvals, and the active branch. Transaction entry, matching defaults, and subscription navigation have also been updated, with fixes for reconciliation dialogs, history filters, financial tables, and statement progression. Sessions and ledgers remain scoped to the signed-in user.",
    [
      group('Added', [
        item(
          'AI-assisted quantified goals',
          'Goal proposals capture the current metric, target, progress, and supporting account context before approval.'
        ),
        item(
          'Account category matrix',
          'Account views can drill into category composition with ratios and a layout designed for comparison.'
        ),
        item(
          'Event-based transcript replay',
          'Chat sessions rebuild from saved activity so completed work and approval state survive navigation and reload.'
        ),
        item(
          'Current values captured with goal proposals',
          'A proposed target includes a snapshot of the metric at proposal time, making the displayed progress and current-versus-target comparison stable during review.'
        ),
      ]),
      group('Changed', [
        item(
          'Richer budget-plan review',
          'Budget proposals expose diagnostics, guardrails, and editable allocation details before a plan is accepted.'
        ),
        item(
          'Clearer transaction entry',
          'Quick-add controls and ledger rows use a denser hierarchy with more predictable actions.'
        ),
        item(
          'Better transaction matching defaults',
          'AI-assisted bookkeeping uses stronger defaults when matching descriptions and amounts, reducing unnecessary questions while still pausing when confidence is insufficient.'
        ),
        item(
          'Simpler subscription workspace',
          'Subscription lists and details reduce decorative structure and emphasize the schedule, payment identity, and actions users need most often.'
        ),
      ]),
      group('Fixed', [
        item(
          'Reconcile dialog opens without a render loop',
          'Opening balance reconciliation on a non-credit-card account no longer repeatedly resets its internal state or destabilizes dialog focus.'
        ),
        item(
          'Stable history filters and financial tables',
          'Session-history filtering and generated table layouts remain usable when there are many results or wider financial values.'
        ),
        item(
          'Reliable session hydration',
          'Restoring a conversation no longer leaves the session in a permanent loading state.'
        ),
        item(
          'Statement timeline progression',
          'Settled credit-card statements advance to the correct lifecycle state.'
        ),
      ]),
      group('Security', [
        item(
          'Per-user sessions and ledgers',
          'Every read, write, session-history request, and financial-data request enforces the signed-in owner.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.20',
    'Jun 14, 2026',
    ['Chat UI', 'Quant', 'Frontend'],
    "GLM support and financial tools",
    "GLM is now available for supported reasoning workflows, alongside dedicated tools for reading each major part of the ledger. Chat shows skill activity and conversation token usage and cost, and adds financial psychology skills. Financial reviews now include standalone installment approvals, card carry-forward controls, budget allocation mixes, and statement timeline markers. Login, monthly budget pace, and evidence displays have been refined, with fixes for longer questions, authentication refreshes, merchant follow-ups, recent-spending sources, and overlapping tables.",
    [
      group('Highlights', [
        item(
          'Dedicated ledger read tools',
          'Chat can retrieve recent spending, account summaries, subscription summaries, card statement previews, and upcoming payments through dedicated read paths. Amounts become cited facts so the final answer can point back to the exact ledger result.'
        ),
        item(
          'GLM reasoning support',
          'GLM joins the model picker with supported thinking controls and correct continuation through tool calls.'
        ),
      ]),
      group('Added', [
        item(
          'Skill and usage visibility',
          'The working timeline identifies activated skills and reports the cost and token usage of a run.'
        ),
        item(
          'Financial psychology skills',
          'The Skills catalog adds structured workflows for behavioral and decision-making questions alongside accounting, planning, and investing capabilities.'
        ),
        item(
          'Standalone installment approvals',
          'Installment schedule proposals render as focused approval cards instead of being mixed into unrelated tool output.'
        ),
        item(
          'Credit-card carry-forward controls',
          'Account settings expose card identity, statement carry behavior, and the balances used by the next statement.'
        ),
        item(
          'Budget allocation mix',
          'Budget planning includes a clearer allocation table for comparing category amounts and shares.'
        ),
        item(
          'Statement timeline markers',
          'Credit-card account views gain a reusable timeline marker that distinguishes the current point, due date, completed payment, and upcoming statement stages.'
        ),
      ]),
      group('Changed', [
        item(
          'A calmer login experience',
          'Authentication uses a focused, step-based layout with consistent restoration and error states.'
        ),
        item(
          'Readable financial evidence',
          'Cited facts, per-currency subtotals, Markdown tables, lists, and inline generated tables have more stable spacing and metadata.'
        ),
        item(
          'Monthly budget pace as a focused card',
          'Budgeting separates pace, daily allowance, remaining days, and run-out context into one reusable summary instead of scattering the same calculation across several surfaces.'
        ),
      ]),
      group('Fixed', [
        item(
          'Longer questions and stable auth refresh',
          'Chat accepts longer user requests, and a delayed session refresh can no longer overwrite the current signed-in user.'
        ),
        item(
          'Merchant follow-ups use bookkeeping matches',
          'Questions about a merchant or item, such as a restaurant or purchase description, reuse the transaction matcher instead of requiring an exact ledger label.'
        ),
        item(
          'Recent spending keeps its evidence',
          'Spending facts retain category, period, currency, and source metadata when they pass through Chat, so the hover detail can explain the displayed total.'
        ),
        item(
          'Financial tables do not overlap',
          'Markdown lists, wide tables, and inline generated tables calculate more stable widths so long labels and currency amounts remain readable.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.21',
    'Jun 16, 2026',
    ['Frontend', 'Transactions'],
    "Credit-card identity editing",
    "You can now edit supported card identity fields and clear optional network or display information. Account and transaction proposals show the same network mark and masked account identity as the rest of the workspace. GLM also uses the Z.ai provider identity in the model picker and active conversation.",
    [
      group('Changed', [
        item(
          'Editable card network details',
          'Users can update supported card identity fields even when some optional metadata is unavailable.'
        ),
        item(
          'Card identity in proposals',
          'Transaction and account proposal cards show the same network mark and masked account identity as the rest of the workspace.'
        ),
        item(
          'Recognizable GLM provider identity',
          'The model picker uses the Z.ai identity for GLM so the selected provider remains clear in the composer and active-run surfaces.'
        ),
      ]),
      group('Fixed', [
        item(
          'Optional card metadata can be cleared',
          'Editing card identity no longer fails when an optional network or display field is intentionally left empty.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.22',
    'Jun 20, 2026',
    ['Chat UI', 'Frontend', 'Memory'],
    "Account activity and evidence details",
    "Overview now includes an activity timeline, updated net-worth trends, and improved reporting-currency controls. Evidence facts and expense tables are easier to read, and Chat retains its full Thinking history after tool calls. Account mentions survive regeneration, reading position remains stable, and reasoning continues after tools complete. This release also corrects installment adjustments and exclusions, preserves subscription icons, improves authentication recovery and cancellation, and closes ownership gaps across the affected workflows.",
    [
      group('Added', [
        item(
          'Overview activity timeline',
          'Recent ledger activity appears in the Overview workspace with the same transaction identity used elsewhere.'
        ),
        item(
          'Improved reporting-currency control',
          'Profile settings provide a compact searchable currency picker that drives financial presentation across the workspace.'
        ),
      ]),
      group('Changed', [
        item(
          'More legible evidence facts',
          'Fact hover cards, source metadata, expense tables, and cited values use a consistent, readable hierarchy.'
        ),
        item(
          'Unified Vestry identity',
          'Product logos, account pills, proposal statuses, navigation marks, and subscription icons use the same visual language.'
        ),
        item(
          'Net-worth trend presentation',
          'Overview uses a responsive area chart and preserves account and currency context in the plotted series.'
        ),
        item(
          'Full Thinking history after tools',
          'The working timeline retains the complete supported reasoning summary when a model returns from tool use instead of replacing it with only the latest fragment.'
        ),
        item(
          'Structured expense tables',
          'Expense breakdowns render as readable financial tables while internal reasoning remains hidden from the final answer.'
        ),
      ]),
      group('Fixed', [
        item(
          'Reasoning continuity after tools',
          'Supported models retain the correct reasoning context across tool calls without leaking internal reasoning into the final transcript.'
        ),
        item(
          'Mentions survive regeneration',
          'Account mentions keep their identity and placement when an answer is regenerated or a session is restored.'
        ),
        item(
          'Stable transcript anchoring',
          'New content no longer pulls the transcript away from the user’s current reading position.'
        ),
        item(
          'Correct installment adjustments and exclusions',
          'Installment postings apply adjustments and ledger-exclusion rules to the intended entries instead of distorting the plan balance or account totals.'
        ),
        item(
          'Subscription charges keep their icons',
          'Ledger activity created from a subscription hydrates the same service identity shown in the subscription workspace.'
        ),
        item(
          'Authentication failures stay recoverable',
          'Token-verification errors are contained and presented through the signed-in flow instead of crashing the surrounding application state.'
        ),
        item(
          'Canceled reads remain canceled',
          'Abort signals now reach generated requests correctly, preventing navigation or filter changes from allowing an obsolete response to update the screen.'
        ),
      ]),
      group('Security', [
        item(
          'Closed ownership gaps',
          'Memory mutations, account access, and authenticated model contracts require the current user boundary.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.23',
    'Jun 20, 2026',
    ['Frontend', 'Transactions', 'Strategist'],
    "Chart dates and account references",
    "Financial charts now format date labels for the selected range. Subscription tiles preserve app-style icons, and Chat proposals show the correct account name and network mark with more compact spacing. Answer auditing also treats quoted user and tool content as data, keeping it separate from the instructions used to review a response.",
    [
      group('Changed', [
        item(
          'Date-aware chart formatting',
          'Financial charts can format dates for the selected range instead of relying on one fixed label pattern.'
        ),
        item(
          'Native subscription icon handling',
          'Subscription tiles recognize and preserve app-style icons without forcing them into a generic treatment.'
        ),
      ]),
      group('Fixed', [
        item(
          'Consistent account identity in proposals',
          'Chat approval cards use the correct network mark, account label, and compact spacing.'
        ),
        item(
          'Isolated answer auditing',
          'The answer critic reads its inputs as structured data so quoted user or tool text cannot alter the audit instructions.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.45',
    'Jun 28, 2026',
    ['Chat UI', 'Transactions', 'Foundation'],
    "Pinned citations and statement closing",
    "You can now pin citation details while reviewing an answer and allocate payments when manually closing a card statement. Manually closed statements can be reopened, and later charges remain in the next statement. Skills follow the current context, while approval cards share consistent money formatting. This update also corrects foreign-currency transaction references, rejects invalid budget periods, stops interrupted requests, and applies account permissions to market and profile reads.",
    [
      group('Added', [
        item(
          'Pinned citation details',
          'Evidence hover cards can stay open while users inspect source metadata and related values.'
        ),
        item(
          'Manual statement-close allocation',
          'Credit-card statement closing can allocate eligible charges explicitly and carry later charges into the next cycle.'
        ),
      ]),
      group('Changed', [
        item(
          'Context-aware skill availability',
          'Skill discovery and execution respect the current route, ledger, and role context, keeping workflow-specific capabilities out of unrelated conversations without hiding the general catalog.'
        ),
        item(
          'One money renderer in approval cards',
          'Original and proposed amounts use the same currency, alignment, and struck-value treatment throughout tool-permission review.'
        ),
        item(
          'Native request body handling',
          'Frontend requests preserve their intended content type, allowing file, form, and non-JSON operations to reach the product API without being rewritten as JSON.'
        ),
      ]),
      group('Fixed', [
        item(
          'Foreign transaction identity',
          'Editing a foreign-currency transaction preserves its original amount, original currency, source-linked subscription or installment identity, and valid settlement context. Changing the original money also clears settlement FX values that are no longer applicable.'
        ),
        item(
          'Later charges remain in the next statement',
          'Closing a credit-card statement manually freezes the eligible charge set at that point, while subsequent purchases remain assigned to the next cycle.'
        ),
        item(
          'Manual statements can be reopened',
          'A prematurely closed statement can return to the open cycle without replacing the issuer-date allocation used by statements that were never manually closed.'
        ),
        item(
          'Budget period controls reject invalid ranges',
          'Budget tools validate the requested period before reading or changing a plan, preventing an unsupported range from producing a misleading comparison.'
        ),
        item(
          'Interrupted requests stop at the API boundary',
          'Navigation and filter changes propagate cancellation through generated requests so an obsolete response cannot overwrite the current view.'
        ),
        item(
          'Protected market and profile reads',
          'Market requests require authentication, application URLs are validated, and avatar reads are constrained to the current workspace.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.46',
    'Jul 05, 2026',
    ['Frontend', 'Quant', 'Architecture'],
    "Vestry Desktop",
    "Vestry is now available as a local desktop app with a redesigned Overview and resizable navigation. Transactions use a split workspace, account cards are more compact, and shared financial controls carry across Accounts, Budgeting, and Quant. You can manage provider keys locally, inspect a resilience floor, and review automatic posting dates in proposals. Budget pace updates across midnight, and Chat reading and scrolling have been refined. This release also improves database startup, reconciliation, installment fee handling, cash-flow simulations, and account-scoped permissions, with desktop secrets stored in the system keychain.",
    [
      group('Highlights', [
        item(
          'Local desktop workspace',
          'The installed app starts the local services it needs and connects the workspace when they are ready. You can use the same Chat and financial workflows without managing a separate backend process.'
        ),
        item(
          'A redesigned Overview',
          'Quant uses a split workspace with clearer cash-flow, subscription, resilience, and trend context.'
        ),
      ]),
      group('Added', [
        item(
          'Resizable navigation',
          'The left workspace rail can be resized while preserving Chat history, account access, and collapsed navigation behavior.'
        ),
        item(
          'Resilience floor',
          'Quant calculates and displays a financial resilience floor alongside the wealth trajectory.'
        ),
        item(
          'Auto-post timing in proposals',
          'Scheduled financial proposals show when an approved action will post automatically.'
        ),
        item(
          'Local provider-key management',
          'The desktop workspace includes a dedicated place to inspect and manage the model credentials used by its local runtime.'
        ),
      ]),
      group('Changed', [
        item(
          'Shared financial components',
          'Accounts, Transactions, Budgeting, and Quant now reuse the same money, chart, card, and workspace primitives.'
        ),
        item(
          'Transactions use the split workspace',
          'The journal aligns its list, filters, details, and actions with the same two-pane structure used across the finance shell.'
        ),
        item(
          'Denser account cards',
          'Account identity, balance, card details, and primary actions use one compact hierarchy across the Accounts workspace.'
        ),
        item(
          'Budget pace stays current through midnight',
          'Daily allowance, elapsed days, and month progress refresh when the local calendar day changes without requiring a full page reload.'
        ),
        item(
          'Smoother Chat reading',
          'The transcript, empty state, composer, and fact presentation use coordinated scrolling and a quieter layout.'
        ),
        item(
          'Local app sessions keep financial data local',
          'The public site and installed workspace use separate data planes. Desktop sessions route ledger, Memory, Dream, streaming, and Chat traffic to the local runtime while preserving the signed-in profile boundary.'
        ),
      ]),
      group('Fixed', [
        item(
          'Safer permissions and reconciliation',
          'Permission state is isolated by user, resolved actions cannot run again, and invalid reconciliation targets are rejected.'
        ),
        item(
          'Cash-flow simulations validate every horizon',
          'Quant applies the same simulation and horizon guardrails whether a forecast starts from Chat or the analysis engine, including month-length horizons shorter than one year.'
        ),
        item(
          'Installment fees cannot become non-finite debt',
          'Negative or invalid total and per-period fees are rejected before Vestry derives an installment schedule or ledger posting amount.'
        ),
        item(
          'Facts are deduplicated before verification',
          'Repeated facts from one tool result are collapsed by identity before provenance is assembled, preventing an otherwise valid answer from failing because the same evidence row arrived twice.'
        ),
        item(
          'Resolved budget scenarios stay resolved',
          'Approve and reject controls become inert as soon as a budget scenario item is no longer pending, preventing a stale card from applying the same decision twice.'
        ),
        item(
          'Correct subscription matching in Overview',
          'Overview recognizes subscription payments consistently when calculating recurring cash-flow context.'
        ),
        item(
          'Desktop database startup is portable',
          'The local runtime tolerates desktop PostgreSQL installations without the optional pgcrypto extension and still applies the product schema safely.'
        ),
      ]),
      group('Security', [
        item(
          'Actor-isolated permission waits',
          'Pending approvals are keyed by user, session, and tool call so two signed-in users cannot overwrite or resolve one another’s permission request.'
        ),
        item(
          'Safer configured-token comparison',
          'Bearer tokens configured for protected runtime access are compared without exposing ordinary early-exit timing differences.'
        ),
        item(
          'Desktop secrets stay in the system keychain',
          'Provider credentials are passed through the Electron bridge and stored with the operating system’s credential service instead of being written into the renderer or repository.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.49',
    'Jul 07, 2026',
    ['Chat UI', 'Memory', 'Frontend'],
    "Memory previews and skill inspection",
    "Memory proposals now display Markdown previews and curated detail cards, and you can inspect a skill's source files. Memory approval text describes the action being proposed, while calendars use shared controls. Approvals remain actionable through navigation and streaming, backdated subscriptions stay discoverable, and older Memory proposals retain their type. This release also improves validation for travel budgets, account-scoped upcoming payments, and access to files shown in skill previews.",
    [
      group('Added', [
        item(
          'Memory previews in Markdown',
          'Remember proposals and curated memories show their full authored content before users accept or edit them.'
        ),
        item(
          'Inspectable skill sources',
          'The Skills page can inspect a skill and its companion files without exposing internal activity rows in Chat.'
        ),
        item(
          'Curated Memory detail cards',
          'Memory Manager opens saved context into a focused detail preview with its fact, rationale, and intended use instead of placing edit and delete controls on every list row.'
        ),
      ]),
      group('Changed', [
        item(
          'One compact calendar language',
          'Subscriptions and Overview share the same calendar structure and preview-dialog surface.'
        ),
        item(
          'Memory approval copy describes the outcome',
          'Remember requests preview the fact, why it matters, and how it may be used; completed rows report the saved memory by title instead of exposing an internal tool name.'
        ),
        item(
          'Skills are inspected rather than toggled',
          'The Skills workspace focuses on what each available capability does and the Markdown files that define it, while internal system skills remain outside the user-facing catalog.'
        ),
      ]),
      group('Fixed', [
        item(
          'Approvals remain actionable',
          'Tool permissions can resume after detachment, execute the saved tool call, persist its output, and continue the original Chat turn. They also remain usable while the surrounding run is still streaming.'
        ),
        item(
          'Backdated subscriptions remain discoverable',
          'Recent billing anchors are included even when a subscription was recorded after its effective date, and the same schedule floor now drives the calendar, paid matching, auto-posting, and upcoming-payment reads.'
        ),
        item(
          'Older Memory proposals keep their type',
          'Session history reads proposal kinds from durable conversation metadata, so an older Memory approval remains identifiable after short-lived retrieval records expire.'
        ),
        item(
          'Travel budgets reject invalid numbers',
          'Travel affordability and recovery calculations stop before producing a result when a budget input is infinite, missing, or otherwise non-finite.'
        ),
        item(
          'Upcoming payments stay owner-scoped',
          'Chat resolves upcoming-payment reads against the current ledger owner before constructing the financial service request.'
        ),
      ]),
      group('Security', [
        item(
          'Skill source previews stay inside the skill',
          'The source viewer resolves real Markdown files only within the selected skill directory, preventing a crafted preview path from reading arbitrary local files.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.50',
    'Jul 12, 2026',
    ['Architecture', 'Chat UI', 'Memory', 'Transactions'],
    "Automations and resumable CSV imports",
    "You can now create Automations from Chat, configure their triggers and instructions, run them manually, and review attempts in dedicated conversations. Guided onboarding and CSV imports preserve progress so you can leave and resume setup, while category trees support ordering, usage inspection, and drill-down. Budgeting adds historical forecasts, projection ranges, and month-end spending guidance. Dream becomes an editable document defined by your instructions, with revision links in Chat. Navigation, Settings, the Chat launchpad, and long-transcript controls have also been reorganized. Background-run attention and session visibility have been improved, alongside fixes for statement edits, reconciliation, feedback ownership, and desktop session recovery.",
    [
      group('Highlights', [
        item(
          'Chat-driven Automations',
          'Describe recurring work in Chat, configure when it should run, and follow each attempt from the Automation workspace. Instructions, Memory, permissions, and outcomes stay attached to the Automation instead of disappearing with one conversation.'
        ),
        item(
          'Guided financial onboarding',
          'New users can complete a conversational setup journey that persists progress and reuses the same Chat workspace as the finished product.'
        ),
        item(
          'Resumable CSV imports',
          'Import review now keeps parsing, mapping, and row decisions as durable progress. You can navigate away, return to the same import, and continue from the last confirmed step.'
        ),
        item(
          'Hierarchical category management',
          'Categories gained ordered parent and leaf relationships, tree management, bulk actions, and consistent navigation.'
        ),
        item(
          'Plan-aware budget pace and run-out risk',
          'Budgeting separates fixed and variable spend, weights completed history, and combines it with current ledger facts to project month-end spend, available daily pace, headroom, ETA, and the risk of running out.'
        ),
      ]),
      group('Added', [
        item(
          'Historical budget forecasting',
          'Budgeting builds a plan-aware expected curve from complete historical months and projects month-end outcomes from the current plan and actual spend.'
        ),
        item(
          'Budget projection ranges',
          'The pace card shows the likely month-end value, P25–P75 range, dynamic expected-spend marker, daily amount available, coverage headroom, exhaustion ETA, and smoothed run-out risk when enough history exists.'
        ),
        item(
          'Inspectable nested skill sources',
          'Skill previews can browse companion Markdown files in subfolders, with SKILL.md first and a navigable folder/file tree for the complete protocol.'
        ),
        item(
          'Instruction-defined Dream profiles',
          'Dream profiles are editable documents built from a user-owned instruction and linked back to the Chat answers that revised them.'
        ),
        item(
          'Background-run attention',
          'Chat and Automation sessions show active work, unread results, and manual runs as soon as they begin.'
        ),
        item(
          'Automation definitions, attempts, and reviews',
          'The Automation workspace includes owner-scoped definitions, runs, attempts, review state, run history, permissions, skills, capability grants, and pause or resume controls.'
        ),
        item(
          'Attempt-specific Chat sessions',
          'Every Automation attempt receives a fresh Chat session with its own title, provenance, permissions, continuation, retries, and recursion guard.'
        ),
        item(
          'Automation Memory controls',
          'Each Automation can append, inspect, reset, rename, and archive its own idempotent memory document without mixing that context into unrelated runs.'
        ),
        item(
          'Flexible Automation triggers',
          'Automations can run manually, on an interval, or from a supported event expression. Trigger configuration remains visible and editable beside the Automation instruction.'
        ),
        item(
          'Natural-language trigger previews',
          'Trigger descriptions compile into a validated expression preview before saving, including nested windows, event aggregation, matching facts, and deterministic coalescing.'
        ),
        item(
          'Automation Memory and attempt history',
          'Each Automation keeps the context it is allowed to reuse and a durable record of attempts, status, output, and failure state.'
        ),
        item(
          'Editable Dream profile documents',
          'Dream profiles use a user-owned instruction as their template and can be edited as rich Markdown. Revisions link back to the Chat answers that proposed the change.'
        ),
        item(
          'Ordered category tree management',
          'The Categories workspace supports parent and leaf creation, ordering, selection, and bulk actions while preserving the category path used by transactions and budgets.'
        ),
        item(
          'Category usage and drill-down',
          'Category rows expose transaction usage metadata and link directly into filtered transaction activity and summaries.'
        ),
        item(
          'Durable conversational setup',
          'A four-stage, owner-scoped onboarding state machine persists profile, account, category, and budget drafts, supports pause and resume, and applies confirmed entities with leases and idempotency.'
        ),
        item(
          'Conversational CSV import workspace',
          'Users can upload a transaction file from Chat, follow background parsing, clarify mappings, review paginated rows, include or exclude versions, approve, retry, and remove retained raw data from a dedicated import page.'
        ),
        item(
          'Multilingual CSV reconstruction',
          'Import sessions preserve raw files, normalized rows, mapping profiles, audits, duplicate detection, ledger entity resolution, recurring proposals, and structured AI mapping when deterministic inference is incomplete.'
        ),
        item(
          'Dream revision links in Chat',
          'A profile revision returned in an answer links directly to the Dream workspace in both structured and fallback Markdown rendering.'
        ),
      ]),
      group('Changed', [
        item(
          'Unified app navigation',
          'Settings, Chat, Goals, Accounts, Categories, and Automations share one navigation and restoration model.'
        ),
        item(
          'Settings becomes an independent workspace',
          'Configuration routes move out of secondary Chat navigation, while grouped conversations and live “Needs input” attention move into the primary sidebar.'
        ),
        item(
          'A focused Chat launchpad',
          'Empty sessions, long messages, evidence views, history width, and session selection were redesigned for a resident desktop workspace.'
        ),
        item(
          'Long transcript content expands on demand',
          'Oversized user and tool messages collapse behind Show more and Show less controls, with overflow recalculated safely around sidebar resizing.'
        ),
        item(
          'Persistent Chat history width',
          'The session panel remembers its width, long transcript messages can be collapsed, and submitted line breaks remain intact after the message enters history.'
        ),
        item(
          'Native titlebar and sidebar peek',
          'Desktop window controls, the resizable rail, and the collapsed peek strip coordinate their click and resize regions instead of competing for the same edge of the window.'
        ),
        item(
          'Projected month-end budget pace',
          'Budgeting combines historical pace with the current month to estimate the likely month-end position and visually distinguish spending beyond plan.'
        ),
        item(
          'Automation Instruction is the complete prompt',
          'The visible instruction owns the work the Automation should perform; implementation-only tool mechanics are rejected from create and update payloads.'
        ),
        item(
          'Dream becomes one instruction-defined document',
          'The profile is no longer split into fixed sections or a standalone run channel. One user-owned instruction defines an arbitrary Markdown document and its revision history.'
        ),
        item(
          'Dream Markdown edits as rich text',
          'Headings, lists, links, quotes, code, and inline formatting render directly in an editable document and serialize back to revision-safe Markdown without rebuilding the cursor on every autosave.'
        ),
      ]),
      group('Fixed', [
        item(
          'Immediate Automation visibility',
          'Manual runs refresh both Automation and Chat history without waiting for a page reload.'
        ),
        item(
          'Run now wakes queued and delayed work',
          'Manual execution reserves its Chat session before returning, wakes the resident scheduler, and promotes retry-backoff work to immediate availability without creating duplicate attempts.'
        ),
        item(
          'Stable desktop and session state',
          'Sidebar resizing, titlebar controls, selected sessions, and user-owned cached state survive navigation and sign-in transitions.'
        ),
        item(
          'Manual runs appear as soon as they start',
          'Starting an Automation immediately creates visible activity in both Automation and Chat history instead of waiting for the first later refresh.'
        ),
        item(
          'Selected conversations survive product navigation',
          'Moving between financial pages no longer causes Chat to forget the session the user explicitly selected.'
        ),
        item(
          'Confirmed statements cannot accept invalid changes',
          'Credit-card statement actions validate the confirmed lifecycle state before applying a close or reconciliation decision.'
        ),
        item(
          'Invalid confirmed statement values are rejected',
          'Negative balances, negative minimum payments, and due dates before statement close cannot enter the confirmed credit-card ledger.'
        ),
        item(
          'Empty reconciliation targets remain intentional',
          'Clearing an optional reconciliation target is preserved as an explicit empty value instead of being replaced by stale data.'
        ),
        item(
          'User-owned feedback stays isolated',
          'Validated feedback examples and cached product state remount with the signed-in session so one user’s data cannot carry into another session.'
        ),
        item(
          'Navigation fallbacks cannot replace financial data',
          'A cached app page can no longer be mistaken for a successful financial-data response, preventing blank or malformed account views after navigation.'
        ),
        item(
          'Desktop session exchange is explicit',
          'Desktop obtains its signed local session through a dedicated Supabase-authenticated exchange, while ordinary identity reads remain side-effect free and do not roll cookies.'
        ),
        item(
          'Actionable sessions appear before answer persistence',
          'Live pending proposal groups and first-turn titles join the session summary as soon as the work is registered, so “Needs input” does not wait for the final answer.'
        ),
        item(
          'Background runs suppress conflicting session actions',
          'An active session shows an accessible progress ring and temporarily disables row actions that would conflict with the resident run.'
        ),
        item(
          'Skill source paths reject traversal',
          'Nested preview paths are normalized and reject absolute paths, dot segments, backslashes, and directory traversal before any Markdown file is read.'
        ),
      ]),
      group('Security', [
        item(
          'Authentication inputs are bounded',
          'Oversized admin or Supabase tokens are rejected before parsing or key lookup, keeping malformed login input away from expensive authentication work.'
        ),
        item(
          'External avatars require HTTPS',
          'User and profile avatar normalization rejects insecure remote URLs instead of loading identity images over an unencrypted connection.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.51',
    'Jul 16, 2026',
    ['Core', 'Chat UI', 'Transactions', 'Frontend'],
    "Guided financial setup",
    "Guided setup now creates the profile, accounts, categories, transactions, and commitments used by the main ledger, and preserves your place between stages. A financial baseline and health preview help you review the setup before saving it. Manual transaction entry adds bookkeeping suggestions, while foreign-currency transfers show sent, received, and realized FX amounts. Savings Goals use real accounts, hierarchical budgets preserve existing allocations, and card payments and installments follow the same journal rules. Chat retains ordered activity and resumes questions and permissions in place. This release also adds beta feedback with diagnostic previews and consent controls, and improves statement dates, late payments, precision, and history-preserving corrections.",
    [
      group('Highlights', [
        item(
          'A complete financial intake journey',
          'Onboarding captures a live profile, reviews financial foundations, and helps tailor the starting category structure. Nothing is partially applied: the confirmed setup is created as one coherent workspace.'
        ),
        item(
          'Professional journal semantics',
          'Accounts and journal postings now consistently drive FX settlement, reconciliation, budgeting, statement repayment, installments, and account-backed savings.'
        ),
        item(
          'Durable run activity',
          'Chat persists ordered work, interactions, tool continuations, answer anchors, and collapsed completed timelines across reconnects.'
        ),
        item(
          'Savings Goals become real accounts',
          'Goals are backed by actual asset accounts and journal movements instead of virtual earmarks, so contributions, releases, foreign exchange, balances, and net worth all describe the same money once.'
        ),
        item(
          'Every financial write follows one journal contract',
          'Manual transactions, transfers, onboarding, proposals, statements, installments, budgets, reconciliation, and Goals now share tenant scope, idempotency, provenance, currency precision, and correction rules.'
        ),
      ]),
      group('Added', [
        item(
          'Manual transaction composer',
          'You can now add a transaction without importing a file or asking Chat. The composer handles ordinary expenses and income as well as transfers, with safe defaults and a final review before submission.'
        ),
        item(
          'Smart bookkeeping defaults',
          'A bounded GLM reranker can suggest canonical accounts, leaf categories, and tags, while deterministic historical matches remain the fallback when the model is unavailable or returns an invalid choice.'
        ),
        item(
          'Actual FX settlement',
          'Cross-currency transfers record the received amount and resulting gain or loss instead of treating the market quote as settlement truth.'
        ),
        item(
          'Sent, received, and realized FX details',
          'Account activity and proposal surfaces show the source amount, actual destination receipt, reference rate, executed rate context, fees, and resulting gain or loss for a cross-currency transfer.'
        ),
        item(
          'Savings goals align with the professional ledger',
          'Existing account-backed goals now use the same account identity, transfer, and balance rules as the rest of the rebuilt journal.'
        ),
        item(
          'Beta feedback and privacy controls',
          'Users can send structured feedback, opt into scrubbed diagnostics, and review product privacy settings from the desktop app.'
        ),
        item(
          'Guided profile workspace',
          'The setup journey maintains a live financial profile with confirmed and still-missing information, allowing users to review the foundation before accounts and plans are created.'
        ),
        item(
          'Persistent onboarding stage state',
          'Locale, welcome progress, profile focus, financial baseline, accounts, categories, budget, review, and completion survive navigation and resume under the signed-in owner.'
        ),
        item(
          'Financial baseline and health preview',
          'Onboarding can capture off-ledger assets, household and employment context, account and card terms, installments, and budget foundations, then preview an initial health snapshot before anything is written.'
        ),
        item(
          'Atomic reviewed setup',
          'Confirmed cash accounts, cards, installments, category hierarchy, and budgets are applied in dependency order with version checks and idempotency, leaving no partially created financial workspace.'
        ),
        item(
          'Tailored starting categories',
          'Onboarding proposes a category structure from confirmed financial facts and applies the reviewed hierarchy with the rest of the setup.'
        ),
        item(
          'Resident session sidebar',
          'Chat history shows active work, unread results, and conversations awaiting approval in a persistent sidebar designed for ongoing financial work.'
        ),
        item(
          'Pinned and archived conversations',
          'Session organization, read cursors, unread attention, Automation titles, pinning, and archiving persist per owner across restart and cleanup.'
        ),
        item(
          'Layered CSV reconstruction',
          'Imports can reconstruct bank exports through file structure, column meaning, transaction semantics, and ledger readiness before any rows are committed.'
        ),
        item(
          'Bounded deep review for uncertain CSV rows',
          'AI-selected header boundaries and field relationships compile into deterministic parsing rules; only uncertain rows enter bounded retryable analysis, and ambiguous amount direction fails closed.'
        ),
        item(
          'Secure beta feedback',
          'Authenticated users can send structured feedback with owner isolation, idempotency, rate limits, offline retry, retention controls, and a metadata-only notification path.'
        ),
        item(
          'Diagnostic preview and consent controls',
          'Privacy settings show what scrubbed diagnostics may be sent, keep crash reporting and allowlisted analytics off until consent, and let users change those choices later.'
        ),
      ]),
      group('Changed', [
        item(
          'Leaf-owned budgets and categories',
          'Budget plans and transaction writes use stable category identities and enforce leaf-level accounting where required.'
        ),
        item(
          'Hierarchical budgets preserve untouched allocations',
          'Parent totals aggregate their leaves without double counting, duplicate leaf names remain valid under different parents, sibling conflicts are rejected, and relative edits keep allocations the user did not target.'
        ),
        item(
          'Category selection understands the tree',
          'Selecting a group cascades to its children, partial selection is visible, drag ordering preserves the two-level hierarchy, and a focused bulk menu handles regroup, delete, and clear actions.'
        ),
        item(
          'Contractual installments and statements',
          'Installment schedules, fees, credit-card billing, repayment, and overdue state follow explicit ledger history.'
        ),
        item(
          'Installment amounts and fees come from one policy',
          'Principal, per-period fees, contractual total, remaining exposure, schedule dates, partial payment, next-period settlement, and full payoff are derived consistently and explained before confirmation.'
        ),
        item(
          'Card payments settle assets against liabilities',
          'Minimum, partial, and full payments use row locks and idempotency, distinguish statement credits, and compute due dates strictly after close without assuming a universal 21-day grace period.'
        ),
        item(
          'Unified workspace surfaces',
          'Settings, KPI cards, tabs, account activity, transaction history, goals, and commitment pages now share the same compact interaction language.'
        ),
        item(
          'Ordered Chat activity',
          'Reasoning, tool calls, user interactions, approvals, and answer anchors appear in the order they occurred. Completed work can collapse without losing its place in the run.'
        ),
        item(
          'Questions and permissions resume the same row',
          'Stable question IDs, complete permission snapshots, continuation leases, tool budgets, and original turn context survive warm and cold recovery without duplicating deferred tool batches.'
        ),
        item(
          'Consistent rules across every entry path',
          'Manual entry, transfers, smart defaults, AI proposals, and onboarding-created transactions now follow the same validation and journal rules.'
        ),
        item(
          'Financial proposals use one approval card',
          'Proposal tools can prepare a structured action without an extra generic permission prompt; the resulting server-owned proposal card remains the explicit gate before any ledger write.'
        ),
        item(
          'Account identity follows financial role',
          'Balances, account type, transfer behavior, credit-card obligations, and account previews use the same role semantics across account and transaction surfaces.'
        ),
        item(
          'Balances stop at the business date',
          'Default account balances exclude future-dated journal entries, preventing a scheduled or mistakenly future-posted transaction from changing today’s financial position.'
        ),
      ]),
      group('Fixed', [
        item(
          'Late statement payments reconcile correctly',
          'Payments posted after a due date are reflected in the correct statement lifecycle and account status.'
        ),
        item(
          'Statement due dates follow configured policy',
          'A due day must occur after statement close and changes apply to future cycles only, without imposing a regional minimum gap that the account never configured.'
        ),
        item(
          'Session attention survives restoration',
          'Awaiting-approval, active-run, and unread states remain accurate after session restore.'
        ),
        item(
          'Overdue statements remain migratable',
          'Existing overdue card cycles can move onto the corrected statement model without losing repayment or due-state history.'
        ),
        item(
          'Realized FX differences post correctly',
          'After a cross-currency transfer records the amount that actually arrived, the resulting gain or loss is posted once and remains tied to that settlement.'
        ),
        item(
          'Journal corrections preserve history',
          'Corrections void or supersede an existing posting with immutable provenance instead of editing committed accounting history in place.'
        ),
        item(
          'Minor-unit precision is enforced',
          'Money writes respect the ISO 4217 precision of each currency, preventing unsupported fractional values from drifting between account, transfer, and journal paths.'
        ),
        item(
          'Reconciliation corrections respect tenancy',
          'Balance corrections and reconciliation writes are scoped to the current ledger owner and reject targets outside the selected account context.'
        ),
        item(
          'Workspace restore shows deliberate loading state',
          'Returning users see the workspace skeleton while authentication and user-owned state restore instead of a flash of empty or another user’s cached content.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.52',
    'Jul 20, 2026',
    ['Transactions', 'Frontend', 'LLM', 'Quant'],
    "CSV review and model settings",
    "CSV import now supports account and category confirmation, bulk row edits, duplicate decisions, recurring-transaction review, and AI-assisted resolution. Import history and progress remain available when you return, and onboarding can continue in Chat. Model settings add routing, reasoning effort, and usage views, with encrypted credentials owned by each user. Overview and account reviews use selected periods and your profile timezone; transaction filters and account pickers have also been expanded. Card identity adds Amex and JCB, and installment proposals show progress. This release corrects historical FX selection, transfer funding amounts, foreign subscriptions, and CSV direction inference, with additional fixes for desktop attachment, key rotation, and reopened windows.",
    [
      group('Highlights', [
        item(
          'A resumable CSV review journey',
          'Each import moves through parsing, column mapping, account and category confirmation, row review, duplicate decisions, recurring candidates, AI resolution, and commit readiness. The workspace shows which decisions are complete and which still require attention.'
        ),
        item(
          'Model routing and AI usage',
          'Model settings now bring provider credentials, model preferences, and reasoning effort into one place. Usage views add period filters, pagination, token totals, and cached-token visibility so you can understand how each model is being used.'
        ),
        item(
          'Period-scoped Overview',
          'Overview charts and money values use a selected date range, current FX where required, animated values, and a shared period selector.'
        ),
        item(
          'CSV work continues safely after interruption',
          'Parsing, analysis, review, and commit run under one durable generation claim, so retries can resume the active import without starting a second analysis or applying rows twice.'
        ),
      ]),
      group('Added', [
        item(
          'AI-assisted row resolution',
          'CSV review can run durable, non-mutating resolution attempts for selected rows, show their state, and accept or reject each proposed fix through version-checked review actions.'
        ),
        item(
          'Resolution capacity and facet counts',
          'AI-assisted review reports how many descriptions, accounts, categories, transfers, and recurring fields it can address, and prevents overlapping resolution runs from competing for the same rows.'
        ),
        item(
          'Recurring transaction review',
          'Potential subscriptions and installments receive a stable candidate identity, pending or confirmed state, and field-level readiness before import.'
        ),
        item(
          'Account transaction review sidebar',
          'Account detail uses a transaction queue and persistent property sidebar shared with CSV review.'
        ),
        item(
          'Advanced transaction filters',
          'Tag and category filters support multiple values, include or exclude operators, clearable chips, and a distinct filtered-empty state.'
        ),
        item(
          'Amex and JCB identity',
          'Account and transaction surfaces recognize additional card networks through the same normalized account identity system.'
        ),
        item(
          'Profile time zone',
          'Saved time zones drive business dates, transaction presets, and other calendar-sensitive product behavior.'
        ),
        item(
          'Account and category confirmation before import',
          'CSV review pauses to confirm the destination accounts, category hierarchy, and any new entities before row-level decisions can be committed.'
        ),
        item(
          'Import history and journey progress',
          'The Imports page includes an upload dropzone, owner-scoped session history, current journey stage, receipt state, and a direct return path into unfinished review work.'
        ),
        item(
          'Bulk row edits and duplicate decisions',
          'Reviewers can update multiple rows, hydrate suspected duplicates, and explicitly keep or reject them without losing the surrounding import state.'
        ),
        item(
          'Field readiness for recurring activity',
          'Recurring candidates show which fields are confirmed and which still block creation, preventing an incomplete series from becoming a subscription.'
        ),
        item(
          'Historical title suggestions',
          'Transaction review can suggest a concise line-item title from prior matches while leaving the imported source description intact for audit.'
        ),
        item(
          'Onboarding can finish in Chat',
          'Guided setup can skip questions that do not apply, continue through the remaining profile and subscription decisions, and complete inside the same conversation instead of leaving the workspace in a partial setup state.'
        ),
        item(
          'Installment progress in approval cards',
          'Installment permission cards show how many payments have already been made alongside the remaining schedule, so a proposed action can be reviewed against the plan’s actual progress.'
        ),
        item(
          'Reasoning effort controls',
          'Supported models expose their available reasoning effort levels in Settings and the composer, with the chosen effort recorded in usage history.'
        ),
        item(
          'Market quote history',
          'Quant can retrieve historical market quotes for analysis that needs a dated price rather than today’s value.'
        ),
        item(
          'Cross-currency card funding defaults',
          'A credit card can use a default funding account in another currency, matching the existing repayment flow’s explicit FX settlement support.'
        ),
        item(
          'Encrypted provider credentials',
          'API keys move from device-only UI storage into actor-scoped encrypted credentials that Chat, imports, Scout, and Desktop resolve for the signed-in user.'
        ),
      ]),
      group('Changed', [
        item(
          'Consistent account and category pickers',
          'Transaction, import, mention, and workspace forms share searchable account identity, category hierarchy, currency, and selection components.'
        ),
        item(
          'Consistent money and empty states',
          'Accounts, Quant, Goals, Transactions, and review workspaces use shared money formatting, loading, error, and empty-state semantics.'
        ),
        item(
          'CSV review as a persistent queue',
          'Rows, filters, selected items, property details, and account assignment remain in one review workspace, making large files usable without reopening a dialog for every decision.'
        ),
        item(
          'Parsed transaction direction remains authoritative',
          'AI suggestions can refine fields but cannot flip an imported expense into income—or the reverse—to force a preferred category match.'
        ),
        item(
          'Recurring candidates count as unresolved work',
          'Pending subscription and installment fields contribute to the public “to review” count, and final approval remains blocked until every required field is confirmed.'
        ),
        item(
          'Shared period controls',
          'Overview, AI usage, and date-sensitive financial views reuse the same period model so a selected start and end date mean the same thing across pages.'
        ),
        item(
          'Denser financial selection menus',
          'Account, category, tag, and currency selectors share searchable rows, active values, icons, nested choices, and clear empty states.'
        ),
        item(
          'A steadier handoff from work to answer',
          'Chat paces the transition from live activity into the completed response, avoiding an abrupt transcript jump while preserving the final answer’s reading position.'
        ),
        item(
          'Derived financial math uses the formula tool',
          'Averages, ratios, and other derived values are calculated through the deterministic Quant formula capability instead of model mental arithmetic.'
        ),
        item(
          'Profile timezone owns preset boundaries',
          'Month-to-date and other transaction presets recompute their dates in the saved business timezone, including when the profile timezone changes.'
        ),
      ]),
      group('Fixed', [
        item(
          'Safer import inference',
          'Currency provenance, transfer direction, account creation, category type, duplicates, FX settlement, and commit preconditions are validated before writes.'
        ),
        item(
          'Historical FX never falls back to today’s quote',
          'An imported transfer dated in the past must preflight the quote for that date; a missing historical rate cannot be silently replaced by a current market value.'
        ),
        item(
          'Settled amounts do not invent gain or loss',
          'When an import provides the actual source and destination amounts, Vestry posts that settlement directly and does not manufacture an FX gain or loss without the required basis.'
        ),
        item(
          'Stable model and desktop behavior',
          'Concurrent model preferences remain isolated, disabled critics stay hidden, and the desktop app connects only after its local services are healthy.'
        ),
        item(
          'Desktop attaches only to a matching sidecar',
          'Hot reload reuses a healthy local backend only when its Desktop protocol, build identity, and API route hash match; otherwise Vestry restarts the sidecar instead of attaching to incompatible routes.'
        ),
        item(
          'Bank CSV dialects parse reliably',
          'Delimiter and quoting detection handles a wider range of real bank exports before Vestry asks the user to map columns.'
        ),
        item(
          'Category type mismatches block commit',
          'An income row cannot silently post into an incompatible expense category, and parent-category handling remains explicit during review.'
        ),
        item(
          'FX transfers retain funding amounts',
          'Reconciliation and card-payment flows keep the entered funding amount and current FX context when the source and destination currencies differ.'
        ),
        item(
          'Future projections use current FX',
          'Quant uses the current available exchange rate for future dates rather than requesting a historical quote that cannot exist yet.'
        ),
        item(
          'Currency amounts render as money, not math',
          'Dollar-prefixed values are normalized before Markdown math processing in both structured and fallback renderers, preventing ordinary currency prose from becoming broken KaTeX.'
        ),
        item(
          'Cross-turn citation tokens stay private',
          'Persisted internal FACT markers are converted to the supported reference form before replay, known markers are canonicalized, and orphaned markers are removed from final answers.'
        ),
        item(
          'Prior-run evidence remains available without token leakage',
          'Cross-turn continuity rebuilds usable fact rows from stored session evidence instead of exposing private authoring tokens to the model or user.'
        ),
        item(
          'Sessions survive routine key rotation',
          'When the authentication service rotates its signing keys, Vestry refreshes the trusted key set before deciding that an otherwise valid session has ended.'
        ),
        item(
          'Closed desktop windows reopen',
          'Closing the main desktop window no longer leaves the application running without a way to recreate its workspace.'
        ),
        item(
          'Imported foreign subscriptions do not double-post',
          'A recurring charge already represented by a foreign-currency import is excluded from automatic posting for the same occurrence.'
        ),
      ]),
      group('Security', [
        item(
          'User-owned provider credentials',
          'API keys are stored as user credentials and are resolved only for the signed-in workspace.'
        ),
      ]),
    ]
  ),
  release(
    "0.1.53",
    "Jul 25, 2026",
    ["Architecture", "Strategist", "Frontend", "LLM"],
    "Resumable Chat and desktop updates",
    "Long-running Chat now preserves completed tools, permissions, and calculations when resumed, and restores the same verified answer with its evidence. You can inspect sentence-level sources, financial scopes, formulas, and transaction-query results. Dream revisions and Automation triggers retain supporting evidence, while statement reminders and payment obligations use the account's business dates. Model support expands with Qwen and DeepSeek, and usage distinguishes the credential source. Desktop adds native history controls, a menu-bar preference, encrypted backup and restore, and signed updates with recovery snapshots. Routes load on demand, live Chat rendering is more responsive, and startup, scrolling, CSV validation, installment FX, and missing financial inputs receive further fixes.",
    [
      group("Highlights", [
        item(
          "Resumable long-running Chat",
          "Chat keeps durable progress through tool use, permissions, reconnects, and longer objectives. If the connection is interrupted, Vestry resumes the active work instead of starting a second copy, and publishes one final answer when the run is complete."
        ),
        item(
          "Connected evidence from calculation to answer",
          "Claims, quantities, formulas, tool results, financial scopes, and sources now share stable references. That lets a restored answer show the same evidence as the live answer and prevents a repeated amount from being attached to the wrong fact."
        ),
        item(
          "Secure desktop updates and data controls",
          "The desktop app gained signed updates, startup and migration snapshots, native history controls, privacy disclosures, and recovery-aware update states."
        ),
        item(
          "One native Vestry Loop owns every Chat run",
          "A typed runtime now owns context, model turns, tools, permissions, evidence, final verification, persistence, and completion as one durable intent instead of handing work between parallel graph and fallback pipelines."
        ),
        item(
          "Evidence can be inspected without rewriting the answer",
          "Sentence citations, canonical values, source details, formulas, confidence, and post-hoc checks render in place on the answer that was actually delivered."
        ),
      ]),
      group("Added", [
        item(
          "Explicit financial analysis scopes",
          "Quant and ledger reads name date, currency, account, and availability boundaries so runway, savings, obligations, and comparisons cannot silently change scope."
        ),
        item(
          "Canonical AnswerDocument and evidence graph",
          "Every completed response carries typed document blocks, claims, sources, quantities, derivations, evidence edges, and assessments under one deterministic answer contract."
        ),
        item(
          "Scoped financial diagnostics",
          "Quant publishes typed liquidity, runway, duplicate-review, expense-spike, and category-summary diagnostics with explicit availability and replayable scope metadata."
        ),
        item(
          "Duplicate review groups",
          "Possible duplicate transactions are organized into stable ledger-scoped review groups rather than loose pairwise matches, making one suspected economic event reviewable as a whole."
        ),
        item(
          "Qwen and DeepSeek models",
          "Qwen and DeepSeek profiles are available in product selectors with provider-native streaming, reasoning, tool use, and usage accounting."
        ),
        item(
          "Verified answer hydration",
          "Restored conversations can hydrate the same evidence and verification state shown when the answer was first produced."
        ),
        item(
          "Sentence-level evidence details",
          "Attributed answers can show grouped citations, canonical value formatting, source and method properties, aggregate inputs, and confidence for the sentence being inspected."
        ),
        item(
          "In-place source verification",
          "A completed interaction can run deterministic post-hoc checks against its captured source snapshot and display the result without asking the model to rewrite the answer."
        ),
        item(
          "Auditable Dream revisions",
          "Dream consolidations preserve structured evidence, merge details, and revision history that users can inspect."
        ),
        item(
          "Dream update, no-change, and blocked outcomes",
          "Profile consolidation records whether it committed an atomic update, found no material change, or was blocked by conflicts, with hashed block operations and evidence retained for each outcome."
        ),
        item(
          "Unseen Dream revision attention",
          "The app shell can surface a newly committed profile revision without confusing an auditable no-change evaluation for new Dream content."
        ),
        item(
          "Trigger evidence for Automations",
          "Automation attempts snapshot their trigger evidence, business time, and verified outcome context."
        ),
        item(
          "Statement reminder lifecycle",
          "Statement reminders preserve whether they are pending, handled, dismissed, or superseded. Dismissing a reminder remains auditable, and neither carry-forward nor manual close is mistaken for a card payment."
        ),
        item(
          "Business time across financial workflows",
          "The profile time zone supplies one business date to transactions, statements, Quant, and Automations so overnight work does not cross dates differently between tools."
        ),
        item(
          "Inline CSV row classification",
          "Import rows can be edited and classified directly inside the review table while keeping the original source and current decision visible together."
        ),
        item(
          "Live intent progress",
          "Long Chat runs expose resumable progress for the active objective, allowing the interface to show what Vestry is working toward rather than only a sequence of raw tool calls."
        ),
        item(
          "Replayable tool evidence",
          "Tool results are captured with the query, scope, and source identity needed to verify or restore the answer later."
        ),
        item(
          "Verifiable transaction queries",
          "Transaction reads retain their filters, date range, account scope, result boundaries, and stable record identity so figures cited in an answer can be traced back to the exact ledger rows queried."
        ),
        item(
          "Explicit payment obligations",
          "Credit-card statements, installments, and other commitments expose the amount, due state, and account identity through a shared obligation model."
        ),
        item(
          "AI usage by credential source",
          "Usage history shows GLM, DeepSeek, and Voyage credit totals, shadow cost, request type, billing scope, and provider request identity. It also distinguishes calls made with user-provided credentials from model access supplied by Vestry."
        ),
        item(
          "Native desktop history controls",
          "Desktop back and forward navigation, menu preferences, and live workspace context are available from the native menu bar."
        ),
        item(
          "Native menu bar preference",
          "A Desktop-only setting enables or disables the macOS menu bar integration, with the preference stored in the protected local application directory."
        ),
        item(
          "Encrypted backup export and restore",
          "Privacy & diagnostics can create and restore portable encrypted workspace backups through the trusted Desktop bridge."
        ),
      ]),
      group("Changed", [
        item(
          "One product surface system",
          "Financial headers, KPIs, trends, compact forms, account identity, selections, filters, settings, proposals, Memory, and Automation states use the same interaction patterns and meanings."
        ),
        item(
          "One terminal answer replaces parallel fallbacks",
          "Preview text remains transient, while persistence, branching, permission continuation, history, and reconnects converge on one validated AnswerDocument and attribution graph."
        ),
        item(
          "Native context assembly replaces graph state",
          "Turn context, Memory retrieval, evidence prefetch, compaction, provider input, and post-turn extraction are explicit services with source provenance rather than hidden graph-node state."
        ),
        item(
          "SessionActor remains the single run owner",
          "Turn coordination, durable tool intents, permission continuation, usage accounting, interruption, and terminal barriers remain under one resident session owner through restart and replay."
        ),
        item(
          "Tool owners decide the model projection",
          "Each capability supplies the compact, evidence-aware view the model needs while the complete source snapshot stays available for verification and inspection."
        ),
        item(
          "Primary credit-card identity",
          "Credit cards use a first-class account type, normalized network marks, explicit payment obligations, and consistent account previews."
        ),
        item(
          "Faster route and Chat rendering",
          "Pages open on demand, typing remains responsive, model setup happens outside the critical path, and transcript scrolling stays stable."
        ),
        item(
          "Routes load on demand",
          "Retired dashboard and console pages are removed, and active workspaces split into lazy route bundles so opening one area does not initialize the entire product."
        ),
        item(
          "Composer and answer preview update independently",
          "Typing, live preview, transcript scrolling, and settled messages have separate render ownership, keeping the composer responsive during a long streamed answer."
        ),
        item(
          "Availability-aware financial metrics",
          "Runway, savings, budget plans, and account positions now distinguish an unavailable result from a real zero, avoiding confident conclusions from missing data."
        ),
        item(
          "Consistent decisions across proposals",
          "Permission cards and ledger proposals share item-level approve, reject, status, and identity presentation across transactions, subscriptions, installments, and budgets."
        ),
        item(
          "One runtime event language reaches the client",
          "Chat projects work activity, reasoning windows, previews, final answers, provider attempts, and cursor replay without exposing obsolete graph node or phase fields."
        ),
        item(
          "Provider-funded and user-funded models stay distinct",
          "AI settings and usage separate Vestry-funded GLM, DeepSeek, and Voyage accounting from credentials the user supplies directly for other providers."
        ),
      ]),
      group("Fixed", [
        item(
          "Durable recovery without duplicate work",
          "Interrupted work resumes from the correct objective, reconnects restore the right activity, and completed actions are not repeated."
        ),
        item(
          "Checkpoints stay bound to their run",
          "A recovered provider or permission frontier cannot attach to another interaction in the same session, and exactly-once write journals prevent completed mutations from repeating."
        ),
        item(
          "Frozen runtime state restores as ordinary JSON",
          "Nested Automation metadata, provider options, account mentions, Dream identities, and committed continuation state are thawed before event construction and provider dispatch."
        ),
        item(
          "Evidence verifies against its original tool call",
          "Cross-turn proof resolution follows the evidence item’s origin run and call instead of assuming every cited fact was produced by the current answer interaction."
        ),
        item(
          "Deterministic quantity binding",
          "Repeated amounts, formula arguments, explicit failed markers, and provider-written quantities bind to the correct fact instead of a textually similar value."
        ),
        item(
          "Recoverable product startup",
          "Render failures, desktop startup problems, update backups, and workspace loading now lead to explicit recovery states instead of a blank or frozen app."
        ),
        item(
          "Root render failures expose recovery",
          "An application-level render error reaches the canonical recovery surface and shared controls instead of leaving the entire renderer blank."
        ),
        item(
          "Chat scroll has one owner",
          "Composer growth, streamed previews, activity rows, and user navigation no longer compete to reposition the transcript or steal the current reading position."
        ),
        item(
          "Formula inputs keep their exact identity",
          "A value used inside a formula remains linked to that formula argument through persistence and restoration instead of being rebound to a similar number elsewhere."
        ),
        item(
          "GLM modes recover consistently",
          "GLM model names, reasoning modes, and stream continuation use the same profile across clients, preventing a reconnect from changing the selected behavior."
        ),
        item(
          "CSV row numbers reject boolean values",
          "Import review no longer treats true or false as numeric row identifiers, which could attach a decision to the wrong row."
        ),
        item(
          "Category colors validate before save",
          "Malformed color values are rejected rather than leaving category icons unreadable or breaking their presentation."
        ),
        item(
          "Installment FX is explicit",
          "Installment conversion rules and displayed foreign-currency amounts agree from schedule creation through payment."
        ),
        item(
          "Transaction queries replay the same source frontier",
          "Filters, text match, account scope, stable cursor, result count, subscription cadence totals, and source locators remain attached to the immutable query that produced the answer."
        ),
        item(
          "Runway and savings never disguise missing inputs",
          "Non-depleting, already depleted, and missing-baseline states are represented explicitly instead of sentinel month counts or confident metrics derived from unavailable data."
        ),
      ]),
      group("Security", [
        item(
          "Consented desktop telemetry",
          "Renderer metrics and diagnostic events follow the disclosed opt-in boundary and omit private financial content."
        ),
        item(
          "Desktop permissions deny by default",
          "Every IPC sender is validated, Chromium permissions are denied unless explicitly required, and navigation is limited to the exact renderer and local API origins."
        ),
        item(
          "Updates never install silently",
          "Beta and stable channels check explicitly and do not download or install on quit without the user-visible update flow."
        ),
        item(
          "Provider data use is disclosed by purpose",
          "Privacy surfaces describe what each external provider receives, why it is processed, region and retention expectations, and deletion controls instead of making an absolute local-only claim."
        ),
        item(
          "Signed updates with recoverable snapshots",
          "Desktop updates verify the published release and create startup and migration recovery points before changing the installed workspace."
        ),
        item(
          "Exact local trust origins",
          "The desktop renderer accepts local service communication only from the intended origins rather than trusting an arbitrary local web page."
        ),
        item(
          "Bounded evidence persistence",
          "Verification snapshots retain the proof needed for an answer while placing limits on persisted payloads and preserving the original query scope."
        ),
        item(
          "Provider usage receipts are idempotent and tenant-scoped",
          "GLM and Voyage accounting stores fixed-point pricing facts, provider request identity, billing scope, and immutable receipts before a billed result is returned."
        ),
      ]),
    ]
  ),
  release(
    '0.1.55',
    'Jul 25, 2026',
    ['Frontend'],
    "Navigation fixes",
    "Direct links, nested pages, and restored navigation now use the supported routing runtime. React, the renderer, and the router have been aligned and pinned to compatible versions, fixing inconsistent navigation and preventing dependency refreshes from reintroducing the same desktop routing issue.",
    [
      group('Fixed', [
        item(
          'Reliable route restoration',
          'Direct routes, nested workspaces, lazy pages, tests, and restored navigation now use the supported React Router runtime instead of a removed compatibility package.'
        ),
        item(
          'Router and renderer versions agree',
          'React and React DOM now satisfy the router’s supported peer contract, preventing navigation behavior from depending on permissive package resolution.'
        ),
        item(
          'Dependency refreshes cannot reopen the routing regression',
          'The shipped router and renderer versions are pinned exactly so a later lockfile update cannot silently return Desktop to the incompatible range.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.59',
    'Jul 25, 2026',
    ['Models', 'Chat', 'Memory', 'Transactions'],
    "Local provider keys and DeepSeek settings",
    "Vestry now prioritizes locally configured provider keys and adds dedicated DeepSeek key and thinking-budget settings. DeepSeek can finish a response after reasoning-only truncation, and Qwen conversation titles are more stable. Follow-up questions can include contextual amounts, Memory dialogs use one presentation, and budget approvals retain their category hierarchy. Transaction searches keep the requested result set, pagination remains distinct from fetching saved results, and cross-currency sorting uses comparable values. Commentary spacing, evidence references, and account-linked Goal projections have also been improved.",
    [
      group('Highlights', [
        item(
          'Your provider keys take priority',
          'GLM, DeepSeek, and Voyage resolve encrypted actor-scoped credentials first, keeping bring-your-own-provider usage attached to the signed-in workspace rather than a shared deployment configuration.'
        ),
        item(
          'DeepSeek reasoning always has a closeout path',
          'Thinking runs receive a substantially larger output budget. If reasoning still reaches its limit before an answer, Vestry starts the shared final-synthesis step with thinking disabled so the result does not end inside private analysis.'
        ),
        item(
          'Transaction detail stays with the ledger query',
          'Quant aggregates return scoped totals and projections, while source rows remain in the canonical transaction query with its own filters, cursor, and evidence identities.'
        ),
      ]),
      group('Added', [
        item(
          'Local provider credentials first',
          'GLM, DeepSeek, and Voyage prefer the user’s locally configured credentials before falling back to hosted configuration, on both Desktop and web provider surfaces.'
        ),
        item(
          'DeepSeek API-key settings',
          'DeepSeek joins GLM and Voyage in the API keys workspace, and missing-key errors point directly to the setting where the credential can be added.'
        ),
        item(
          'Dedicated DeepSeek thinking budget',
          'Reasoning-enabled DeepSeek turns can use up to 32,768 output tokens instead of the generic short-response ceiling.'
        ),
      ]),
      group('Changed', [
        item(
          'Domain-neutral follow-up questions',
          'Chat can pause for one precise user decision in any workflow instead of relying on finance-specific question rules.'
        ),
        item(
          'Atomic decisions may include contextual amounts',
          'A question can compare two contextual figures such as income and current budget, while bundled lists of unrelated charges are still rejected as multiple decisions.'
        ),
        item(
          'Unified Memory dialogs',
          'Viewing, editing, and deleting Memory records use one consistent interaction model with compact controls, no internal record IDs, and no warning copy that merely repeats the action.'
        ),
        item(
          'Budget approvals keep financial hierarchy',
          'Compact proposal cards still distinguish the plan total, category amounts, current values, and proposed values instead of flattening every number into the same emphasis.'
        ),
        item(
          'Aggregate tools return aggregate meaning',
          'Income and expense tools no longer include sampled transaction rows, and account, snapshot, and goal projections omit activity dumps that belong to source-detail queries.'
        ),
        item(
          'Three reference types keep separate jobs',
          'Evidence references cite facts, persisted result references reopen stored tool output, and opaque cursors continue a transaction query. One reference can no longer be substituted for another.'
        ),
      ]),
      group('Fixed', [
        item(
          'DeepSeek reasoning completion',
          'DeepSeek has enough output budget for thinking and reliably exits reasoning when producing the final response.'
        ),
        item(
          'Reasoning-only truncation still returns an answer',
          'If the provider stops at its reasoning budget, Vestry records the finish reason and performs one bounded non-thinking synthesis instead of publishing no user-facing result.'
        ),
        item(
          'Commentary keeps paragraphs without blank timeline rows',
          'Provider-owned leading and trailing whitespace is removed while intentional paragraph breaks remain; empty commentary never becomes a durable work item.'
        ),
        item(
          'Stable Qwen session titles',
          'Streaming title generation now waits for the complete Qwen output and persists one stable conversation label instead of a partial title fragment.'
        ),
        item(
          'Transaction searches stay within the requested result set',
          'Pagination continues only through the returned opaque cursor with unchanged filters, and evidence references cannot drift beyond the transactions included in the original query.'
        ),
        item(
          'Stored-result fetch cannot impersonate pagination',
          'The result hydration tool rejects evidence references and cannot be used to fetch the next transaction page; the canonical transaction query owns continuation.'
        ),
        item(
          'Cross-currency sorting stays meaningful',
          'Amount sorting and filtering require one selected currency, while multi-currency result sets retain transaction-date ordering instead of comparing unconverted amounts.'
        ),
        item(
          'Clearer working-state spacing',
          'The transcript reserves enough bottom space for the active work pill and composer, preventing the newest response from sitting under absolutely positioned processing chrome.'
        ),
        item(
          'Account goal projections stay bounded',
          'Quant no longer pulls full transaction payloads into account-goal projections when dedicated account, position, and goal fields are sufficient.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.63',
    'Jul 27, 2026',
    ['Architecture', 'Frontend', 'Transactions'],
    "Long-running Chat and installment schedules",
    "Chat now preserves completed tools, active skills, and the current objective when compressing a long conversation. Installment creation, previews, confirmation, payments, and analysis follow the same contractual schedule, with repair states for older plans and protection against duplicate payments. Automations gain advanced triggers, readable trigger summaries, and compact unread counts; editing a schedule preserves its advanced conditions. Onboarding runs only when selected. This release also improves tool discovery, recurring statement amounts, packaged sign-in, desktop startup recovery, and Settings readiness, while keeping Automation Memory separate from ordinary user turns.",
    [
      group('Highlights', [
        item(
          'Compaction that preserves active work',
          'When a conversation approaches a model’s context limit, Vestry condenses older material while preserving the active objective, completed work, pending tools, and continuation path. The conversation can keep moving without asking you to restate the task.'
        ),
        item(
          'Contractual installment lifecycle',
          'Installment creation, imported plans, schedules, fees, proposals, confirmation, payment, and automatic posting now follow one lifecycle. Amount and fee bases are explicit, repeated payment requests are idempotent, and older plans surface a repair state when they cannot be normalized safely.'
        ),
        item(
          'Automation events arrive once and remain visible',
          'Scheduled and event-driven attempts use an atomic delivery lease, durable result relay, and explicit unread state. A completed event cannot disappear before the workspace receives it or execute twice after a retry.'
        ),
        item(
          'Searchable tools follow one calling path',
          'Capabilities outside the direct tool set are found by exact name and then invoked through their returned versioned reference. Undiscovered or stale names fail clearly instead of bypassing the catalogue.'
        ),
      ]),
      group('Added', [
        item(
          'Explicitly opt-in onboarding',
          'Users choose when to begin guided setup instead of being forced into an unfinished workspace flow.'
        ),
        item(
          'Advanced Automation triggers',
          'Complex trigger definitions remain editable and visible in the Automation workspace.'
        ),
        item(
          'Canonical installment preview',
          'Creating an installment begins with a preview of amount basis, fee basis, schedule, payment count, and account impact before the plan is confirmed.'
        ),
        item(
          'Idempotent installment payments',
          'Each payment request carries a stable identity, so retrying a delayed or interrupted request cannot post the same installment twice.'
        ),
        item(
          'Repair state for legacy installment plans',
          'Older plans that cannot be safely normalized are marked as needing repair instead of being silently interpreted under the new schedule and fee rules.'
        ),
        item(
          'Server-authored trigger summaries',
          'Automation schedule, event, and compound-trigger descriptions come from the server-owned trigger contract, keeping list and detail views consistent.'
        ),
        item(
          'Compact Automation unread counts',
          'The workspace reads a dedicated unread-count endpoint and adapts polling to active work instead of hydrating every unread run just to show attention state.'
        ),
        item(
          'Completion before entering the workspace',
          'When guided setup is enabled, its completion sequence finishes before the user enters the main product, avoiding a half-transition between onboarding and the financial workspace.'
        ),
      ]),
      group('Changed', [
        item(
          'Compound triggers carry matching access',
          'An Automation with multiple trigger conditions now derives and enforces the capabilities required by the complete trigger definition, including after editing or resuming a run.'
        ),
        item(
          'Installment inputs converge on one contract',
          'Manual creation, onboarding, CSV imports, legacy imports, and Chat proposals normalize into the same amount, fee, schedule, linkage, and lifecycle fields.'
        ),
        item(
          'One create path replaces legacy settlement forms',
          'Installment creation, editing, confirmation, cards, statistics, and page state now follow the preview-first lifecycle instead of separate create and settle interpretations.'
        ),
        item(
          'Ordinary installment setup hides source internals',
          'Statement and import-source linkage remain available to the system but stay out of the standard creation form unless the workflow actually needs them.'
        ),
        item(
          'Compaction retains completed tools and active skills',
          'The replacement context carries exact completed capability names and currently active skills, allowing the model to continue without rediscovering work or reloading an already active protocol.'
        ),
        item(
          'Tool catalogue lookups are reused',
          'Immutable name and reference indexes plus a cached catalogue revision reduce repeated registry scans during long model-tool loops without changing capability admission.'
        ),
        item(
          'Historical tools keep readable labels',
          'Restored conversations retain human-readable display metadata even when a historical tool has since been retired or is no longer present in the active catalogue.'
        ),
        item(
          'Onboarding stays dormant unless selected',
          'Disabled setup routes redirect without loading profile or setup state, and the ordinary authentication shell leads directly into the product.'
        ),
      ]),
      group('Fixed', [
        item(
          'Reliable Automation delivery',
          'Automation events are leased and delivered once, while progress, unread state, and results remain visible throughout execution instead of disappearing before they reach the workspace.'
        ),
        item(
          'Automation edits preserve advanced triggers',
          'Changing an unrelated name, instruction, or expert setting no longer downgrades an event or compound trigger to a simpler schedule.'
        ),
        item(
          'Automation Memory stays outside user turns',
          'Attempt Memory and unread bookkeeping no longer leak into ordinary Chat turn persistence or make a background event look like a new user-authored request.'
        ),
        item(
          'Tolerant authentication clocks',
          'A small, bounded difference in token issuance, not-before, or expiry clocks no longer invalidates an otherwise valid signed-in session; expired or materially future-dated tokens remain rejected.'
        ),
        item(
          'Discovered tools run consistently',
          'Tools found during a conversation resolve to the versioned catalogue entry and follow the same reliable path from selection through execution and visible result.'
        ),
        item(
          'Bare discovered names resolve only after discovery',
          'A canonical or alias name can be accepted after a matching search grant, while the same undiscovered name receives a precise capability-not-discovered result.'
        ),
        item(
          'Desktop startup recovery',
          'Database, settings, environment, and installed-app checks now fail visibly instead of leaving a frozen or unresponsive process.'
        ),
        item(
          'Pre-ready Desktop failures exit cleanly',
          'Main-process failures before Electron is ready are written to the startup channel and terminate the app instead of leaving a windowless process running indefinitely.'
        ),
        item(
          'Packaged desktop sign-in',
          'Installed builds now receive the authentication service configuration required to exchange a signed-in session with the local sidecar instead of failing with an unavailable-authentication error.'
        ),
        item(
          'Settings no longer freeze before local services are ready',
          'Desktop exports its embedded database and service environment before application Settings can materialize, preventing startup from connecting to a development database and locking the page in an unfinished load.'
        ),
        item(
          'Environment-order regressions fail clearly',
          'If configuration loads before the Desktop environment is exported, startup now identifies the environment stage immediately instead of surfacing a misleading database connection error.'
        ),
        item(
          'Complete installment creation and confirmation',
          'Imported and manually created installment plans converge on the same fee, schedule, proposal, confirmation, and result flow.'
        ),
        item(
          'Installment proposals carry structured permission context',
          'Chat-created plans enter the same canonical create operation with explicit permission fields, rather than a separate proposal path with different accounting behavior.'
        ),
        item(
          'Installment analytics read canonical schedules',
          'Ledger reads, health calculations, onboarding projections, and automatic posting use the normalized schedule and fee bases instead of legacy settle fields.'
        ),
        item(
          'Removed inactive credit grace behavior',
          'The product no longer exposes a grace-period field that had no effect on provider accounting or balances. Statement remainder now comes from the signed, currency-aware ledger calculation used by payment workflows.'
        ),
        item(
          'Statement remainder stays signed and currency-aware',
          'Card payment views consume the backend’s canonical remaining amount, preserving whether the balance is owed or overpaid and the currency in which that state exists.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.64',
    'Jul 28, 2026',
    ['Chat', 'Automations', 'Overview', 'Evidence'],
    "Automation results in Overview",
    "Overview can now display Automation experts with their latest verified result and current attempt state. Long conversations recover from saved context checkpoints, and completed answers remain available when an attribution check needs attention. Streaming tool calls have been aligned across providers, including fixes for repeated DeepSeek argument fragments. Runway replaces duplicate savings statistics, and ledger activity retains its distinct dates and reporting scope. Restored backups, completed question states, proposal links, and financial quantity checks have also been improved, with crash reporting continuing to follow your consent setting.",
    [
      group('Highlights', [
        item(
          'Long-run context recovery',
          'When a run approaches its model context limit, Vestry replaces older context with a bounded summary while retaining the active objective, completed steps, pending tools, committed evidence references, and the exact continuation needed to resume.'
        ),
        item(
          'Answers survive attribution faults',
          'When one claim has incomplete or conflicting evidence, verification records the problem on that claim without discarding an otherwise complete answer. You can still read the result and see exactly what needs caution.'
        ),
        item(
          'Automation experts in Overview',
          'Quant includes an Automation-driven expert workspace with validated expert names, roles, deterministic avatars, latest verified result previews, and the exact state of the active or most recent attempt.'
        ),
        item(
          'One streaming tool-call contract across providers',
          'DeepSeek, GLM, and Qwen now assemble streamed tool names and arguments through the same validated accumulator, reducing provider-specific duplicate or partial execution behavior.'
        ),
      ]),
      group('Added', [
        item(
          'Durable Automation expert identity',
          'Expert name, role, and deterministic avatar metadata persist with the Automation and remain stable across Overview, editing, attempts, and restored sessions.'
        ),
        item(
          'Latest verified result previews',
          'Each expert can surface a compact preview of its most recent verified answer above the financial workspace without treating an unverified or still-running attempt as complete.'
        ),
        item(
          'Exact active-attempt state',
          'Processing, completed, and failed states are derived from the specific active or latest attempt rather than a broad Automation flag, preserving terminal failures instead of repainting them as idle.'
        ),
        item(
          'Distinct ledger activity dates',
          'Transaction queries expose the unique calendar dates found across the complete matched frontier, allowing answers to count documented activity days without inferring events the ledger did not record.'
        ),
        item(
          'Atomic context checkpoints',
          'The compacted conversation and its durable intent frontier commit in one database transaction, preventing a restart from seeing a new summary with an old continuation—or the reverse.'
        ),
      ]),
      group('Changed', [
        item(
          'Runway replaces duplicate savings statistics',
          'Overview uses the expert workspace alongside runway and the core financial position instead of repeating the same savings statistic in multiple regions.'
        ),
        item(
          'Automation results lead the financial workspace',
          'Expert identities and their latest verified work sit above the core financial view, while the obsolete Overview Chat dock has been removed.'
        ),
        item(
          'Pinned compact summaries use a bounded UTF-8 budget',
          'Context replacement follows one deterministic summary instruction and preserves valid character boundaries when retaining recent conversation history.'
        ),
        item(
          'Only committed evidence references replay',
          'A resumed run receives references from the last successfully committed frontier; partial compaction attempts cannot leak unfinished aliases or duplicate consumed tool output.'
        ),
        item(
          'Question and Thinking surfaces settle together',
          'Follow-up questions, controls, composer spacing, and the work timeline use one compact presentation and collapse completed work as soon as the canonical answer arrives.'
        ),
      ]),
      group('Fixed', [
        item(
          'Complete streaming tool calls',
          'Tool calls from supported models retain complete inputs and execute only once. Late or repeated argument fragments cannot mutate a call that was already emitted into the continuation.'
        ),
        item(
          'DeepSeek duplicate argument fragments',
          'Repeated streamed fragments from DeepSeek no longer concatenate into malformed JSON or cause a previously valid tool request to run with corrupted arguments.'
        ),
        item(
          'Reporting scope and activity dates',
          'Ledger activity and financial summaries bind to the requested date, selected ledger, and reporting-currency scope instead of relying on context inferred later.'
        ),
        item(
          'Missing ledgers fail closed',
          'An explicitly requested ledger that is missing or mismatched no longer creates fallback financial context from another available workspace.'
        ),
        item(
          'Usable restored backups',
          'PostgreSQL backup and restore preserve global privileges, and repaired least-privilege grants keep Credit accounting available to both its runtime and administrative roles.'
        ),
        item(
          'Finished Chat question states',
          'Follow-up questions and Thinking presentation settle into the correct completed state and no longer leave the work timeline expanded or animated after the answer arrives.'
        ),
        item(
          'Unique broken references can be repaired',
          'A malformed value reference is repaired only when one canonical current-run candidate satisfies its value and scope; ambiguous references remain visibly unverified.'
        ),
        item(
          'Verification degrades without retracting the answer',
          'If compilation or attribution fails after nonblank provider output exists, Vestry publishes the answer with zero-confidence verification flags instead of returning an empty response.'
        ),
        item(
          'Proposal anchors survive answer verification',
          'Approval and proposal references remain attached to their intended answer position while numeric and source claims are compiled around them.'
        ),
        item(
          'Counts and financial quantities stay distinct',
          'Count semantics, money quantities, and structural table cells use their own binding rules, preventing a table layout or equal-looking number from changing the evidence type.'
        ),
      ]),
      group('Security', [
        item(
          'Crash reporting remains consent-gated',
          'The desktop diagnostic client can initialize early enough to protect startup, but its outbound filter keeps every event on the device until the user has explicitly enabled crash reporting.'
        ),
        item(
          'Restored database privileges stay least-privilege',
          'Backup recovery restores the grants required by the Credit service without broadening ordinary runtime access beyond its intended database role.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.65',
    'Jul 28, 2026',
    ['Memory', 'Evidence', 'Chat', 'Desktop'],
    "Memory initialization and restored evidence",
    "Local Memory now initializes on first use, with quieter desktop startup and clearer recovery guidance. Restored answers retain their tool evidence and verification records. Financial values are matched using their measure, period, currency, and other stated context, so identical numbers from different sources remain distinguishable. Counts and dates are recognized separately from money, and supported tools remain represented in the visible answer. Memory and domain skills also use the same evidence rules, while hosted Memory initialization remains separate from local database setup.",
    [
      group('Highlights', [
        item(
          'Fresh local Memory works on first use',
          'The first public Memory read can create the required local RAG schema and continue normally, removing the setup dead end that previously appeared only after a user opened Memory or restored a session.'
        ),
        item(
          'Restored answers keep their proof frontier',
          'Canonical events, durable run state, verification issues, and generation-time tool snapshots survive PostgreSQL persistence together, so a restored answer can be inspected against the same proof as the live response.'
        ),
        item(
          'Financial values bind by meaning, not resemblance',
          'A quantity must match the structured entity, time period, scenario, measure, unit, and source context that produced it. Vestry no longer ranks partial matches across those facets simply because their visible numbers are equal.'
        ),
      ]),
      group('Added', [
        item(
          'Lazy local RAG bootstrap',
          'Desktop initializes missing local Memory tables and indexes at the read boundary, while hosted or cloud-backed RAG connections remain read-only and never attempt local schema creation.'
        ),
        item(
          'Strict persisted verification events',
          'Verification issues now round-trip through the durable JSON event contract, preserving their structured codes, claim identity, evidence identity, and user-visible caution state.'
        ),
        item(
          'Canonical tool proof in restored runs',
          'The stored run frontier retains the exact tool call and source snapshot needed to reconstruct the visible evidence rather than relying on a later live query.'
        ),
        item(
          'Recoverable release guidance',
          'When a Desktop update cannot continue safely, the startup surface explains the recoverable state and the next available action instead of ending at a generic failure.'
        ),
      ]),
      group('Changed', [
        item(
          'Quiet Desktop startup',
          'The splash screen uses a restrained gray Vestry shimmer while local services and recovery checks complete, keeping startup status visible without competing with the workspace.'
        ),
        item(
          'Packaged workspace shell stays local',
          'Desktop caches its packaged SPA shell so temporary sidecar restarts can continue serving the installed interface rather than falling through to a blank network-style response.'
        ),
        item(
          'Memory follows current evidence-authoring rules',
          'Memory prompts distinguish durable narrative context from live numbers and temporary evidence references, reducing the chance that a recalled value is presented as fresh ledger truth.'
        ),
        item(
          'Domain skills use the same evidence contract',
          'Goal, market, travel, reasoning, and citation workflows now share the same source-preserving rules for numeric claims instead of reintroducing skill-specific shortcuts.'
        ),
        item(
          'Evidence catalogues retain all scope facets',
          'The bounded model view keeps the entity, period, scenario, measure, and unit needed to select a value while the full canonical proof remains outside the prompt.'
        ),
      ]),
      group('Fixed', [
        item(
          'Unitless counts bind as counts',
          'A producer-labeled count can verify a count written without a currency symbol, while an ordinary unitless number cannot reuse an established money binding.'
        ),
        item(
          'Unknown scope cannot inherit a money value',
          'A later quantity with no compatible account, category, entity, or period no longer borrows a previous currency binding simply because the amount matches.'
        ),
        item(
          'Every explicit scope facet must agree',
          'Single-candidate and repeated-value recovery reject conflicts in entity, time, scenario, measure, or unit instead of treating one matching facet as sufficient proof.'
        ),
        item(
          'Formula measures disambiguate equal values',
          'When multiple evidence items share a number, the declared financial measure identifies the valid input rather than a textual nearest-match rule.'
        ),
        item(
          'Natural calendar expressions stay dates',
          'Calendar years in month phrases, fiscal-year labels, slash-formatted dates, and spelled-out quarter/year combinations are no longer mistaken for unsupported financial quantities.'
        ),
        item(
          'Qwen-style budget values verify by scope',
          'Budget answers produced through Qwen can bind their values against the canonical plan, entity, and period instead of losing verification because of provider-specific sentence structure.'
        ),
        item(
          'Verified answers restore completely',
          'Restored sessions keep the same evidence, financial scopes, tool results, verification issues, and source snapshots shown in the original answer.'
        ),
        item(
          'Registered tools reach the visible answer',
          'A capability that executes successfully now carries its canonical evidence through projection, answer compilation, and publication instead of stopping at an internal tool result.'
        ),
        item(
          'Visible-number authoring stays authoritative',
          'Memory and domain prompts no longer override the active citation protocol or reintroduce private evidence aliases into user-facing prose.'
        ),
        item(
          'Recoverable desktop guidance',
          'The splash and update experience use a quiet loading state and explain what users can do after a recoverable release failure.'
        ),
      ]),
      group('Security', [
        item(
          'Scrubbed diagnostics are labeled at the source',
          'Desktop diagnostic events identify privacy-scrubbed log content before it enters error reporting, preserving the product’s opt-in disclosure boundary.'
        ),
        item(
          'Hosted Memory never runs local schema DDL',
          'Automatic schema bootstrap is restricted to the local Desktop store; cloud Memory reads cannot mutate hosted infrastructure as a side effect.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.66',
    'Jul 29, 2026',
    ['Accounts', 'Automations', 'Memory', 'Overview'],
    "Guided account creation",
    "Account creation now follows separate type, details, and review stages, with credit-card controls included in the flow. The desktop app shows update progress, including in the Dock, and waits for the workspace to be ready before opening it. Quant, Overview cards, and period controls use a more consistent layout. Automations complete after their result and Memory work are saved, while evidence issues stay attached to the affected claim. This release also improves Memory startup, provider recovery, saved answers, permission resumes, account creation, and handling of sent drafts and protected card history.",
    [
      group('Highlights', [
        item(
          'One staged account journey',
          'Bank, cash, investment, and credit-card accounts move through account type, account details, and review in one morphing flow. Card-only settings appear only when they apply, without sending users into a separate setup product.'
        ),
        item(
          'Automations must deliver a complete result',
          'Saving an Automation memory or reporting that a tool succeeded can no longer count as the requested outcome. The run completes only after it produces a standalone final answer containing the actual deliverable.'
        ),
        item(
          'Desktop waits for a usable workspace',
          'Electron attaches only after the ledger, Memory schema, packaged resources, and startup lifecycle are ready. Update phases and download progress remain visible instead of revealing a partially initialized app.'
        ),
        item(
          'Evidence problems stay local to the affected claim',
          'Dates, ranges, formulas, repeated amounts, and failed value markers are resolved inside their own claim. An invalid marker can lower that claim’s verification state without deleting its visible value or damaging the rest of the answer.'
        ),
      ]),
      group('Added', [
        item(
          'Account type, details, and review stages',
          'The creation flow preserves context while moving between account choice, currency and opening balance, card configuration, and a final review rather than opening a succession of unrelated dialogs.'
        ),
        item(
          'Credit-card controls inside account setup',
          'Network, limit, statement dates, repayment settings, and funding account controls live inside the shared account journey while remaining absent from ordinary bank, cash, and investment accounts.'
        ),
        item(
          'Packaged currency catalogue',
          'Desktop carries a self-contained currency catalogue so account setup can show supported currencies even before an external service or network resource is available.'
        ),
        item(
          'Desktop update progress',
          'Checking, downloading, downloaded, and installation-ready updater phases flow through trusted Desktop IPC into a compact progress surface.'
        ),
        item(
          'Download progress in the Dock',
          'On macOS, the Dock indicator follows the same updater progress as the in-app surface and clears when the download or update lifecycle ends.'
        ),
        item(
          'Runtime capability-aware Memory navigation',
          'The account menu and Memory workspace read the capabilities advertised by the active runtime before offering Dream, curated Memory, or session-history surfaces.'
        ),
        item(
          'Claim-scoped date and range evidence',
          'Natural-language dates and date ranges can bind to the structured financial period of the claim that contains them, including frozen dates used when the answer is later verified.'
        ),
      ]),
      group('Changed', [
        item(
          'Refined Quant expert workspace',
          'Automation experts use compact identity, relative run time, recent verified results, and quieter card surfaces that fit the surrounding financial workspace.'
        ),
        item(
          'One card system across Overview',
          'KPIs, trends, recent activity, subscriptions, and sidebar panels use shared MetricCard and VestryCard geometry instead of carrying separate padding and elevation rules.'
        ),
        item(
          'Period selection moves into the workspace header',
          'Overview’s date control now sits with the page-level financial context, leaving Profile, expert team, financial position, quick actions, and upcoming payments to form a clearer reading order.'
        ),
        item(
          'Memory initializes before first use',
          'Required Memory and RAG schemas are prepared during startup so an unsupported or damaged service is detected before users open Chat history or Dream.'
        ),
        item(
          'Automation completion follows Memory persistence',
          'The final deliverable is authored only after the Automation’s allowed Memory write has completed, ensuring the saved context and the user-facing result describe the same finished attempt.'
        ),
        item(
          'Fresh capability discovery governs tool execution',
          'A tool found during the current run must still exist in the active catalogue when it executes or resumes. Stale or directly injected grants cannot bypass the current product capability set.'
        ),
      ]),
      group('Fixed', [
        item(
          'Claim-level quantities bind locally',
          'Repeated numbers and explicit failure markers stay attached to the claim and evidence record that produced them instead of matching a similar value elsewhere in the answer.'
        ),
        item(
          'Dates and ranges verify against their financial period',
          'Natural-language dates, date ranges, formula outputs, and frozen evidence dates are checked against the structured period of the claim instead of being matched only by nearby text.'
        ),
        item(
          'Complete Automation deliverables',
          'An Automation cannot finish with only “saved” or “completed” status text after a Memory tool call; the requested report, plan, or other output must still be present.'
        ),
        item(
          'Invalid value markers do not erase numbers',
          'When a model emits a broken evidence marker, Vestry removes the unusable reference but preserves the explicitly written amount and marks only the smallest affected claim for caution.'
        ),
        item(
          'Preview and final verification agree',
          'The live answer preview and the canonical final answer follow the same failed-marker and unsupported-value behavior, preventing numbers from disappearing only when the run settles.'
        ),
        item(
          'Memory startup and recovery',
          'Memory surfaces expose real capability failures, hide unsupported Dream navigation, and restore persisted state safely instead of presenting a blank but apparently healthy workspace.'
        ),
        item(
          'Session-history failure remains visible',
          'When the durable interaction store cannot be trusted, the API reports service unavailability. Legacy summaries may still be used where safe, but they no longer conceal failure of the authoritative history.'
        ),
        item(
          'Persisted answers recover canonical tuple fields',
          'Completed JSON events are revalidated through the typed answer contract, preserving structured spans and tuple-backed fields when a conversation is restored.'
        ),
        item(
          'Unsupported Dream stops polling',
          'Runtimes without Dream no longer keep requesting its status or leave a navigation entry that opens an unavailable product surface.'
        ),
        item(
          'Provider connection recovery',
          'Opaque HTTP connection failures are recognized as retryable even when the provider hides the underlying network message. Desktop also applies the bounded compatibility required by affected Qwen endpoints.'
        ),
        item(
          'Sent drafts stay sent',
          'Chat clears both local and parent draft state before dispatch, so rapid state synchronization cannot echo the submitted message back into the composer.'
        ),
        item(
          'Initialization-only cards can be removed',
          'A temporary credit-card account created during setup can be deleted before it accumulates real history. Opening balance scaffolding and unconfirmed derived statements no longer make an abandoned setup record permanent.'
        ),
        item(
          'Confirmed card history remains protected',
          'Deleting a setup-only card does not weaken financial safeguards: confirmed statements, posted entries, and genuine dependencies continue to block destructive removal.'
        ),
        item(
          'Permission resumes keep resource ordering',
          'A tool that pauses for permission retains deterministic resource scheduling when it resumes, avoiding duplicate or reordered execution around the approval boundary.'
        ),
        item(
          'Account creation resolves on case-sensitive systems',
          'The shared Button import now uses its repository-canonical casing, so the staged form loads consistently in Linux previews as well as macOS Desktop development.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.67',
    'Jul 30, 2026',
    ['Accounts', 'Overview', 'Evidence', 'Chat'],
    "Account archives and historical balances",
    "You can now archive accounts, browse them separately, and restore them in one step while retaining their financial history. Historical balances respect when opening amounts became known, and Overview separates point-in-time holdings from activity during a selected period. Financial answers add record-level evidence for transactions, dates, comparisons, and formulas; restored answers display the same evidence as live results. An empty workspace can create its first budget plan, while charts and expert cards have been refined. This release also improves local Memory and Dream availability, malformed-memory handling, cancellation cleanup, account deletion checks, and comparisons with a zero baseline.",
    [
      group('Highlights', [
        item(
          'Account history respects when an opening balance became known',
          'An opening balance now carries both its effective date and the time it was recorded. Historical balances include only the snapshot and journal activity that existed at that boundary, so entering an older opening date later cannot rewrite an earlier as-of view.'
        ),
        item(
          'Archive accounts without erasing their history',
          'Bank, cash, investment, and credit-card accounts can leave the active workspace without losing their ledger identity. Archived accounts move into a dedicated workspace where they can be restored or, when safe, permanently removed.'
        ),
        item(
          'Overview distinguishes positions from period activity',
          'Net wealth and liquid cash are read at the selected end date, while income and expenses are summed across the selected range. Prior-period comparisons use an adjacent range with the same exact length.'
        ),
        item(
          'Financial answers carry record-level proof',
          'Transaction rows, totals, dates, comparisons, and formulas retain typed identities and source scope. Vestry can bind a number to the exact ledger record or Quant calculation that produced it instead of matching nearby text that happens to look similar.'
        ),
        item(
          'Completed answers survive failure and restore',
          'A finished answer remains available if a later provider, tool, persistence, or attribution step fails. Reopening the conversation reconstructs the same answer document, evidence graph, and unsupported-value warnings shown during the live run.'
        ),
      ]),
      group('Added', [
        item(
          'Effective and recorded dates for opening balances',
          'Account creation records when the opening position applies and when it entered Vestry. These two boundaries keep historical position calculations deterministic even when an account is added retroactively.'
        ),
        item(
          'Archived accounts workspace',
          'A dedicated view lists inactive accounts separately from the everyday account list, with the lifecycle state and available recovery actions kept in one place.'
        ),
        item(
          'One-step account restore',
          'Restoring an archived account returns it to active balances, account selectors, and its existing detail timeline without recreating the account or its history.'
        ),
        item(
          'Protected permanent account removal',
          'Permanent deletion is now a distinct action with explicit safeguards. Posted financial history and active dependencies continue to protect the account, while removable setup-only or voided history no longer leaves an abandoned account trapped forever.'
        ),
        item(
          'Exact as-of positions for Overview',
          'A dedicated position read returns net wealth, liquid assets, and reporting currency at a requested date, giving Overview a single source for end-of-period holdings.'
        ),
        item(
          'Explicit previous-period bounds',
          'Every comparison carries the start and end dates of both the current and previous periods, making month-over-month and trailing-period changes inspectable rather than implied.'
        ),
        item(
          'Transaction record evidence',
          'Transaction date, description, and amount are published together under the source record that owns them. Tables can therefore preserve row identity while keeping each displayed field independently verifiable.'
        ),
        item(
          'Complete returned-period totals',
          'Transaction searches now publish deterministic totals and counts by month and currency for the complete returned set, with the same query scope and source revision used to verify the result.'
        ),
        item(
          'Distinct transaction activity dates',
          'Ledger searches expose both the exact activity dates and their distinct count. Vestry describes these as transaction activity—not inferred meetings or events the ledger did not prove.'
        ),
        item(
          'Typed evidence for dates and text',
          'Dates, descriptions, and other literal fields now have their own canonical identity instead of being forced into a numeric evidence shape or inferred from their display label.'
        ),
        item(
          'Typed comparison and change evidence',
          'Quant income and expense comparisons include the prior total, absolute change, percentage change, exact period bounds, and the formula relationship connecting them.'
        ),
        item(
          'Discoverable formula calculator',
          'The exact Quant formula capability can now be found through tool search when a financial answer needs arithmetic beyond the totals already published by Ledger or Quant.'
        ),
        item(
          'First budget plan from an empty workspace',
          'Budget proposals can establish the first complete monthly plan when no effective plan exists, while retaining an explicit empty baseline for later review and revision.'
        ),
        item(
          'Frontend-compatible reconciliation dates',
          'Reconciliation accepts the ISO date shape sent by the app, removing a wire-format mismatch between the account workflow and the ledger service.'
        ),
      ]),
      group('Changed', [
        item(
          'Archived accounts leave active financial views',
          'Once archived, an account is excluded from active balances and account selectors until it is restored. Its historical ledger records remain intact for past reporting and audit.'
        ),
        item(
          'Positions and flows follow different time semantics',
          'Overview no longer treats holdings and activity as if they were the same kind of metric: net wealth and cash use the range endpoint, while income and expenses use the full inclusive interval.'
        ),
        item(
          'Canonical trailing-period selection',
          'Six- and twelve-month views use one shared period grammar across Overview and Quant. Unsupported period tokens are rejected instead of silently producing a differently scoped result.'
        ),
        item(
          'Daily detail for shorter ranges',
          'Short selected ranges pin the wealth series to the requested start and end dates with daily detail, while longer views retain a readable monthly cadence.'
        ),
        item(
          'Automation previews share one request per session',
          'Overview deduplicates preview reads for the same Automation session and polls only work that is queued or running, reducing repeated requests and stale updates.'
        ),
        item(
          'Cleaner expert cards',
          'Quant expert cards give more space to the result and recent work by removing redundant skill pills and tightening the surrounding Overview presentation.'
        ),
        item(
          'Edge-safe chart inspection',
          'Chart tooltips keep their date label inside the plotting area, and dense series use discrete interaction so inspecting more than sixty observations remains predictable.'
        ),
        item(
          'Memory and Dream enabled for the local app',
          'The signed Desktop runtime now explicitly enables tiered Memory, curated Memory, and Dream instead of inheriting a server default that could leave those local capabilities unavailable.'
        ),
        item(
          'Document navigation returns the app shell',
          'Opening or refreshing an application route in Desktop returns the SPA for browser document requests, while JSON requests on the same path continue to reach the API and startup protection remains in force.'
        ),
        item(
          'Live ledger evidence outranks remembered values',
          'When a current ledger result and an older Memory or Dream value describe the same metric, the live financial record is treated as authoritative for the current answer.'
        ),
        item(
          'Scope follows Chinese headings and report structure',
          'Evidence binding now understands the temporal and subject scope established by Chinese headings, report titles, tables, and surrounding sections instead of depending on English lexical aliases.'
        ),
        item(
          'Comparison tables retain their formulas',
          'A table can present current value, previous value, change, and growth rate while preserving exact decimal inputs and the declared rounded presentation for every derived cell.'
        ),
        item(
          'Transaction views expose only referenced fields',
          'The model-facing transaction view groups date, description, and amount under their record identity and removes unreferenced raw duplicates, reducing the chance that an answer cites the right value from the wrong row.'
        ),
        item(
          'Short evidence references stay inside one run',
          'Compact value and record references are derived from an immutable run snapshot for answer authoring. Canonical evidence identities remain server-owned, and the short forms are neither persisted nor replayed into later turns.'
        ),
        item(
          'Formula inputs resolve to canonical evidence',
          'Calculations can accept current-run evidence references, resolve them back to canonical source values, and retain the exact tool arguments needed to replay the formula.'
        ),
        item(
          'Structured tool arguments follow their schema',
          'JSON-encoded objects and arrays are decoded only where the declared tool schema permits them. Nested structures are normalized recursively without coercing unrelated scalar text.'
        ),
        item(
          'Live previews converge on one canonical answer',
          'Chat can show the model draft while work is in progress without requiring a second hidden answer-submission pass. Finalization still publishes one verified AnswerDocument as the durable result.'
        ),
        item(
          'One attribution contract from backend to UI',
          'Literal identity, quantity identity, presentations, source spans, and graph fields now use the same generated wire shape in the API, frontend parser, live stream, and completed-run payload.'
        ),
      ]),
      group('Fixed', [
        item(
          'Future opening snapshots cannot alter the past',
          'Opening dates in the future are rejected, and a snapshot recorded later is excluded from earlier as-of balances even when its effective date is older.'
        ),
        item(
          'Account deletion respects real financial history',
          'Confirmed statements, posted entries, and active dependencies continue to block destructive deletion; unconfirmed derived statements and voided history are handled according to their actual ledger effect.'
        ),
        item(
          'Disabled Memory stops retrying',
          'An explicit feature-disabled response ends Memory, Dream, and profile polling immediately instead of entering a retry loop that can keep the local workspace busy.'
        ),
        item(
          'One malformed Memory row no longer breaks retrieval',
          'Similarity search skips a corrupted stored snapshot and continues returning the remaining valid memories instead of failing the entire result set.'
        ),
        item(
          'Equal values from different sources stay distinct',
          'Two evidence records with the same numeric value are no longer collapsed when they came from different calls, records, periods, or authorities.'
        ),
        item(
          'Evidence retries remain stable',
          'Repeating the same source call yields the same evidence identity, while a retry that changes the underlying result is treated as a conflict rather than silently replacing the earlier proof.'
        ),
        item(
          'Imported evidence retains its origin',
          'When evidence is reused across turns, its original run and call remain attached so a restored answer does not misrepresent historical proof as a new live observation.'
        ),
        item(
          'Evidence graphs authenticate semantic fields',
          'Graph hashes now include typed literal, quantity, authority, and presentation semantics while still reading older saved graphs that predate those fields.'
        ),
        item(
          'Explicit ledger selection fails closed',
          'If a requested ledger does not exist or is inaccessible, Vestry no longer falls back to another available ledger. Automatic singleton selection remains limited to requests that did not name a ledger.'
        ),
        item(
          'Evidence cannot cross ledger boundaries',
          'A stored source snapshot is rejected when its query scope names a different ledger, preventing a value from one financial workspace from verifying a claim about another.'
        ),
        item(
          'Zero-baseline comparisons do not invent growth',
          'When the previous-period total is zero, the absolute change remains available but the percentage change is omitted instead of displaying a misleading zero or infinite rate.'
        ),
        item(
          'Formula conversions use deterministic units',
          'Ratio-to-percentage and month-to-year conversion inputs receive their canonical unit only when the declared conversion permits it, and conflicting dimensions are rejected before the calculation runs.'
        ),
        item(
          'Rounded values bind only through declared presentations',
          'A displayed rounded amount verifies only when the producer declared that presentation transform. Approximate or nearest-value matching cannot attach an unsupported copy to a source number.'
        ),
        item(
          'Unsupported numbers remain readable',
          'An explicit numeric statement without sufficient evidence stays visible and receives a claim-local unsupported marker rather than being replaced with an ellipsis or hidden from the answer.'
        ),
        item(
          'Numbered headings are not mistaken for quantities',
          'Structural labels such as “1.” in a report heading are recognized as document structure, preventing false bare-number warnings in otherwise verified answers.'
        ),
        item(
          'Historical Dream values require their own proof',
          'A number remembered from Dream or profile history cannot inherit the authority of a current ledger value merely because the text or amount matches; it needs an explicit historical evidence link.'
        ),
        item(
          'Unknown evidence handles are never guessed',
          'Malformed or unknown opaque references are left unbound and flagged locally instead of being repaired to the nearest-looking current-run value.'
        ),
        item(
          'Tool failures hide validation internals',
          'Failed tool rows show a bounded product error without replaying raw model arguments, validation traces, schema dumps, or provider implementation details into the conversation.'
        ),
        item(
          'Incomplete provider tool calls fail safely',
          'Qwen and DeepSeek structured calls are completed only when a valid tool name and argument object are present. Truncated or ambiguous calls cannot be executed as if they were complete.'
        ),
        item(
          'Final answers remain live across downstream failures',
          'Once a complete answer has been produced, a later provider, tool, attribution, or terminal-persistence failure no longer retracts it or turns the visible response back into thinking.'
        ),
        item(
          'Live and restored evidence render identically',
          'Bound values, explicit unsupported values, evidence spans, assessments, and graph hashes survive transcript hydration without losing text or creating false bindings.'
        ),
        item(
          'Transaction tables bind every source-owned field',
          'Dates, descriptions, and amounts in a transaction row bind through their producer-owned record identity, including natural-language and Markdown table layouts.'
        ),
        item(
          'Stopped runs clear durable pending work',
          'Stopping an active or replayed response abandons its pending intent, repairs persisted permission continuations, emits a terminal state, and clears processing even when no live task survived a Desktop restart.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.68',
    'Jul 30, 2026',
    ['Overview', 'Search', 'Evidence', 'Transactions'],
    "Global search and Overview timelines",
    "Global search now covers eight types of workspace records, with recent work, fuzzy matching, settings search, and direct transaction editing. Overview uses a shared timeline for wealth, cash flow, categories, budgets, and Automation context, with daily detail for short ranges and equal-length prior-period comparisons. Account setup preserves its place and updates card previews as you edit. Transactions use one create-and-edit dialog, CSV review adapts to the available space, and the first Dream profile starts as an editable draft. This release also improves advanced Automation triggers, evidence in comparison tables, statement states, and search behavior when Memory is unavailable.",
    [
      group('Highlights', [
        item(
          'One financial timeline across Overview',
          'Net worth, liquid cash, income, expenses, KPI comparisons, charts, and spending panels now share one inclusive date range. Changing the period updates the whole workspace without combining differently scoped reads.'
        ),
        item(
          'Search across Vestry',
          'A new command palette finds conversations, transactions, accounts, goals, subscriptions, installments, Memory, Dream, and settings from anywhere in the app. Results stay grouped by type and open directly into the relevant workspace.'
        ),
        item(
          'Financial comparisons with their proof intact',
          'Ledger and Quant results now publish dated, scope-aware observations for period totals, monthly trends, category changes, and individual transactions. Vestry can explain a comparison without detaching the displayed number from the record or calculation that produced it.'
        ),
        item(
          'Transactions open where you find them',
          'Search results and the Transactions journal now open the same complete editor. The detail read includes the editable journal fields, reporting-currency value, and available foreign-exchange context before you make a change.'
        ),
        item(
          'Account setup keeps its place',
          'The three-step account flow now morphs between card details, account details, and review while preserving the surrounding card preview. The layout follows the content instead of jumping between disconnected forms.'
        ),
      ]),
      group('Added', [
        item(
          'Grouped search for eight product record types',
          'Search covers conversations, transactions, accounts, goals, subscriptions, installments, Memory entries, and Dream content through one authenticated, actor-scoped result set.'
        ),
        item(
          'Recent work before you type',
          'Opening search with an empty query shows recently changed records, making it useful as a quick switcher as well as a text search.'
        ),
        item(
          'A clear empty-search state',
          'Queries with no matching records keep an explicit No results found message in the result area instead of leaving the palette blank.'
        ),
        item(
          'Searchable settings',
          'Profile, privacy, categories, CSV imports, AI models, provider keys, usage, skills, Memory, archived chats, Desktop settings, and eligible developer tools can be found by their names and related terms.'
        ),
        item(
          'Direct transaction editing from search',
          'Selecting a transaction result loads that exact record and opens it in the shared editor without sending you through the journal first.'
        ),
        item(
          'Global create shortcuts',
          'New transaction and New chat appear as suggested search commands and are available directly with Command/Ctrl–T and Command/Ctrl–N. Command/Ctrl–K opens search.'
        ),
        item(
          'Financial context inside search results',
          'Account results can carry their current balance, subscriptions retain cadence details, and installments show paid-versus-remaining amounts with progress.'
        ),
        item(
          'Server-ranked fuzzy matching',
          'Titles and relevant record text are ranked together, including close spellings, while result limits are applied independently to each group.'
        ),
        item(
          'Desktop search support',
          'The packaged Desktop data runtime now includes and verifies the fuzzy-matching capability required by global search before the app starts.'
        ),
        item(
          'Actual position series for wealth',
          'Overview receives dated net-worth and liquid-cash positions taken from the ledger at each chart boundary instead of reconstructing wealth from income and spending.'
        ),
        item(
          'Date-clipped cash-flow buckets',
          'Income and expense charts receive exact inclusive buckets, including partial first and last months when the selected range begins or ends mid-month.'
        ),
        item(
          'Equal-length prior-period comparisons',
          'Income and expense comparisons use the immediately preceding range with the same number of calendar days as the selected period.'
        ),
        item(
          'A starter structure for the first Dream profile',
          'New Dream workspaces begin with editable sections for cash flow, spending patterns, risk and constraints, goals and upcoming events, and the evidence boundary.'
        ),
        item(
          'Canonical single-transaction details',
          'A dedicated transaction read returns the same editable projection used by the journal, including source and destination accounts, category, tags, exclusions, original and settled amounts, and available FX rates, fees, and gain or loss.'
        ),
        item(
          'Budgeting in primary navigation',
          'Budgeting moves into the main Core Ledger navigation so it is reachable alongside the other everyday financial workspaces rather than through settings.'
        ),
        item(
          'Card brands in account setup',
          'Credit-card setup adds a visual network selector for Visa, Mastercard, UnionPay, American Express, and JCB, reflected immediately on the card preview.'
        ),
      ]),
      group('Changed', [
        item(
          'Overview KPIs use canonical totals',
          'The headline net worth, liquid assets, income, and expense values now come from the same period response as the charts beneath them.'
        ),
        item(
          'Stock and flow metrics keep different meanings',
          'Net worth and liquid cash compare actual positions at range boundaries, while income and expenses compare accumulated activity across the selected and prior periods.'
        ),
        item(
          'Daily detail for short periods, monthly context for longer ones',
          'Overview receives an explicit daily or monthly granularity from the period service, so chart spacing and labels no longer infer cadence from formatted dates.'
        ),
        item(
          'Honest comparisons across zero',
          'When net worth or another position crosses zero, Overview shows the absolute change and a clear crossed-zero state instead of manufacturing a misleading percentage.'
        ),
        item(
          'Spending categories follow the page period',
          'The spending total and category breakdown now request the same start and end dates as the rest of Overview.'
        ),
        item(
          'Budget and Automation context follows the selected period',
          'Budget usage and Automation previews stay attached to the same Overview date selection as the KPI and spending surfaces around them.'
        ),
        item(
          'Unavailable changes stay unavailable',
          'A zero baseline or cross-zero comparison is represented as unavailable with a reason, rather than being displayed as zero or an extreme sentinel percentage.'
        ),
        item(
          'Account steps animate as one surface',
          'Fields enter in a short cascade, the outgoing step recedes in place, and the form height follows each step. Reduced-motion preferences skip the transitions.'
        ),
        item(
          'Card details update in the preview',
          'The masked card number reveals entered digits progressively, confirms a complete last-four entry, and keeps the selected network mark visible through review.'
        ),
        item(
          'Credit-card validation follows visible choices',
          'Credit limit and fixed minimum-payment precision are validated only when those credit-card fields apply, while the final review step submits through the same guarded form path.'
        ),
        item(
          'CSV review rows flex with the workspace',
          'Selection, description, category, date, amount, and account columns now share available width within usable minimums instead of reserving a fixed desktop-sized grid.'
        ),
        item(
          'CSV column mapping uses space before scrolling',
          'Source columns expand evenly across the mapping canvas and introduce horizontal scrolling only when the file has more columns than the workspace can legibly contain.'
        ),
        item(
          'Goals focus on goal-specific progress',
          'The duplicate generic financial-indicators panel is removed while each goal retains its current value, target, health, tracking details, and Quant-backed metrics.'
        ),
        item(
          'One transaction dialog for create and edit',
          'The journal now reuses the same form and dialog shell for manual entry and existing records, including category or tag context from the current view.'
        ),
        item(
          'One settings navigation catalog',
          'The Settings sidebar and global search now draw from the same destinations and keywords, keeping availability and route names aligned across both surfaces.'
        ),
        item(
          'Search remains available in every shell mode',
          'The search control is integrated into expanded navigation, collapsed navigation, and the Desktop peek surface with the same commands and destinations.'
        ),
        item(
          'Human-readable Automation conversations in search',
          'Automation run sessions use their visible Automation title in results instead of exposing the internal run-attempt suffix.'
        ),
        item(
          'Complete-match totals for transaction answers',
          'A query can publish the total for every matched transaction and dated subtotals separately from the current page, so an answer does not mistake returned rows for the full result set.'
        ),
        item(
          'Every transaction field can carry evidence',
          'Dates, descriptions, individual amounts, and same-day totals retain record-level identities that can be cited independently in lists and tables.'
        ),
        item(
          'Monthly income, expense, and net-flow evidence',
          'Each cash-flow month now carries its own period and measure identity, while the whole-window net value retains the inputs used to derive it.'
        ),
        item(
          'Ranked category-change evidence',
          'Expense comparisons preserve current and previous category amounts, change amounts, change rates, and share changes, allowing the largest movements to be explained with their underlying periods.'
        ),
        item(
          'Memory stores context, not duplicate records',
          'Accounts, transactions, budgets, goals, subscriptions, Automations, and other product-owned records stay with their owning tools. Durable preferences and explanatory context remain eligible for Memory, while live numbers and turn-local evidence syntax do not.'
        ),
        item(
          'Standard Transactions typography',
          'The Transactions workspace returns to the same standard type scale and density as the rest of the main app after an inherited compact scope made the page inconsistent.'
        ),
        item(
          'Point-in-time and cash-flow claims stay distinct',
          'A single balance observation cannot be presented as net-worth growth, and cash flow can establish saving changes without being treated as proof of a wealth change.'
        ),
      ]),
      group('Fixed', [
        item(
          'Complex Automation triggers execute across supported models',
          'Nested schedule, event, and grouped trigger definitions are sent through provider-native JSON Schema instead of being flattened into a shape Gemini cannot execute.'
        ),
        item(
          'Canonical schedule and event structures',
          'Automation creation validates cron and one-time schedules, event conditions, and AND/OR trigger groups against the same versioned structure used at runtime.'
        ),
        item(
          'Encoded nested tool inputs are recovered safely',
          'When a provider returns a JSON object or array as an encoded string, Vestry normalizes it according to the declared field schema without coercing unrelated scalar values.'
        ),
        item(
          'Automation errors point to the field to change',
          'Invalid create, update, pause, or trigger inputs report the actionable path and requirement without echoing private model arguments, internal schemas, or validator traces.'
        ),
        item(
          'Approved tools complete only once',
          'Cumulative permission events now release each continuation exactly once, preventing an earlier approval from being completed again when a later tool request arrives.'
        ),
        item(
          'Search survives an unavailable Memory source',
          'Ledger results remain usable when conversations, Memory, or Dream search is temporarily unavailable, and the missing groups are reported without collapsing the entire result set.'
        ),
        item(
          'Search failures do not expose storage details',
          'A failed search returns a stable temporary-unavailable message instead of leaking database addresses or repository exception text.'
        ),
        item(
          'The first Dream profile is not saved before you edit',
          'The starter outline remains local on initial load. A server revision is created only after an actual edit is saved, preserving an intentional first version.'
        ),
        item(
          'Manually closed statements show their lifecycle state',
          'An unpaid cycle closed by the user is labeled closed rather than overdue while retaining its remaining balance, close date, and statement details. Naturally closed overdue cycles remain overdue.'
        ),
        item(
          'Every amount in a transaction table stays attributable',
          'Answers with many transaction rows can resolve each short value reference to its own canonical amount instead of leaving later rows as unverified visible numbers.'
        ),
        item(
          'Evidence tables recover from accidental code fences',
          'A Markdown table containing financial evidence is restored as a normal table when a model mistakenly wraps it as code, preserving its values and citations.'
        ),
        item(
          'Single-transaction reads preserve currency context',
          'Opening a transaction by ID uses the same reporting-currency conversion and FX metadata as the journal list, and a missing actor-owned record returns a scoped not-found response.'
        ),
        item(
          'Transaction dialogs stay open while saving',
          'Escape, outside clicks, and close actions no longer dismiss a create or edit dialog while its transaction is still being submitted.'
        ),
        item(
          'Invalid Overview ranges fail safely',
          'Reversed or unsupported date ranges and internal period-read failures no longer surface implementation details, while successful responses preserve one reporting currency throughout the read.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.69',
    'Jul 31, 2026',
    ['Automation', 'Quant', 'Overview'],
    "Automation workspaces",
    "Automations now have a dedicated setup workspace with local-time schedules, selected weekdays, one-time runs, transaction events, filters, and combined triggers. You can choose permitted tools and skills and use model assistance to refine instructions. Verified results are saved as documents and shown in Overview with status-aware expert cards. Quant trends open into dedicated metric pages that retain the selected period. Budget progress shows both spent and planned amounts, while charts, sparklines, financial colors, and large values have been refined. This release also fixes savings-rate ranges and keeps search and sidebar state independent.",
    [
      group('Highlights', [
        item(
          'A complete Automation setup workspace',
          'Creating and editing now happens on routed workspace pages where instructions, model, schedule, events, capabilities, and skills can be configured without losing the Automation roster or detail context.'
        ),
        item(
          'Verified results become durable documents',
          'A successful run stores its verified title, summary, full answer, document identity, and content digest before it is presented as the Automation’s latest result.'
        ),
        item(
          'Expert result cards on Overview',
          'Overview reads the stored verified result directly and presents its real headline and summary instead of reconstructing a preview from Chat session history.'
        ),
        item(
          'Quant trends that open into detail',
          'Net wealth, cash, income, and expenses gain period-aware sparklines and dedicated detail routes that retain the selected preset or custom date range.'
        ),
      ]),
      group('Added', [
        item(
          'Day, week, and month intervals',
          'Recurring Automations can run every chosen number of days, weeks, or months from an explicit anchor date.'
        ),
        item(
          'Selected weekdays for weekly schedules',
          'Weekly and multi-week intervals can target specific weekdays while preserving the intended cadence between eligible weeks.'
        ),
        item(
          'Local-time scheduling',
          'Schedules retain the Automation timezone and local wall-clock time, calculate the next run from that calendar, and expose a readable trigger summary.'
        ),
        item(
          'One-time Automation runs',
          'The builder can schedule one future date and time, storing the resulting instant with its timezone conversion.'
        ),
        item(
          'Transaction event triggers',
          'Automations can react when a ledger transaction is created, updated, or deleted instead of waiting for a clock schedule.'
        ),
        item(
          'Transaction trigger filters',
          'Event triggers can narrow matches by description, transaction type, amount, category, currency, or tag with field-appropriate operators and values.'
        ),
        item(
          'Additive event conditions',
          'More than one transaction condition can be added to the same trigger and saved as a combined AND filter.'
        ),
        item(
          'Signal accumulation triggers',
          'A trigger can count matching events or sum transaction value over an hour, day, or week window and run when the configured threshold is reached.'
        ),
        item(
          'Multiple trigger trees',
          'Schedules and event conditions can be combined under AND or OR logic, while existing advanced trigger trees remain intact when they cannot be represented by the manual editor.'
        ),
        item(
          'Searchable capability controls',
          'The setup workspace can search and select the tools an Automation may use, including unavailable-state and retry feedback when the capability catalog cannot load.'
        ),
        item(
          'Searchable skill controls',
          'Skills can be selected in the same workspace, with selected values kept visible and their associated capabilities surfaced as suggestions.'
        ),
        item(
          'Model-assisted instruction improvement',
          'Vestry can rewrite an Automation instruction using its selected model, skills, enabled capabilities, and prohibited access as the editing context.'
        ),
        item(
          'Typed Automation result payloads',
          'Run history returns one typed result containing the verified title, concise summary, complete text, document ID, digest, source, and verification state.'
        ),
        item(
          'Result-aware expert card states',
          'Expert cards distinguish not run yet, queued or running, awaiting a decision, failed, and completed-with-result states without presenting stale content as current.'
        ),
        item(
          'A local expert-card cover library',
          'Overview uses locally bundled gradient artwork for expert cards and keeps the cards in a horizontally navigable team layout.'
        ),
        item(
          'Four Quant metric routes',
          'Net wealth, cash, income, and expense trends each open on their own route with the relevant metric fixed as the detail view.'
        ),
      ]),
      group('Changed', [
        item(
          'Automation creation moved out of a modal',
          'Create and edit flows now share the Automations workspace header, roster, detail navigation, and page-level save or cancel actions.'
        ),
        item(
          'Capabilities define unattended access',
          'The server derives unattended tool grants from enabled capabilities, so the client no longer submits a separate grant list or calls a grant-inference endpoint.'
        ),
        item(
          'Scoped grants survive compatible edits',
          'When a capability remains enabled, its existing account or user scope is retained; newly enabled capabilities receive their server-owned default scope.'
        ),
        item(
          'One Automation identity everywhere',
          'REST responses, Chat tools, normalized reads, and result cards use the canonical Automation name with deterministic avatar metadata instead of separate expert name and role fields.'
        ),
        item(
          'Legacy recurring schedules become structured controls',
          'Recognized cron schedules, including a selected Saturday and time, hydrate into ordinary interval controls rather than exposing a raw expression.'
        ),
        item(
          'Advanced triggers remain protected',
          'When an existing event tree cannot be safely represented in the manual editor, saving other settings leaves that trigger unchanged and clearly labels it as advanced.'
        ),
        item(
          'Selected builder values stay first',
          'Capability and skill menus prioritize existing selections, retain enabled capabilities that are no longer in the current catalog, and keep search within each menu.'
        ),
        item(
          'Transaction filters use field-specific controls',
          'Category filters use leaf paths, transaction types use their constrained options, and amount, currency, tag, and text filters receive inputs that match their value type.'
        ),
        item(
          'Signal windows read as one condition',
          'Function, event, window size, time unit, comparison, and threshold are grouped into a compact signal rule instead of scattered generic trigger fields.'
        ),
        item(
          'Verified results persist before completion',
          'The verified result is persisted before the run’s terminal completion is published, and the same typed document survives API reads and replay.'
        ),
        item(
          'Result headlines come from verified content',
          'Cards prefer the result’s heading and following summary, with a verified sentence or list item used as a bounded fallback when the answer has no heading.'
        ),
        item(
          'Budget progress shows both amounts',
          'Overview keeps the utilization percentage but also shows actual spending beside the total monthly budget in the reporting currency.'
        ),
        item(
          'KPI sparklines share the selected period',
          'Net wealth and cash use position points while income and expenses use period flow buckets, so each mini trend matches the range shown on Overview.'
        ),
        item(
          'Expense trends invert financial color meaning',
          'Above-baseline spending uses the adverse color direction while favorable net wealth, cash, and income movement retain the standard positive treatment.'
        ),
        item(
          'Trend gradients split at the starting baseline',
          'Each sparkline separates the area and line above and below its first observation, making direction visible without adding another comparison label.'
        ),
        item(
          'Large KPI values wrap safely',
          'Amount and trend content can wrap within a KPI card on narrower widths instead of colliding with the sparkline.'
        ),
        item(
          'Metric routes preserve period filters',
          'Opening a detail page carries the current preset, or the exact start and end dates for a custom range, into the route and its period selector.'
        ),
        item(
          'Full trend exploration moved into metric pages',
          'Overview keeps the four compact KPI trends, while the larger chart experience moves to the corresponding net wealth, cash, income, or expense detail route.'
        ),
        item(
          'Cash detail stays focused on cash',
          'The cash route uses liquid-asset position points and omits an unrelated metric toggle.'
        ),
        item(
          'Overview activity follows the active dates',
          'Recent transactions receive the same resolved start and end dates as the selected Overview period instead of remaining an unscoped latest list.'
        ),
        item(
          'Overview hierarchy is more consistent',
          'External section titles, card shadows, supporting panels, and the main-width constraint are aligned into one quieter Quant composition.'
        ),
        item(
          'Overview adopts a focused large-screen width',
          'On large displays the main Overview workspace is centered at a narrower width, keeping KPI and supporting panels visually connected.'
        ),
      ]),
      group('Fixed', [
        item(
          'Exact savings-rate ranges',
          'Savings rates retain canonical Decimal cash-flow values before producing the ratio and percentage, avoiding underflow or overflow for very small and very large finite amounts.'
        ),
        item(
          'Ratio and percentage remain distinct',
          'The same savings result keeps its fractional ratio and percentage-point presentation explicit instead of treating the two units as interchangeable.'
        ),
        item(
          'Independent search and sidebar state',
          'Opening global search closes an active sidebar peek and suppresses the left-edge hover trigger while the command palette is visible.'
        ),
        item(
          'Sidebar peek returns after search closes',
          'Dismissing global search restores the collapsed sidebar’s ordinary hover-peek behavior instead of leaving navigation permanently suppressed.'
        ),
      ]),
    ]
  ),
  release(
    '0.1.70',
    'Jul 31, 2026',
    ['Chat UI', 'Streaming'],
    "Chat tool activity",
    "Chat now keeps a sequence of reads, searches, skills, and commands expanded for the duration of the active run. Completed steps remain visible beside the next step, without collapsing between calls. Your manual expansion choices take precedence; otherwise, the group returns to a compact activity summary when the run finishes.",
    [
      group('Highlights', [
        item(
          'Serial tool groups remain open during active work',
          'A sequence of reads, searches, skills, and commands stays expanded for the full lifetime of the Chat run, so completed steps and the next active step remain visible together.'
        ),
      ]),
      group('Changed', [
        item(
          'Manual expansion remains your choice',
          'Opening or closing a tool group yourself overrides the automatic state, and that choice remains in place as later tool events arrive.'
        ),
        item(
          'Completed groups return to a compact summary',
          'When the run finishes, a group with no explicit user choice collapses to its combined read, search, skill, and command summary.'
        ),
      ]),
      group('Fixed', [
        item(
          'No collapse-and-reopen between serial calls',
          'The brief boundary after one tool completes no longer makes the group close and immediately reopen when the next tool begins.'
        ),
      ]),
    ]
  ),
  release(
    '0.2.0',
    'Aug 01, 2026',
    ['Accounts', 'Transactions', 'Budgeting', 'Chat UI'],
    "Credit-card payment planning",
    "Chat can now compare funding accounts and prepare full, minimum, or custom payments for a finalized card statement. Payment reviews retain the selected statement and both currencies, with controls for statement breakdowns, closing, reopening, and carry-forward. Transactions can be edited from their detail sidebar, including classification, dates, amounts, and foreign-currency legs. Budgeting adds batched history, assumed plans for missing months, utilization history, and projected pace. Categories move into primary navigation, and model defaults and provider modes are easier to inspect and reset. This release also improves financial citations, formula validation, profile images, account-creation keyboard flow, and multi-reason feedback.",
    [
      group('Highlights', [
        item(
          'Credit-card payment planning in Chat',
          'Ask Vestry how to fund a card payment and it can read the finalized statement, compare eligible asset accounts, and prepare the exact payment terms. Tool permission and ledger approval remain separate, and no transaction is written before approval.'
        ),
        item(
          'Transaction editing from the detail sidebar',
          'Classification, date, amount, currency, and foreign-exchange details can now be corrected without leaving the account activity view.'
        ),
        item(
          'Budget history with forward pace',
          'A rebuilt budgeting view combines historical utilization with projected month-end spend, likely range, daily availability, and run-out risk.'
        ),
        item(
          'Cleaner evidence-backed answers',
          'Chat now resolves repeated value references into one readable amount and keeps model-authored values on their explicit evidence bindings throughout finalization.'
        ),
      ]),
      group('Added', [
        item(
          'Finalized statement payment options',
          'The payment-options read separates finalized unpaid or partially paid statements from open-cycle forecasts and returns the exact remaining obligation for each eligible statement.'
        ),
        item(
          'Eligible funding-account comparison',
          'Payment planning includes available asset accounts with their currency and balance context, while retaining the selected card, statement, and funding-account identities.'
        ),
        item(
          'Dedicated card-payment permission card',
          'Chat shows the card account, payment amount and currency, funding account, funding amount and currency, payment date, and intended payment result in one purpose-built surface.'
        ),
        item(
          'Full, minimum, and custom payment terms',
          'A proposal can represent the full balance, the minimum due, or a custom amount. Underpayments must be carried or reconciled, while overpayments must be recorded or reconciled instead of silently changing the obligation.'
        ),
        item(
          'Card-payment sessions in Chat history',
          'The Chat sidebar can filter sessions containing credit-card payment work, making past decisions easier to find.'
        ),
        item(
          'Statement breakdown dialog',
          'Statement amounts open a durable dialog with previous balance, new charges, amount owed, amount paid, and any balance carried into the next cycle.'
        ),
        item(
          'Statement carry-forward controls',
          'Carry-forward can be disabled or restored from the breakdown, with the resulting balance treatment shown in the same place.'
        ),
        item(
          'Close and reopen statement actions',
          'Eligible statements can be manually closed or reopened from their breakdown, with the close date and current lifecycle state kept visible.'
        ),
        item(
          'Assumed budgets for months without a plan',
          'A monthly total can be supplied as an explicit assumption while Vestry keeps the month’s real spending and labels the result as assumed rather than saved.'
        ),
        item(
          'Batched budget history',
          'Budgeting reads an inclusive range of monthly utilization points in one request, with one query identity covering the complete range.'
        ),
        item(
          'Selectable utilization history',
          'The new history chart offers common date ranges, accessible month bars, and direct navigation from a historical bar to that month’s budget.'
        ),
        item(
          'Projected budget KPIs',
          'Budgeting now shows projected month-end spend, a historically likely range, daily available amount, pace coverage or headroom, and run-out risk.'
        ),
        item(
          'Pace and projection markers',
          'Budget rings expose expected pace and projected spend as labeled markers with amount tooltips, including one combined target when the markers overlap.'
        ),
        item(
          'Multi-reason feedback',
          'Users can select several reasons when rating an AI answer, while existing feedback that stored one reason remains compatible.'
        ),
      ]),
      group('Changed', [
        item(
          'Payment approval is bound to the reviewed statement',
          'The proposal retains the statement, funding account, date, amount, currency, query scope, and statement snapshot. Approval reloads the source and stops if the balance, eligibility, or settlement state changed.'
        ),
        item(
          'Payment writes are retry-safe',
          'A stable proposal identity follows the selected payment through approval so a retry cannot create the same card payment twice.'
        ),
        item(
          'Cross-currency funding stays explicit',
          'When the funding account uses another currency, the exact amount and currency to debit must be supplied. Vestry does not infer an exchange amount or rewrite the approved quantities.'
        ),
        item(
          'Open statements remain forecasts',
          'An open cycle is no longer treated as a payable finalized obligation, and a future manual close date does not make it final early.'
        ),
        item(
          'Editable transaction classification',
          'Transactions can move between expense, income, and transfer states from the sidebar, with incompatible category or transfer fields cleared rather than carried across.'
        ),
        item(
          'Editable dates, amounts, and currencies',
          'The transaction’s effective date and money fields use the same date and currency controls as creation, and changes are saved in place.'
        ),
        item(
          'Editable foreign-currency legs',
          'For foreign purchases, original and settled amounts and currencies can be edited independently while remaining part of one transaction.'
        ),
        item(
          'Recent activity lives with spending',
          'Overview places the compact recent-transactions table inside the spending section and moves Quick Actions above it.'
        ),
        item(
          'Experts ordered by recent work',
          'Overview orders Automation experts by the latest run update, with experts that have never run placed after recent results.'
        ),
        item(
          'Smoother live timelines',
          'High-frequency Working updates are batched, consecutive Thinking updates collapse into the latest row, and completed answer rows retain stable render state during long runs.'
        ),
        item(
          'Complete months set the budget reference',
          'Average spend and utilization reference lines use completed months only; the current partial month remains separately labeled and cannot skew the historical baseline.'
        ),
        item(
          'Current-month budget progress stays current',
          'Completed months close at month end, while the active month uses today as its cutoff so utilization, pace, and projection do not include future days.'
        ),
        item(
          'Assumed plans cannot become saved definitions',
          'An assumed monthly total remains decision support only and is rejected if a client attempts to convert it into a persistent budget plan.'
        ),
        item(
          'Budgeting adopts the Overview visual language',
          'History, pace, and monthly plan surfaces use the same quiet section hierarchy and card treatment as Overview, with budget creation still available through a prefilled Chat request.'
        ),
        item(
          'Categories promoted to primary navigation',
          'Category management moves out of Settings into the main Ledger navigation, while old Settings links redirect to the new workspace.'
        ),
        item(
          'No drag-and-drop category reordering',
          'Tree drag-and-drop is removed from Categories and CSV confirmation so hierarchy changes no longer depend on an ambiguous reorder gesture.'
        ),
        item(
          'Tools settings consolidated under Skills',
          'The old Tools settings route now leads to Skills, with redundant page chrome removed from both Skills and AI Models.'
        ),
        item(
          'Model defaults have visible provenance',
          'Every AI task resolves to a catalog default, an explicit deployment setting, or a user override, and the Models page reports that source accurately.'
        ),
        item(
          'Model modes follow the selected provider',
          'Reasoning mode travels with the resolved model through Chat, onboarding, transaction suggestions, CSV review, Scout, attribution, and Memory instead of falling back to an unrelated profile.'
        ),
        item(
          'Reset returns models to effective defaults',
          'Resetting the Models page removes persisted user overrides and reveals the applicable catalog or deployment defaults without inventing a missing runtime mode.'
        ),
        item(
          'Environment model settings stay scoped',
          'Legacy GLM and transaction-parser settings continue to affect their intended tasks without leaking into attribution or other model slots.'
        ),
        item(
          'Neutral statement lifecycle labels',
          'Open, overdue, and closed statement states use neutral pills and rely on copy and structure rather than treating an ordinary lifecycle stage as a positive or negative financial trend.'
        ),
        item(
          'Quieter shared interface details',
          'Dialog close buttons are fully round, account KPI values keep a stable money line height, and archived-account lists drop an unnecessary outer border.'
        ),
        item(
          'Global search matches shell elevation',
          'The search trigger gains the same restrained light shadow as other shell controls without changing its size, focus behavior, or shortcut.'
        ),
      ]),
      group('Fixed', [
        item(
          'No duplicate evidence value chips',
          'When prose already contains the canonical displayed amount, Chat removes the copied text and renders one evidence-backed value instead of showing the number twice.'
        ),
        item(
          'Repeated references share one amount',
          'Adjacent references with the same displayed value fold into one visible quantity and one citation group rather than stacking identical chips.'
        ),
        item(
          'Distinct table values remain distinct',
          'Deduplication respects table-cell boundaries and enumerated amounts, so two different financial values are never collapsed merely because their markers are adjacent.'
        ),
        item(
          'Presentation repairs keep verified confidence',
          'Removing a duplicate display is treated as a presentation correction and no longer lowers confidence on an otherwise supported claim.'
        ),
        item(
          'Draft values remain explicitly sourced',
          'Once a model draft uses explicit value references, finalization cannot send it through legacy visible-number recovery and accidentally bind a different source.'
        ),
        item(
          'Detached values no longer become empty claims',
          'A value reference without local explanatory text is withheld, while direct answers and table cells keep their value when the surrounding structure supplies the meaning.'
        ),
        item(
          'Decimal formula inputs normalize consistently',
          'Numeric strings are normalized before formula validation, while misplaced unit and currency fields are moved to the formula they describe.'
        ),
        item(
          'Formula failures remain visible',
          'Schema and runtime error envelopes now produce a failed result with the actionable error instead of an empty or misleading calculation response.'
        ),
        item(
          'Extreme decimals are never changed silently',
          'Values that would overflow to infinity or underflow to zero remain invalid inputs and surface validation errors instead of being lossy-coerced.'
        ),
        item(
          'Budget selectors keep the chosen month visible',
          'Long month menus scroll to the selected value, and a fixed hidden currency picker still contributes its ISO currency to the amount field’s accessible name.'
        ),
        item(
          'Compaction no longer emits visible Thinking',
          'The short maintenance pass that condenses an intent frontier runs with Thinking disabled, keeping internal context maintenance out of the user-visible reasoning stream.'
        ),
        item(
          'Account creation keyboard flow',
          'Continue and Enter advance Card to Details to Confirm only after the current step validates, while an incomplete card number stays on the first step with an error.'
        ),
        item(
          'Clean FX edits',
          'Changing the primary amount of a foreign purchase clears stale settlement amount, settlement currency, exchange rate, fee, and rate-source fields together.'
        ),
        item(
          'Future statement closes do not apply early',
          'A statement with a later manual-close date remains open until that date instead of appearing finalized and payable ahead of time.'
        ),
        item(
          'Dream values use consistent banker’s rounding',
          'Dream evidence displays currency, percentages, and months with the same half-even rounding policy used by answer attribution while retaining the exact underlying decimal.'
        ),
        item(
          'Large Dream values fail locally',
          'An unusually large but finite profile value no longer aborts all Dream evidence extraction; supported sibling values remain available.'
        ),
        item(
          'Avatar replacement preserves the current image',
          'Local avatar files are replaced atomically, so a failed file operation cannot erase the image that was already in use.'
        ),
        item(
          'Profile failures retain an avatar fallback',
          'If profile persistence fails after a new avatar is stored, Vestry keeps a bounded previous-file fallback instead of leaving the profile without a recoverable image.'
        ),
        item(
          'Hosted avatar storage validates its origin',
          'Remote storage accepts clean HTTPS origins and local loopback development origins, while rejecting credentials, paths, queries, fragments, and unsafe host forms.'
        ),
        item(
          'Memory extraction remains available after preference resets',
          'The post-turn Memory extractor resolves its current model at invocation time and no longer fails during construction because an older static model field was removed.'
        ),
      ]),
    ]
  ),
  release(
    '0.2.1',
    'Aug 03, 2026',
    ['Transactions', 'Chat UI', 'Automation', 'Import'],
    "Subscription schedule history",
    "Subscription schedules now retain their versions and share one billing timeline across the app. Weekly, monthly, quarterly, and yearly rules support specific dates and month-end billing, with visible states and posting references for each charge. You can preview schedule changes in Chat, pause or resume subscriptions, and follow a payment occurrence back to its subscription. CSV import and onboarding use the same recurring rules. Dream consolidation and weekly CFO monitoring experts are also available. This release improves month-end and leap-day schedules, concurrent edits, CSV directions, and long-chat recovery while preserving successful tool results after another tool fails.",
    [
      group('Highlights', [
        item(
          'Versioned subscription schedules',
          'Changing a recurring schedule creates a new effective-dated revision. Past charges remain attached to the rule that produced them while future occurrences move to the new cadence.'
        ),
        item(
          'One occurrence timeline everywhere',
          'The subscription calendar, detail view, Overview payments, ledger reads, analytics, global search, and Chat now use the same dated occurrence records instead of calculating parallel timelines.'
        ),
        item(
          'Pause and resume without changing the contract',
          'A pause is recorded as its own dated interval. Charges inside that interval are suppressed, resuming continues the original calendar, and missed occurrences are not silently added later.'
        ),
        item(
          'Reviewable schedule changes in Chat',
          'Chat permission cards distinguish a name, amount, category, or account edit from a schedule change, and show the resulting cadence and next due date before approval.'
        ),
      ]),
      group('Added', [
        item(
          'Weekly, monthly, quarterly, and yearly rules',
          'Subscriptions can be scheduled by weekday, day of month, month within a quarter, or month of year, with an explicit effective date and profile timezone.'
        ),
        item(
          'Specific-day and end-of-month billing',
          'Monthly, quarterly, and yearly schedules can preserve either a chosen calendar day or an explicit end-of-month rule.'
        ),
        item(
          'Occurrence states for every charge',
          'Each projected charge carries its subscription, schedule revision, due date, amount, currency, and a posted, overdue, due, or upcoming state.'
        ),
        item(
          'Traceable automatic postings',
          'Automatically created transactions retain the exact occurrence key and schedule revision that produced them, including the business date used for the run.'
        ),
        item(
          'Subscription history in payment planning',
          'Upcoming obligations and payment-occurrence reads now retain the originating subscription and occurrence identity, so a due item can be traced back to its schedule.'
        ),
        item(
          'Occurrence-to-subscription navigation',
          'Selecting a charge in the subscription calendar opens the matching subscription, using its explicit identity rather than guessing from the merchant name.'
        ),
        item(
          'Typed recurring schedules in CSV imports',
          'Recurring rows confirmed during import now create the same effective-dated schedule and occurrence bindings as subscriptions created in the main workspace.'
        ),
        item(
          'Versioned subscription commands',
          'The Python and Node command-line clients can create schedule rules, change future schedules, update metadata, and pause or resume with explicit dates and version checks.'
        ),
        item(
          'Dream profile consolidation expert',
          'New workspaces include a daily Automation that consolidates duplicate memories, updates supported profile facts, and leaves uncertain personal information unchanged.'
        ),
        item(
          'Weekly CFO monitoring expert',
          'New workspaces also include a weekly financial review covering net worth, liquidity, spending, budget pace, large transactions, and practical actions for the next week.'
        ),
      ]),
      group('Changed', [
        item(
          'Canonical dates in subscription views',
          'Calendar buckets, selected-day rows, subscription cards, detail states, and next-due labels are driven by backend occurrence facts in the profile timezone.'
        ),
        item(
          'Native currencies remain visible in occurrence totals',
          'Overview can convert a combined occurrence total for comparison while each underlying subscription continues to show its own currency.'
        ),
        item(
          'Metadata and lifecycle edits stay separate',
          'Chat and the subscription editor send ordinary field changes separately from schedule, pause, and resume actions, making the requested change easier to inspect.'
        ),
        item(
          'Approval uses the schedule you reviewed',
          'Subscription proposals carry the source version, effective business date, typed schedule snapshot, and canonical next due date through approval.'
        ),
        item(
          'Subscription evidence keeps its source identity',
          'Ledger and Chat evidence retain schedule-revision and occurrence references instead of reducing a recurring payment to an untraceable date and amount.'
        ),
        item(
          'CSV mapping actions moved to the file header',
          'Mapping and row-detail controls now sit with the imported file’s primary actions, leaving the review table focused on decisions.'
        ),
        item(
          'CSV filters grouped by review task',
          'Rows, Decision, Type, and Intelligence each have a labeled filter row, covering review status, inclusion, income or expense, and recurring-analysis state.'
        ),
        item(
          'Executable headers take precedence',
          'CSV mapping prefers an exact canonical header when its values satisfy the field, but can use a valid alias when the exact-looking column cannot execute the mapping.'
        ),
        item(
          'Onboarding uses the same recurring contract',
          'Drafts, progress state, onboarding review, and final ledger writes carry one typed schedule instead of translating through a separate billing-anchor format.'
        ),
      ]),
      group('Fixed', [
        item(
          'Schedule edits no longer rewrite history',
          'A new effective date closes the previous revision and replaces only future occurrences; existing transactions and earlier schedule facts remain intact.'
        ),
        item(
          'Month-end intent survives shorter months',
          'Schedules on day 31 and schedules explicitly set to end of month continue on the intended calendar rule rather than drifting after a shorter month.'
        ),
        item(
          'Yearly leap-day schedules remain yearly',
          'A February 29 rule preserves its yearly intent across non-leap years instead of permanently moving the subscription to a different date.'
        ),
        item(
          'Concurrent subscription edits are rejected safely',
          'Version checks prevent a stale page, proposal, or client from silently overwriting a newer subscription change.'
        ),
        item(
          'Long chats keep the active objective',
          'When a long conversation is condensed, the current objective remains active and superseded requests no longer drive the answer.'
        ),
        item(
          'Large active requests survive compaction',
          'Oversized objectives are bounded without restoring an older request or confusing the current instruction with the historical conversation summary.'
        ),
        item(
          'Cleaner recovery from failed tools',
          'Evidence and output-contract failures become a clear, non-retryable result so Chat can close the answer instead of looping or leaving the run unfinished.'
        ),
        item(
          'Successful evidence survives a sibling tool failure',
          'When one tool fails, valid currency values, locators, and quantitative evidence returned by other tools remain available to the final answer.'
        ),
        item(
          'Internal tool metadata stays out of answers',
          'Tool names, call identifiers, aliases, evidence references, and formula plumbing are removed from previews and final prose without stripping ordinary product language.'
        ),
        item(
          'Malformed occurrence data fails closed',
          'Subscription views reject an invalid occurrence payload instead of rendering a partly inferred calendar that could show the wrong charge or date.'
        ),
        item(
          'Responsive Overview width',
          'Overview uses the wider layout until truly large screens require the constrained composition.'
        ),
        item(
          'Corrected CSV directions apply to every observed value',
          'Changing how a column represents money in or money out recompiles the complete value domain, so accepted rows no longer retain the previous interpretation.'
        ),
        item(
          'Partial direction mappings repair themselves',
          'A saved mapping that covers only some source values is completed from the file before normalization, including valid executable aliases.'
        ),
      ]),
    ]
  ),
  release(
    '0.2.2',
    'Aug 06, 2026',
    ['Transactions', 'Architecture', 'LLM', 'Chat UI'],
    "Live CSV resolution",
    "CSV resolution now streams progress and suggestions row by row. You can focus on selected rows, review recurring charges, create missing accounts or categories, and handle transfer pairs together. Reviews retain successful decisions across interruptions and selective retries, and unresolved cases identify what needs your input. Merchant analysis includes the full matching history and repeated small-charge patterns. Review filters, mapping actions, and AI usage reporting have been improved, while financial amounts and currency origins remain attached to each row. This release also fixes Qwen resolver calls, long-turn recovery, bulk selection, stale review runs, and permission continuation.",
    [
      group('Highlights', [
        item(
          'Live row-by-row CSV resolution',
          'Vestry streams suggestions into the review workspace one row at a time while keeping each suggestion attached to the correct import and row.'
        ),
        item(
          'Resumable and idempotent review runs',
          'Interrupted resolution work resumes from durable checkpoints without repeating completed writes or losing partial outcomes.'
        ),
        item(
          'Consistent review actions',
          'Accept, reject, edit, preview, apply, reconcile, and verify actions share one typed row-level authority. Atomic transfer groups, duplicates, recurring candidates, FX values, and ledger ownership are validated at the exact review frontier before an action is accepted.'
        ),
        item(
          'Complete merchant spending analysis',
          'Ledger tools aggregate complete merchant histories with currency-separated totals, counts, averages, ranges, dates, ranking, and stable pagination.'
        ),
      ]),
      group('Added', [
        item(
          'Durable progress for long-running tools',
          'Long-running tools can safely save idempotent checkpoints and publish ordered progress before the provider finishes, while ordinary write tools remain sealed until completion. Interrupted work can resume without repeating an accepted action.'
        ),
        item(
          'Live suggestion state in CSV review',
          'Rows and the persistent detail sidebar show incoming transaction-type, category, and destination-account suggestions alongside required inputs and decision state, without relying on polling.'
        ),
        item(
          'Active resolution state',
          'The review workspace knows which queued, working, or ready run is active, which selected rows and model it owns, and where to resume after refresh, navigation, or reconnection.'
        ),
        item(
          'Focused escalation for uncertain rows',
          'Only failed or low-confidence rows enter the deeper read-only resolution loop. Every suggested row and mirrored transfer is validated before Vestry presents it for review.'
        ),
        item(
          'Repeated small-charge merchant patterns',
          'Merchant analysis can rank repeated low-value charges separately from total spend, helping subscriptions and other frequent small expenses stand out without mixing currencies.'
        ),
        item(
          'Resolution follows the selected rows',
          'You can send a deliberate selection of up to 500 review rows into one resolution run. Rows outside that selection remain untouched, while the selected set stays attached to the run through refresh and recovery.'
        ),
        item(
          'Immediate rule-based resolutions',
          'Issues that Vestry can settle deterministically are published before any model request, so straightforward mapping, amount, and ledger decisions do not wait behind harder rows.'
        ),
        item(
          'A complete set of typed review actions',
          'Suggestions can update column mapping, classify or include a row, set currency and received settlement, decide a duplicate, classify recurring activity, or confirm account and category assignments. Each action exposes only the fields required for that decision.'
        ),
        item(
          'Subscription and installment candidate details',
          'Recurring review distinguishes subscriptions, installments, and activity that is not recurring. Subscription schedules and installment frequency, amount basis, fees, total payments, and payments already made can be confirmed field by field.'
        ),
        item(
          'Suggestions for new accounts and categories',
          'When an imported identity does not exist yet, Vestry can suggest a pending account or category with its currency, financial role, card details, or category path. The new entity is created atomically only when the linked review action is accepted.'
        ),
        item(
          'Mapping suggestions with controlled reanalysis',
          'A suggested column mapping is reviewed at the import level. Accepting it restarts dependent analysis once and clears confirmations whose meaning changed with the mapping.'
        ),
        item(
          'Atomic transfer-pair decisions',
          'Related transfer legs share one review group: accepting or rejecting from either row applies to the complete pair, and a validation failure rolls the whole group back.'
        ),
        item(
          'Structured Needs you outcomes',
          'When evidence is missing, confidence is too low, or no safe action is available, the affected row presents the exact input it still needs instead of inventing a value or silently failing.'
        ),
        item(
          'Scoped merchant analysis',
          'Merchant spending can be bounded by date, account, category, and currency, with separate small-charge thresholds for each currency. Pagination remains attached to that exact query and asks for a restart if the underlying ranking changes.'
        ),
      ]),
      group('Changed', [
        item(
          'Composable review filters',
          'Readiness, transaction type, attention state, and resolution status can be combined without resetting sibling filters. Large selections are hydrated in batches instead of repeatedly scanning the entire import.'
        ),
        item(
          'Complete tool results',
          'Fixed character ceilings were removed so tools can return complete results and supporting evidence when the workflow requires it.'
        ),
        item(
          'Turn-pinned business dates',
          'A run uses one ledger business date from admission through tools, permission resumes, and final answer generation.'
        ),
        item(
          'More accurate long-chat limits',
          'Long conversations use the model provider’s active context measurement plus Vestry’s own additions, reducing premature or delayed compaction.'
        ),
        item(
          'Full evidence survives context compaction',
          'When Chat condenses the model-visible working set, Vestry keeps the complete evidence ledger outside that compact view and restores the active request, business context, and committed tool state together.'
        ),
        item(
          'Cleaner public tool evidence',
          'Complete tool results retain typed validation details and supporting evidence while omitting internal model-only references from the user-facing evidence record.'
        ),
        item(
          'Confirmations remain tied to their source facts',
          'A change to a transaction’s semantic basis reopens the affected confirmation, while an equivalent Decimal representation or unrelated edit leaves a valid decision intact.'
        ),
        item(
          'Existing review sessions upgrade in place',
          'Open imports and durable resolution runs move onto the unified action model without discarding accepted decisions, exact Decimal values, transfer links, duplicate state, recurring reviews, or ledger ownership.'
        ),
        item(
          'Resolution stays on the chosen model',
          'A review run pins its provider, model, and reasoning mode for its complete lifetime instead of switching through a fallback. Gemini, GLM, DeepSeek, Qwen, and xAI use the same validated live-action contract.'
        ),
        item(
          'CSV Intelligence appears in AI usage accounting',
          'Provider calls made for background CSV resolution are recorded under the signed-in workspace with request, token, cache, reasoning, and duration totals tied to the durable review run.'
        ),
      ]),
      group('Fixed', [
        item(
          'Selective retries preserve good decisions',
          'Resolution retries only omitted or invalid decisions, leaving valid suggestions untouched and asking for user input when confidence remains too low.'
        ),
        item(
          'Currency provenance survives review',
          'Mapped columns, amount markers, accounts, users, and review decisions preserve where each row currency came from. Confirming an account replaces only a provisional fallback currency, and legacy open imports hydrate through the same mapping-aware contract.'
        ),
        item(
          'Partial resolution outcomes stay valid',
          'A later row failure no longer discards successful suggestions or decisions from sibling rows.'
        ),
        item(
          'Authoritative filters and proposal state',
          'Review filters, selected rows, suggestions, counters, and applied actions reconcile with the server after individual or bulk changes without speculative rollback.'
        ),
        item(
          'Row focus no longer clears bulk selection',
          'Opening one row in the detail sidebar is independent from selecting rows for a bulk action, and the selected set remains intact while filters change.'
        ),
        item(
          'Qwen produces resolver tools again',
          'Qwen can generate the required CSV resolution calls instead of returning a response that cannot act on the review rows.'
        ),
        item(
          'Active turns recover their objective',
          'A long-running turn resumes with the exact active request, business metadata, model options, and continuation state intact instead of synthesizing another user message or returning to a superseded request.'
        ),
        item(
          'Permission resumes keep one tool frontier',
          'After a permission decision, Chat restores deterministic tool discovery and merges the continuation into the existing tool frontier instead of creating a duplicate call or result.'
        ),
        item(
          'Recurring merchant matching',
          'Meaningful merchant numbers remain distinct while long reference numbers no longer split the same recurring series.'
        ),
        item(
          'Exact money values stay exact on screen',
          'CSV amounts and settlements render directly from Decimal strings with grouping and currency labels, avoiding floating-point conversion, unintended rounding, or precision loss.'
        ),
        item(
          'Transfer account identities fit the review grid',
          'Both account controls remain visible inside constrained transfer rows, while card-network identity and the complete last four digits stay readable in compact account pills.'
        ),
        item(
          'Business conflicts keep the suggestion available',
          'If accepting an item finds changed source data or another business conflict, the proposed action remains visible with its error instead of disappearing or appearing applied.'
        ),
        item(
          'Stale ready runs are released after import changes',
          'A restored result is reused only while it belongs to the same import version and selection. Mapping or session changes release the stale run rather than applying suggestions to a different review state.'
        ),
      ]),
      group('Security', [
        item(
          'Authenticated live review streams',
          'CSV resolution streams require the signed-in workspace and an allowed application origin. Transient disconnects restore from the next durable snapshot, while authentication and protocol failures close with an explicit error.'
        ),
        item(
          'Unknown actions fail closed',
          'Unregistered capabilities, unsupported write actions, unknown entity shapes, and retired recurring fields remain non-actionable. Vestry exposes a Needs you state when possible and never turns an unrecognized suggestion into a ledger change.'
        ),
      ]),
    ]
  ),
  release(
    "0.2.3",
    "Aug 09, 2026",
    ["Chat UI", "Goals", "Transactions", "Desktop"],
    "Factor-based Goals and balance reconciliation",
    "Goals now support measurable factors, lifecycle actions, real account funding, and analysis in Chat. You can review balance corrections before approval and apply selected CSV fixes in a batch. Chat adds persistent queued follow-ups, queue editing, steering, and unread state, with consistent conversation history across live use, forks, and restoration. The desktop app gains manual update checks and product release history. This release also improves commentary order, Working duration, Goal charts, narrow-window layouts, and recovery after completed turns, while protecting account ownership and rejecting outdated financial approvals.",
    [
      group("Highlights", [
        item(
          "One measurable Goal portfolio",
          "Goals now combine factor definitions, health boundaries, lifecycle state, and optional funding in one portfolio. A full-width indexed chart compares every enabled factor against its own Critical-to-Healthy range while the complete Goal list remains available below it."
        ),
        item(
          "One canonical conversation record",
          "Live turns, reconnect replay, interruption, queued follow-ups, steering, and forks now use the same durable conversation records. What appears after a refresh follows the same lifecycle that produced the live transcript instead of being reconstructed by a second history path."
        ),
        item(
          "Approval-gated balance reconciliation",
          "Ask Vestry to align an account with a statement balance or start from Account detail. The proposal freezes the account, currency, ledger scope, current balance, target balance, and source revision before any reconciliation entry can be posted."
        ),
        item(
          "Batch application for selected CSV fixes",
          "Selected AI suggestions can be applied together. Vestry records one durable result for every independent row or atomic transfer group, so a retry returns the same outcomes without replaying changes that already succeeded."
        ),
        item(
          "Canonical transaction ownership",
          "Transactions, journal entries, and postings now form one authoritative aggregate. Accounts, budgets, analytics, schedules, imports, reconciliation, and maintenance reads consume the same posted financial flows."
        ),
      ]),
      group("Added", [
        item(
          "Factor-driven Goal definitions",
          "A Goal can track required or supporting factors such as savings rate and liquidity coverage, with explicit healthy and critical boundaries, measurement windows, completeness, and current health."
        ),
        item(
          "Goal lifecycle actions",
          "Create, revise, activate, archive, and inspect Goals through revisioned definitions instead of the former savings-only record. Stale actions are rejected when the underlying Goal definition has changed."
        ),
        item(
          "Real Goal funding",
          "Funding targets can bind to an account and use explicit transfer actions. Funding progress remains distinct from factor health, so a financially funded Goal cannot be mistaken for one whose operating factors are healthy."
        ),
        item(
          "Goal analysis in Chat",
          "Typed Goal reads expose the portfolio, factor history, funding state, lifecycle, and source identity to Chat. Goal changes arrive as server-owned proposal groups with the same stale-snapshot protections as other financial writes."
        ),
        item(
          "Indexed Goal baseline chart",
          "Every visible series is named after its factor and normalized to a shared attainment index where Critical is 0 and Healthy is 100. Tooltips retain the raw value, unit, Goal owner, and threshold context."
        ),
        item(
          "Persistent queued follow-ups",
          "Follow-up messages waiting behind an active turn persist in IndexedDB, synchronize across Vestry windows, and keep one transport owner. Refreshing or opening another window no longer creates a second queue authority."
        ),
        item(
          "Queue editing and steering controls",
          "Queued follow-ups can be reordered, edited, deleted, retried, paused, resumed, or steered into the active turn. Accepted steers leave the queue immediately and reconcile with the canonical user item when it arrives."
        ),
        item(
          "Durable unread conversation state",
          "Unread attention is tracked as a per-user cursor over canonical conversation records. Progress noise does not mark a session unread, while completed turns and permission requests do."
        ),
        item(
          "Manual desktop update checks",
          "The packaged macOS app includes a Check for updates action after updater setup. It reports when no update is available and surfaces update-check failures without changing the configured downgrade policy."
        ),
        item(
          "Product release history",
          "The Changelog workspace now presents the user-visible product history as structured releases with narrative highlights, detailed additions, changes, fixes, and security notes."
        ),
      ]),
      group("Changed", [
        item(
          "Transaction writes use one aggregate",
          "Creating or changing a financial event now validates Transaction, JournalEntry, and Posting ownership together. Reconciliation no longer maintains a separate legacy write model beside the journal."
        ),
        item(
          "Ledger consumers read posted flows",
          "Account balances, budget calculations, analytics, subscriptions, installments, imports, CLI operations, and administrative maintenance follow canonical postings and tenant-safe transaction identity."
        ),
        item(
          "Proposal approval is revision-locked",
          "Proposal groups validate append-only group, item, and revision ownership before mutation. Approvals execute in one locked unit of work so concurrency or a failed item cannot leave a partially applied group."
        ),
        item(
          "Conversation live and replay paths are identical",
          "Turn, item, delta, error, permission, and Vestry sidecar records are decoded through one WebSocket protocol. The retired generic runtime-event transcript and Chat SSE paths are no longer alternate sources of truth."
        ),
        item(
          "Forks own immutable snapshots",
          "Forking a conversation copies the selected boundary into a child-owned snapshot. The source turn may continue, while the child cannot absorb later source updates or share mutable turn references."
        ),
        item(
          "Prompt history follows canonical records",
          "Model context is rebuilt from thread-owned turn and item records. Interrupted reasoning and completed tool work remain available without synthesizing a cancelled message or reading transient answer previews."
        ),
        item(
          "Interrupts wait for a durable safe point",
          "Cancellation is bound to one exact run and completes at a tool-safe termination point. The interrupt response is serialized before the interrupted terminal notification, preventing later output from reviving the stopped turn."
        ),
        item(
          "Financial approvals use proposal-group resources",
          "Chat no longer carries a second single-proposal approval channel. Permission resumes, proposal hydration, approval, rejection, conflict recovery, and history replay all use the server-owned proposal group."
        ),
        item(
          "Goal numbers use consistent financial typography",
          "Displayed Goal figures round to two decimal places, and monetary values use the shared MoneyParts presentation in lists, funding summaries, proposal cards, and chart tooltips."
        ),
        item(
          "CSV batch outcomes stay attached to their actions",
          "Each applied review capability persists its own accepted, rejected, blocked, or needs-user receipt. Mapping barriers and atomic transfer groups retain their original authority across retries."
        ),
      ]),
      group("Fixed", [
        item(
          "Commentary stays in authored order",
          "Provider commentary, reasoning, work, tool activity, and final messages preserve their canonical sequence instead of being reclassified independently by each model adapter."
        ),
        item(
          "Working duration remains accurate",
          "Active and completed Working time is derived from the canonical turn lifecycle, avoiding stalled timers and cancelled labels after an interruption or steer."
        ),
        item(
          "Steers do not duplicate queued messages",
          "Accepted steer rows disappear immediately but keep their replay identity until the committed user item arrives. Stale active-turn identities recover without submitting the same follow-up twice."
        ),
        item(
          "Committed turns survive terminal-tail failures",
          "A failure while writing the final tail of a turn no longer removes already committed conversation records. Deferred submissions resume against the canonical active tip."
        ),
        item(
          "Goal factor windows stay canonical",
          "Measurement windows are normalized before identity, validation, and persistence, preventing equivalent factors from producing mismatched definitions or provider tool schemas."
        ),
        item(
          "Goal tools remain provider-safe",
          "Goal tool schemas preserve real business fields such as title while removing only incompatible JSON Schema annotations. Expired evaluation timestamps refresh without changing factor identity."
        ),
        item(
          "Reconciliation proposals match Account detail",
          "Chat renders the same reconciliation panel and money treatment as Account detail, and its approval strip stays directly above the composer with the frozen adjustment visible."
        ),
        item(
          "Account transaction headers remain attached",
          "Recent transaction column headings and rows now share one semantic table with a single sticky header group, preventing the header from drifting away from the table body."
        ),
        item(
          "Canonical ledger recovery is explicit",
          "The Accounts workspace no longer imports a removed ledger-creation mutation. If the server-owned canonical ledger is unavailable, the interface presents a recovery state instead of calling an obsolete endpoint."
        ),
        item(
          "Desktop sidecar discovery preserves unknown processes",
          "When the preferred local port belongs to a process Vestry cannot identify, startup fails closed and leaves that listener untouched. Only a recognized stale Vestry sidecar may be terminated."
        ),
        item(
          "Narrow desktop windows keep financial totals visible",
          "The app toolbar now collapses its flexible drag gap before compressing the spend summary, keeping the complete financial toolbar available at tighter widths."
        ),
        item(
          "Incomplete CSV units remain selected",
          "After a batch apply, completed units clear from the selection while blocked or incomplete units remain selected with the next required review explained."
        ),
      ]),
      group("Security", [
        item(
          "Legacy Chat migration fails closed",
          "Desktop and cloud migration require a complete, attributable conversion into canonical turns before legacy tables and columns are removed. A partially materialized store is preserved for recovery instead of being guessed through."
        ),
        item(
          "Tenant-safe transaction persistence",
          "Canonical transaction, journal, posting, reconciliation, and maintenance paths validate ledger and owner boundaries before reading or changing financial records."
        ),
        item(
          "Stale balance snapshots cannot post",
          "A reconciliation proposal is rejected if the account balance, ledger source revision, currency, or frozen proposal version no longer matches the current server state."
        ),
        item(
          "Unknown local listeners are never killed",
          "Desktop recovery identifies a stale Vestry sidecar before termination and preserves every listener whose ownership cannot be proven."
        ),
        item(
          "YAML processing avoids quadratic ordered-map work",
          "The packaged desktop dependency graph now uses the patched js-yaml resolver, preventing a crafted ordered-map document from forcing quadratic synchronous CPU work in an affected parser."
        ),
        item(
          "ID generation rejects the affected negative-size loop",
          "Frontend runtime and PostCSS tooling now resolve to patched Nano ID releases, removing the non-secure generator path that could loop indefinitely when given a negative size."
        ),
      ]),
    ]
  ),
  release(
    '0.2.4',
    'Aug 10, 2026',
    ['Goals', 'Chat UI', 'Overview', 'Desktop', 'Reliability'],
    "Goal workspaces and metric history",
    "Each Goal now has a dedicated workspace with five priority levels and metric history for your selected period. Goals become active immediately, and funding can be entered through the transaction composer. Shared date and multi-selection controls, account mentions, and revised desktop navigation streamline everyday actions. Chat preserves completed turns and unread state during restoration, and multi-step questions stay with their conversation. This release also improves upgrade-backup recovery, slow FX and provider handling, optional retrieval failures, recurring tags, and subscription update timestamps.",
    [
      group('Highlights', [
        item(
          'A library and workspace for every Goal',
          'Goals now open from a focused library into their own detail workspace. Identity, priority, definition, lifecycle, funding, and analytics stay together without turning the index into a portfolio dashboard.'
        ),
        item(
          'Current metrics across the period you choose',
          'Goal analytics evaluates the currently enabled factor definitions across the selected ledger period. Each metric keeps its real unit, current value, healthy baseline, measurement window, and server-owned source scope.'
        ),
        item(
          'Conversation state that survives the replay boundary',
          'Reconnects, background completions, queued follow-ups, steering, interruptions, and unread markers now wait for one authoritative canonical replay. Historical tips and duplicated tail records cannot revive a turn that already ended.'
        ),
        item(
          'External services cannot hold the workspace open indefinitely',
          'FX, embeddings, retrieval, and provider control streams now use bounded calls, shared in-flight work, or explicit degraded results. One slow or malformed upstream response no longer has to consume duplicate capacity or corrupt the final answer.'
        ),
      ]),
      group('Added', [
        item(
          'Five-level Goal priority',
          'Goals use No priority, Urgent, High, Medium, and Low consistently across manual editing, Chat actions, onboarding, prompts, storage, and generated API contracts.'
        ),
        item(
          'Goal metric history',
          'Each enabled Goal factor can plot closed monthly values and the current partial period over a bounded range. Money remains Decimal-safe and the healthy boundary appears as the chart baseline.'
        ),
        item(
          'Goal funding through the transaction composer',
          'Contribution and release actions open the shared transfer composer with the Goal account fixed on the correct side. The resulting movement remains an ordinary canonical ledger transfer rather than a separate funding write path.'
        ),
        item(
          'Reusable date and multi-selection controls',
          'Automations now use shared Vestry date and searchable multi-selection controls with business-date limits, selected-first ordering, bounded scrolling, loading, error, and retry behavior.'
        ),
        item(
          'Composer-style account mentions',
          'Account mentions use a compact command menu anchored to Chat. Account identity and balance stay visible in one keyboard-navigable list while pointer selection preserves composer focus.'
        ),
      ]),
      group('Changed', [
        item(
          'Goal approvals use the active lifecycle vocabulary',
          'Permission summaries show the same five-level priority and active Goal state as the Goal workspace. Creating a Goal, approving its proposal, and opening its funding actions no longer describe different lifecycle stages.'
        ),
        item(
          'New Goals are active immediately',
          'Creating a Goal now produces one active, revisioned record. Manual creation, onboarding, and Chat reuse the same exactly-once command instead of persisting an intermediate draft and issuing a second activation.'
        ),
        item(
          'Goal evidence follows the current definition',
          'Goal reads preserve factor identity, window, ledger scope, currency, availability, freshness, and empty-result proof. Same-metric factors with different windows remain distinct and unresolved observations cannot be cited as valid quantities.'
        ),
        item(
          'Desktop navigation prioritizes everyday actions',
          'Account identity, global search, and Add transaction now share the sidebar header. New Chat and Automations sit in primary navigation, profile settings open from the account avatar, and the sidebar can be resized or reset without re-rendering the active workspace.'
        ),
        item(
          'Overview separates spending from transaction history',
          'Quick actions lead into separate Current cycle spending and Recent transactions cards. The transaction card follows the selected period, while upcoming payments summarize recurrence without duplicating due-date and account detail.'
        ),
        item(
          'Multi-step questions move with the conversation',
          'Custom answers can advance with Enter, a selected option can be cleared, Skip remains explicit, and resolved history binds to stable question identity before falling back to legacy question text.'
        ),
      ]),
      group('Fixed', [
        item(
          'Upgrade backups remain available through startup recovery',
          'Desktop preserves recoverable database backups across sidecar restarts and schema upgrades. Readiness waits for required migrations, and backup planning resolves the actual migration heads before attempting the upgrade.'
        ),
        item(
          'Terminal Chat turns cannot be revived by replay',
          'A versioned migration repairs terminal and sidecar record order while preserving per-user read cursors. Live and replay folds now distinguish the historical tip from the server-owned active turn.'
        ),
        item(
          'Unread cursors advance only over durable attention',
          'Fresh empty sessions no longer write read state, and durable notifications must carry their envelope sequence before Chat or Automation review can advance the authenticated user cursor.'
        ),
        item(
          'Slow FX and duplicate embeddings release capacity',
          'Concurrent identical FX and Voyage requests share one provider call within their owning scope. FX timeouts return through the existing fallback boundary instead of exhausting database-backed request capacity.'
        ),
        item(
          'Optional retrieval failure degrades locally',
          'If one optional context source times out, successful memory, knowledge, or prior-case results can still supply the request instead of failing the complete retrieval fan-out.'
        ),
        item(
          'DeepSeek control syntax never becomes answer prose',
          'Malformed, incomplete, undeclared, or tool-free DSML blocks fail as provider protocol errors after usage is accounted for. They are not downgraded into visible final text.'
        ),
        item(
          'Recurring tags use one business vocabulary',
          'Legacy recurring contracts and transaction history are migrated to Fixed Expenses, Daily Expenses, and Unexpected Expenses while internal workflow markers stay out of user-facing transaction tags.'
        ),
        item(
          'Subscription updates return the server timestamp',
          'Subscription serialization explicitly refreshes an expired server-managed timestamp before building the response, avoiding hidden asynchronous database work and stale update metadata.'
        ),
      ]),
      group('Security', [
        item(
          'Tool admission and evidence share one contract',
          'Catalog, playground, approval, and live execution use the same read/write capability semantics. Schema errors identify the actionable field, and final publication rejects unrelated records, unresolved observations, and mismatched source scopes.'
        ),
        item(
          'Desktop startup proves service readiness',
          'The installed sidecar announces readiness only after the ledger database and required Chat storage are available. Migration backups resolve the current Alembic heads before a pending schema change proceeds.'
        ),
        item(
          'Unknown local processes remain untouched',
          'Development and restart cleanup terminate only listeners that can be proven to belong to Vestry. Probe timeouts, multiple owners, and unrecognized commands fail closed without killing the process.'
        ),
      ]),
    ]
  ),
  release(
    "0.2.5",
    "Aug 21, 2026",
    ["Chat", "Finance", "Goals", "Automations", "Desktop", "Reliability"],
    "Answer verification and financial evidence",
    "Chat now preserves one verified answer through generation, saving, and replay, with financial values linked to their scope and calculations. Goals retain their funding decisions and revision history, while Automations publish durable results as work completes. This release adds persistent workspace tabs, Goal and Budget plugins, four Getting Started actions, account flow trends, financial-profile CSV onboarding, and comparisons of AI usage across adjacent periods. Skills can load supporting guidance on demand. Financial forms, Settings, and evidence displays share updated presentation, while feedback gains hosted storage and delivery. Desktop startup and upgrades receive additional checks, alongside fixes for card-payment retries, stale Automation edits, Memory revisions, and transaction freshness.",
    [
      group("Highlights", [
        item(
          "One verified answer from generation through replay",
          "Chat preserves a single assistant identity while providers stream, tools run, evidence is checked, and the final answer is published. Reconnects and imported history reveal that same canonical answer instead of rebuilding a competing response from partial events."
        ),
        item(
          "Financial evidence has explicit meaning",
          "Ledger, Goal, Quant, and formula results carry record kind, source identity, semantic role, scope, time, availability, and quantity provenance. Formula evaluation consumes evidence references, so a displayed number can be traced to the exact records and operations that produced it."
        ),
        item(
          "Goal funding remains understandable after change",
          "Funding occurrences preserve their source revision and balance attribution when a Goal definition or linked account changes. Goal history and transaction views can explain what funded the Goal without duplicating the ledger or rewriting past ownership."
        ),
        item(
          "Automations publish durable realtime results",
          "Completed runs store canonical titles, summaries, availability, and verification state, then notify the workspace through a dedicated realtime bridge. Reruns create a new server-owned attempt without forking the associated Chat history."
        ),
        item(
          "Desktop proves the runtime it ships",
          "The packaged application builds pg_trgm and pgcrypto against its embedded PostgreSQL tree, verifies the OpenSSL closure and extension behavior before signing, and keeps release recovery bound to the exact source commit and channel."
        ),
      ]),
      group("Added", [
        item(
          "Skills load supporting guidance on demand",
          "A skill can list and read companion Markdown resources when the task needs them. Reads are restricted to validated relative resources in that skill, keeping detailed Goal-building guidance available without inserting every companion into each conversation."
        ),
        item(
          "Four focused Getting Started actions",
          "The setup card groups onboarding into four compact actions with progress feedback, reversible checkmarks, dismissal, and reduced-motion behavior. Completing the flow clears its visible state; cross-session persistence arrives in 0.2.8."
        ),
        item(
          "Persistent workspace tabs",
          "Routes and Chat sessions can remain open as closeable desktop tabs. Sidebar collapse, hover peek, resizing, titlebar geometry, and session previews share one workspace model instead of resetting the active context during navigation."
        ),
        item(
          "Built-in Goal and Budget plugins",
          "A searchable plugin catalog explains each built-in capability, its skills and prompts, and the product surfaces it opens. Chat can mention Goal and Budget plugins with typed identity that survives serialization and replay."
        ),
        item(
          "Financial-profile CSV onboarding",
          "A guided setup flow combines upload review, grouped balances, account confirmation, category strategy, and completion. Incomplete units remain selected with the next required decision visible."
        ),
        item(
          "Account flow trends",
          "Transactions and Quant Overview share reporting-currency income and expense trends with daily and monthly granularity. The browser renders server-owned buckets instead of reconstructing cash flow from a partial transaction list."
        ),
        item(
          "Adjacent-period AI usage comparisons",
          "Usage metrics compare the selected window with the immediately preceding equal-length period, including zero-safe direction for requests, tokens, credits, and cost."
        ),
        item(
          "Issued Dream evidence snapshots",
          "Dream profile writes reference an immutable issued snapshot with evidence identities and a consistent ledger read scope. Readiness diagnostics distinguish missing, truncated, stale, and internally inconsistent evidence."
        ),
      ]),
      group("Changed", [
        item(
          "Bookkeeping defaults come from ranked workspace candidates",
          "Account, category, and match suggestions share one strict server-owned response. Model enrichment can choose only among those candidates, fallback evidence remains available, and a failed suggestion leaves the transaction form usable with an explicit retry."
        ),
        item(
          "Goal proposals expose the funding decision before approval",
          "Goal and account-reconciliation proposals reuse the shared Chat decision bar. Factor health, fixed two-decimal values, and the different funding-account choices appear in the proposal card before the user accepts a change."
        ),
        item(
          "Automation model settings survive the provider upgrade",
          "Provider, model, mode, and reasoning effort are normalized both when saving an Automation and when dispatching its run. Existing definitions migrate to the same supported settings, and unsupported DeepSeek reasoning-off requests use the provider minimum."
        ),
        item(
          "Chat answers preserve the user voice",
          "Answer guidance keeps the requested factual coverage and voice while reducing template phrases. Comparable records use valid Markdown tables, and financial tool and evidence requirements continue to govern the content."
        ),
        item(
          "Account menus make ownership easier to distinguish",
          "Floating command and account menus share selected-row styling while showing the account name, last four digits, balance, and Goal ownership. Keyboard navigation and pointer selection retain composer focus."
        ),
        item(
          "Account activity keeps selection and amount semantics",
          "Recent activity uses the shared table density while preserving row activation, adjacent selection, reconciliation, and signed amounts. Account detail remains responsive, and Goal-managed account restrictions still apply."
        ),
        item(
          "Budget pace retains its financial scope",
          "Monthly pace and budget scope rows share the finance workspace hierarchy, responsive tables, and semantic pace indicators. Overview removes its redundant quick-actions surface without introducing a second financial calculation path."
        ),
        item(
          "Recent AI requests use the shared result table",
          "The recent-request list uses the same table shell as user-facing tool results, alongside backend-calculated adjacent-period comparisons for requests, tokens, credits, and cost."
        ),
        item(
          "Quant carries historical scope and installment commitments",
          "The consolidated cash-flow, liquidity, risk, valuation, and market engines retain installment exposure and historical read boundaries. Current-date macro observations do not imply unavailable historical provider coverage, and missing values remain explicitly unavailable."
        ),
        item(
          "Tool execution uses an immutable run snapshot",
          "Declarations, handlers, capabilities, display metadata, and evidence rules are compiled once and carried through model loops, permissions, resumes, persistence, and audit. Provider schemas and runtime execution can no longer drift within one run."
        ),
        item(
          "Providers use canonical Responses continuation",
          "DeepSeek and adjacent adapters preserve response items, reasoning, usage, tool calls, continuation state, and terminal failures through the shared Responses lifecycle. Unsupported reasoning-off requests map to the provider minimum rather than silently changing mode."
        ),
        item(
          "Tool results use one typed outcome contract",
          "Execution, durable resume, model projection, answer publication, and audit share one outcome shape with explicit availability, retryability, evidence, and failure semantics. Compaction preserves active requests, tool pairs, checkpoints, and output reserve."
        ),
        item(
          "Quant engines share scope and availability",
          "Cash flow, liquidity, risk, valuation, market data, and historical analysis publish self-contained structures tied to one as-of date. Missing observations remain typed empty results instead of becoming fabricated zeroes."
        ),
        item(
          "Finance surfaces share one hierarchy",
          "Accounts, Budgeting, Goals, Installments, Subscriptions, Overview, and AI usage reuse compact KPI cards, stat rails, progress, activity tables, and money formatting while preserving their domain-specific actions."
        ),
        item(
          "Settings use consistent grouped surfaces",
          "Model, Desktop, privacy, profile, and CSV settings now share the same quiet border, radius, and divider language without changing their workflows or error states."
        ),
        item(
          "Answer and Dream typography share presentation tokens",
          "Verified answers, Dream editing and preview, and financial permission cards use the same content scale and spacing. Source presentation remains readable without changing the evidence or approval contract."
        ),
        item(
          "Beta feedback is stored in Vestry PostgreSQL",
          "Authenticated FastAPI routes persist feedback, diagnostics, and a leased Slack outbox atomically. Desktop configuration, privacy inventory, Railway deployment, and observability now describe the same provider-bound data flow."
        ),
      ]),
      group("Fixed", [
        item(
          "Managed Goal decisions stay bound to durable evidence",
          "Goal management reuses the evidence and ledger revision behind the decision instead of treating a fresh display or repeated read as independent proof. Funding previews and later writes retain the same ownership boundary."
        ),
        item(
          "Transaction freshness follows the journal revision",
          "Transaction read frontiers use the canonical Journal revision, so downstream Goal and financial checks detect committed ledger changes rather than relying on a separate transaction counter."
        ),
        item(
          "Payment retries preserve attribution and reconciliation",
          "A durable payment-action identity prevents duplicate payment writes, while FIFO statement attribution and account corrections use the same locked balance view. Conflicting payments or reconciliation requests fail before a partial journal change."
        ),
        item(
          "Financial-profile setup includes its background artwork",
          "The teal artwork referenced by the CSV financial-profile flow now ships with the interface, preventing a missing asset during guided setup."
        ),
        item(
          "Recovered releases leave draft state correctly",
          "Resuming an accepted notarization submission explicitly publishes an existing draft release and verifies the final tag and assets. Release-note rendering reads static changelog data without frontend dependencies and rejects executable expressions."
        ),
        item(
          "Read cursors wait for server acknowledgement",
          "Chat retains a pending cursor until the server acknowledges the same or a later durable position, preventing optimistic local state from losing unread synchronization during reconnects."
        ),
        item(
          "Replay preserves the authoritative active turn",
          "Replay-built state is reconciled against the server-owned active turn. Completed tails settle without duplicating Working rows, while active and imported replicas retain the correct lifecycle."
        ),
        item(
          "Working disclosures merge by tool-call identity",
          "Live and replayed outcomes, commentary, stages, tools, and user-facing results merge into stable disclosures with consistent animation and scrolling instead of exposing raw invocation payloads or duplicate rows."
        ),
        item(
          "Malformed provider calls never leak early",
          "Native and DSML tool calls remain buffered until the provider response is terminal and valid. Partial streams, mirrored blocks, malformed envelopes, and unsupported addressing fail before runtime admission."
        ),
        item(
          "Automation edits reject stale definitions",
          "Every definition write is bound to the version the caller read. A conflict preserves the newer definition and its queued runs instead of allowing a stale editor to overwrite them."
        ),
        item(
          "Dream edits separate revision conflicts from evidence freshness",
          "Profile concurrency is decided by the active base revision, while financial evidence freshness is evaluated through the issued snapshot. Volatile capture timestamps no longer create false semantic revisions."
        ),
        item(
          "Credit-card payments serialize balance decisions",
          "Posted balance, statement attribution, and installment exposure are read through one account view and revalidated under an account-scoped write lock. Stale requests fail before a partial write, while durable action identity keeps retries idempotent."
        ),
        item(
          "Curated memory rejects superseded edits",
          "Only the active leaf of a revision chain can be superseded. Stale or missing targets return a stable API failure while explicit confidence values remain intact."
        ),
        item(
          "Goal analytics scales to real money ranges",
          "Chart domains and ticks follow the visible series and format compact currency values, avoiding fixed bounds that flattened small goals or clipped larger ones."
        ),
        item(
          "Canonical account and transaction contracts stay typed",
          "Account collections, activity rows, funding ownership, credit-card snapshots, evidence roles, and flow buckets now use generated response models throughout the frontend. Superseded wrapper aliases have been removed rather than retained as compatibility debt."
        ),
      ]),
      group("Security", [
        item(
          "Evidence publication fails closed",
          "Attribution materializes atomically and accepts only exact canonical quantity replay. Unrelated records, invalid semantic roles, inconsistent snapshots, and unresolved formula references cannot be published as verified support."
        ),
        item(
          "Desktop startup uses an install-bound secret",
          "The Electron process and local sidecar exchange a per-install startup token through a protected cookie boundary. Headless release probes use an isolated data home and never touch the user's real Vestry application data."
        ),
        item(
          "Embedded PostgreSQL requires pgcrypto",
          "Desktop bootstrap and RAG storage require pgcrypto-backed archive manifests, owner-scoped row security, and a verified digest implementation. Missing extension support is a fatal startup error rather than a degraded integrity mode."
        ),
        item(
          "Release recovery is source-bound and resumable",
          "An interrupted Apple submission keeps its exact signed App archive, SHA-256, submission ID, source commit, and channel outside the checkout. Recovery resumes that submission and refuses a rebuild or duplicate upload when accepted state already exists."
        ),
        item(
          "Desktop telemetry remains consent-bound",
          "Optional analytics and crash reporting default to off, native payloads that cannot be scrubbed are disabled, and preference changes take effect without restarting the financial sidecar."
        ),
      ]),
    ]
  ),
  release(
    '0.2.6',
    'Aug 22, 2026',
    ['Desktop', 'Reliability', 'Updates'],
    "Desktop upgrade fixes",
    "This update fixes desktop startup for existing workspaces upgrading from 0.2.5 or earlier. The app now includes the complete database migrations required by Chat, reasoning settings, and Automations. Packaged migration files are checked against their source before signing, and the upgrade continues with the existing financial database.",
    [
      group('Fixed', [
        item(
          'Existing workspaces start after updating',
          'Desktop can run the pending assistant-phase hard cut when an older workspace has not yet recorded it. The required SQL is available inside the signed application, so backend initialization no longer exits with code 3 before Vestry opens.'
        ),
        item(
          'All runtime migration dependencies ship together',
          'Chat turn control, assistant phases, DeepSeek reasoning effort, Automation model mode, and Responses loop-state migrations are copied from one authoritative directory instead of a hand-maintained single-file allowlist.'
        ),
      ]),
      group('Security', [
        item(
          'Packaged migrations are checked byte for byte',
          'The release gate compares the complete source and packaged migration directories before signing. Missing, stale, or unexpected SQL now fails the build instead of reaching an installed user.'
        ),
        item(
          'Failed startup leaves financial data unchanged',
          'The 0.2.5 failure occurred before the missing hard-cut SQL could execute and inside a database transaction. This forward hotfix keeps the existing database and immutable 0.2.5 release intact rather than applying a manual repair or downgrade.'
        ),
      ]),
    ]
  ),
  release(
    "0.2.7",
    "Aug 27, 2026",
    ["Chat", "Goals", "Transactions", "Subscriptions", "Overview", "Desktop", "Privacy"],
    "Transaction suggestions and faster startup",
    "Transaction suggestions now appear from available workspace data before optional AI enrichment, and the desktop app opens before background recovery finishes. Goal funding respects the balance attributed to each Goal, while Chat preserves branch history and manual Thinking expansion. Overview shows ten recent transactions, budget details remain open across the hover gap, and subscription previews explain their recurring counts and posting behavior. DeepSeek web search returns structured results. This release also improves transaction marks, subscription editing, profile-save ordering, sidebar controls, and recovery of Automation and Dream work.",
    [
      group("Highlights", [
        item(
          "Quick suggestions are useful immediately",
          "The transaction form returns deterministic account, category, tag, and title candidates from the current workspace without waiting for a model. Optional enrichment is capped at three seconds, stale requests are canceled, and automatic retries cannot turn a convenience into a blocked entry flow."
        ),
        item(
          "Goal funding respects ownership",
          "Contribution and release quotes use only the account balance attributed to the active Goal. A stale quote is revalidated against the same ownership policy, so another Goal cannot accidentally lend its reserved funds to the current action."
        ),
        item(
          "Chat state survives branching and replay",
          "Regenerating or editing from an earlier prompt creates a canonical branch with its own lineage, while validated evidence is rebound only within the permitted session. Replayed Markdown preserves inline code, backtick runs, fenced blocks, and code spans inside GFM tables."
        ),
        item(
          "Financial surfaces speak one visual language",
          "Subscription previews, recurring status, native-app artwork, transaction category marks, Overview KPIs, and the Monthly budget hover card now use aligned money, percentage, spacing, progress, and icon presentation."
        ),
        item(
          "Desktop becomes usable before background recovery finishes",
          "Required ledger and Chat storage still gate readiness, but durable Chat recovery and automation backlog work continue after the local application can open. Shutdown cancels that work cleanly, and snapshot compression remains compatible with existing backups."
        ),
      ]),
      group("Added", [
        item(
          "Structured DeepSeek web search results",
          "Current-information requests receive official result titles, dates, sources, URLs, and citations through the shared evidence path. Scout remains focused on market and macro analysis instead of maintaining a second general-search implementation."
        ),
        item(
          "Richer Monthly budget context",
          "Hovering the toolbar budget scale now compares budget utilization with the current-month savings rate and shows Actual, Expected, and Projected positions on the existing dense scale without replacing its strip geometry."
        ),
      ]),
      group("Changed", [
        item(
          "Overview shows ten recent transactions",
          "Recent activity expands to ten rows. Period presets prefetch one at a time during idle work, and KPI trajectories reveal alongside richer spending-pace details."
        ),
        item(
          "Budget details stay open across the hover gap",
          "The Monthly budget trigger and card share hover intent, allowing the pointer to cross the gap without prematurely closing the disclosure. Utilization and current-month savings rate retain the compact dual-metric hierarchy."
        ),
        item(
          "Subscription previews explain recurring counts and posting",
          "Previews combine KPI-style amounts, recurring counts, compact billing rows, and concise Auto-post status. Native artwork, including Spotify, has an explicit presentation mode rather than being guessed from the SVG contents."
        ),
        item(
          "Transaction marks cover more than categories",
          "Category, transfer, reconciliation, and installment marks share consistent geometry and restrained semantic colors across transaction and subscription surfaces. Brand logos remain contained while native app artwork fills its tile."
        ),
        item(
          "Search retires the parallel legacy providers",
          "General web research uses structured DeepSeek results through the shared permission, prompt, runtime, and Automation contracts. Legacy X Search and the separate Scout general-search implementations are removed; Scout keeps its market and macro role."
        ),
        item(
          "Working activity uses one disclosure model",
          "Permissions, tool outcomes, result tables, streaming Thinking, and completed tool groups share one structured activity system. Placeholder narration is removed while useful outcome data remains available on demand."
        ),
        item(
          "Subscription editing separates identity from accounting",
          "Posted subscriptions can update safe presentation metadata such as category and identity while locked accounting fields remain protected. Canonically unchanged values are removed before proposal review."
        ),
        item(
          "Overview responds to usable workspace width",
          "KPI trajectories, recent activity, period prefetching, and wide or narrow layout respond to the page container rather than the outer window, keeping the dashboard coherent beside navigation and auxiliary panels."
        ),
        item(
          "Tool schemas remain canonical until provider projection",
          "Goal, Remember, subscription, bookkeeping, and question-result contracts preserve nullable unions and structured tables in the registry. Provider-specific schema restrictions are applied only at the Gemini boundary."
        ),
      ]),
      group("Fixed", [
        item(
          "Regenerated conversation lists show the latest branch leaf",
          "Editing an earlier prompt forks from its original turn and preserves lineage. The session list displays the latest leaf of each regenerate branch, avoiding a collection of superseded sibling entries."
        ),
        item(
          "Thinking expansion survives activity updates",
          "Streaming activity changes preserve the expanded Thinking disclosure. Completed tool groups collapse consistently, and permissions and result tables retain their structured outcome instead of placeholder sentences."
        ),
        item(
          "Startup recovery avoids an Automation backlog burst",
          "Desktop dispatches pending Automation recovery at a bounded pace after readiness and cancels recovery when shutting down. New PostgreSQL snapshots avoid double compression while older backups remain restorable."
        ),
        item(
          "Dream completion reflects the durable profile result",
          "Profile update and no-change commits are terminal typed outcomes rather than triggers for a second finalizer. Blocked recovery, issued evidence, and replay idempotency remain intact."
        ),
        item(
          "Profile saves reject late refreshes",
          "Successful profile and avatar mutations advance the authentication epoch, keeping the saved timezone authoritative when an earlier refresh completes after the write."
        ),
        item(
          "Sidebar actions no longer cover session titles",
          "Hover and keyboard focus reveal row actions over an active-aware gradient mask while preserving title geometry, the Automation marker, and accessible pin controls."
        ),
      ]),
      group("Security", [
        item(
          "Release signing cleans up its isolated keychain",
          "Certificate-import and keychain passwords stay on separate command boundaries. Signing uses the prepared keychain, restores the runner search list, and removes signing material on success or failure. Packaged-runtime checks also stop importing the retired Scout memory implementation while retaining Quant, currency, database, and migration checks."
        ),
        item(
          "Retired Goal automation contracts are removed",
          "Persisted definitions and pending snapshots migrate to the supported Goal portfolio capability during bootstrap and upgrade. Removed aliases stay unavailable instead of silently resolving to legacy behavior."
        ),
        item(
          "Cross-session evidence imports remain forbidden",
          "Branch regeneration can carry validated evidence to its target session, but unvalidated evidence from another session is rejected rather than entering a new answer lineage."
        ),
      ]),
    ]
  ),
  release(
    '0.2.8',
    'Sep 2, 2026',
    ['Missions', 'Chat', 'Ledger', 'Quant', 'Goals', 'Subscriptions', 'Desktop'],
    "Financial Missions and image input",
    "Financial Missions now track a plan, acceptance criteria, and progress against the ledger. Images are supported directly in Chat and remain available through context compression and follow-up turns. You can steer active work, inspect live evidence status, and continue reading long answers as tools run. Recurring subscriptions and installments can post automatically, parent categories work across financial views, and foreign-currency purchases retain their settlement amounts. Card payments can be recorded before a statement closes. This release also improves monthly comparisons, Goal funding links, mixed-currency formulas, Automation recovery, permission cleanup, and persistence of the first answer text.",
    [
      group('Highlights', [
        item(
          'Financial Missions carry a plan from question to outcome',
          'Start a Mission from Chat or a suggested task, inspect its plan beside the active conversation, and follow each required calculation, scenario, and deliverable through completion. The plan remains attached to the user and updates from the same run that is doing the work.'
        ),
        item(
          'Mission progress follows the ledger',
          'Financial work is pinned to a known ledger revision. When a transaction or other journal change affects the inputs, Vestry marks the relevant Mission work for refresh instead of presenting an old result as current.'
        ),
        item(
          'Images are native Chat input',
          'Add an image from the file picker or drag it into the composer, inspect it before sending, and reopen it from the transcript. Vestry keeps the image with the durable turn and selects a vision-capable model when the request requires one.'
        ),
        item(
          'Long answers remain readable while work continues',
          'Working activity, context compression, evidence updates, permission state, and tool outcomes update in place. Scrolling follows the active response when wanted but respects a reader who drags the scrollbar or moves back to inspect earlier work.'
        ),
        item(
          'Recurring bookkeeping runs across the whole ledger',
          'Subscriptions and installment schedules post automatically from one background service for every active ledger owner. Duplicate manual posting routes and controls are removed, so one schedule cannot be processed through competing paths.'
        ),
      ]),
      group('Added', [
        item(
          'Context compression has its own Working row',
          'Automatic and manual context compression appear as a stable activity that updates in place during live use and replay. A completed or failed compression cannot move back to a running state, and older stored activity remains readable.'
        ),
        item(
          'Mid-turn steering stays inside the active work',
          'Messages that steer an ongoing answer appear within its Working timeline instead of being duplicated as separate top-level conversation bubbles. Live evidence updates use the same evidence identity after reconnecting.'
        ),
        item(
          'Statement payments confirm the recorded amount',
          'After a statement payment posts successfully, a confirmation toast names the account and the amount paid. The confirmation follows the completed payment write.'
        ),
        item(
          'Local provider credentials become available to the workspace',
          'Missing stored provider keys can be seeded from the local app environment during startup or owner claim. Existing stored credentials remain authoritative; models without a stored key are disabled and lead to Settings. A seeding failure does not block local startup or profile creation.'
        ),
        item(
          'Mission acceptance graphs',
          'Each Mission can describe the metrics, scenarios, evidence, and deliverables required for completion. Every acceptance item is linked to a declared output, preventing a plan from completing before its promised result exists.'
        ),
        item(
          'Live evidence status',
          'Evidence appears as tools finish, with proof status moving from pending to available or missing without holding back the rest of the response. Reconnects reuse the same evidence identity instead of adding duplicates.'
        ),
        item(
          'Calendar-month spending comparisons',
          'Quant can compare the selected month with the previous calendar month and a trailing average for both total spending and leading categories, using aligned complete-month periods and inspectable calculation evidence.'
        ),
        item(
          'Mid-cycle credit-card payments',
          'Record a real payment against the open statement cycle before it closes. Vestry preserves finalized-statement behavior while treating the currently accrued balance as payable for a prepayment plan.'
        ),
        item(
          'Plugin-to-Chat handoff',
          'Open Chat directly from a Plugin with a typed mention already in the composer. The visible plugin name remains distinct from the @ trigger and participates in the normal editable message flow.'
        ),
      ]),
      group('Changed', [
        item(
          'Mission state completes with its owning Chat turn',
          'Missions are stored for their owner, admitted through the Mission planning controls, and projected from the active run. The final Mission state is attached atomically to the first terminal Chat commit, while ledger mutations enqueue durable refresh notifications without copying transaction rows into the Mission.'
        ),
        item(
          'Mission graph replacements preserve runtime state',
          'Definitions and replacement plans update atomically. Each acceptance clause resolves to exactly one declared output, a node cannot succeed before its required result exists, and terminal nodes with incomplete verified resources fail instead of silently satisfying the plan.'
        ),
        item(
          'Images survive compression and continuation',
          'Image input is validated and canonicalized before a vision turn starts. Structured image content remains attached through admission, execution, context compression, transcript persistence, and resume, and the Desktop picker supplies the native multimodal payload.'
        ),
        item(
          'Queued messages share the composer surface',
          'The message queue uses updated queue glyphs, a drag handle revealed on hover, and the same composer surface as the active message input.'
        ),
        item(
          'Subscription artwork keeps explicit brand identity',
          'Curated native icons fill the tile and external logos retain padding. Apple Music and Uber identities are updated consistently across subscription surfaces.'
        ),
        item(
          'Parent categories work end to end',
          'Transactions, proposals, recurring charges, CSV review, filters, and automation forms can use a parent category directly. Vestry still rejects missing, cross-ledger, or financially incompatible categories.'
        ),
        item(
          'Foreign purchases retain settlement meaning',
          'A purchase keeps its original charge currency and records the amount settled from the paying account. Review cards show both values, while cross-currency transfers continue to use the amount actually received.'
        ),
        item(
          'Goal funding puts the bound account in reach',
          'The funding header shows the linked account, current amount, target, and progress together. Deposit and Withdraw remain the main actions, while including the account balance, changing the binding, and archiving stay in one account menu.'
        ),
        item(
          'Subscription dates use one shared calendar',
          'Subscription pages, Overview, and date pickers now share the same month header, selected-day behavior, and billed-day markers. Native app artwork fills its tile, while external logos keep a consistent contained treatment.'
        ),
        item(
          'DeepSeek Flash uses the vision-capable profile',
          'Saved preferences and scheduled work move to the current multimodal Flash model through one upgrade path. Thinking-mode requests keep only the tool options supported by the provider.'
        ),
      ]),
      group('Fixed', [
        item(
          'Mixed-currency formulas keep the ledger reporting currency',
          'A formula result retains its own currency while the batch reporting currency continues to come from the ledger. Reordering mixed-currency inputs cannot change the reporting currency, and incompatible quantities or source scopes fail without publishing evidence.'
        ),
        item(
          'FX and multiplied quantities verify with their real units',
          'Formula attribution cancels foreign-exchange conversion factors and reduces multiplicative unit chains, including month-to-quarter provenance. Valid conversions remain traceable rather than being rejected because their intermediate units differ.'
        ),
        item(
          'Mentioning a tool cannot remove other permitted tools',
          'Writing a canonical tool name in Chat no longer narrows the admitted capability set. The typed request and its explicit route constraints determine available tools consistently across execution, checkpoints, and resume.'
        ),
        item(
          'Compression discards stale discovery grants safely',
          'Saved tool-discovery grants are checked against the current catalog and schema revisions. Stale grants are removed, valid tools remain available, and an empty reconciled discovery section is omitted instead of aborting context compression.'
        ),
        item(
          'Non-retryable failures do not execute repeatedly',
          'A tool that reports a non-retryable failure is blocked from duplicate execution for the rest of that durable turn, including after resume. Alternative recovery tools remain available, and a later independent turn is not quarantined.'
        ),
        item(
          'Domain rejections remain actionable for Chat',
          'Typed tool failures preserve bounded domain-validation details so the model can correct an invalid transaction or other request. Error envelopes are not passed through the success-result projector or reduced to an unhelpful generic outcome.'
        ),
        item(
          'Automation recovery creates a fresh valid attempt',
          'A corrupted checkpoint can be marked retryable so the scheduler admits a new attempt. Attempt identifiers and recovery classification share one owner, and required nullable continuation fields survive storage, hashing, admission, and restart.'
        ),
        item(
          'The first answer text is persisted immediately',
          'The initial assistant delta no longer waits for the normal 20-millisecond batching window. A turn must name a provider and model explicitly rather than silently falling back to an unrelated default.'
        ),
        item(
          'Global dialogs remain above the sidebar peek',
          'Opening an account menu, global search, or transaction overlay lowers the collapsed-sidebar peek beneath the portal. Closing the overlay restores its normal hover layer.'
        ),
        item(
          'Welcome-state writes preserve concurrent onboarding changes',
          'Replacing welcome-stage data locks the owning onboarding row before the write, preventing competing updates from overwriting state that changed between reading and saving.'
        ),
        item(
          'Desktop development sessions keep separate runtime state',
          'Concurrent development sessions cannot share the same checkout runtime, and Electron renderer builds use a separate Vite cache namespace. Runtime locks are cleaned up through the matching lifecycle.'
        ),
        item(
          'Working disclosure no longer jumps during streaming',
          'Opening or closing activity, shrinking transient content, dragging the scrollbar, and receiving new tokens all use the same viewport ownership rules. Manual reading position is preserved until the user returns to follow mode.'
        ),
        item(
          'Orphaned permission requests retire cleanly',
          'A permission card that cannot recover its private continuation after restart is closed instead of leaving the conversation permanently blocked. Terminal turns remove their pending interactions from the active transcript.'
        ),
        item(
          'Payment approvals survive persistence',
          'Credit-card proposal snapshots and results now use durable JSON values with stable decimal and date representations, so approving one item or the full group produces the same recoverable payment state.'
        ),
        item(
          'Business dates govern account lifetime',
          'Created and archived accounts are evaluated in the ledger timezone for historical net worth and Goal funding, eliminating boundary errors around midnight UTC.'
        ),
        item(
          'Getting Started remembers completion',
          'Checklist marks persist across sessions and the card dismisses itself once every step is complete, rather than asking a returning user to repeat onboarding work.'
        ),
      ]),
      group('Security', [
        item(
          'Import errors redact internal ledger details',
          'CSV import maps ledger rejection classes to stable, actionable messages. Raw database exceptions, service diagnostics, and secret-bearing internal failure text stay out of the import response.'
        ),
        item(
          'Attribution contract failures stop answer publication',
          'Compilation and deterministic verification remain on the live final-answer path. A contract violation cannot be downgraded into visible unverified answer text.'
        ),
        item(
          'Scout bounds ticker requests before execution',
          'Ticker lists enforce both a maximum count and a maximum ticker length at the tool schema boundary, rejecting oversized requests before market work begins.'
        ),
        item(
          'WebSocket identity follows the explicit token',
          'When a connection supplies an access token, that identity takes precedence over an ambient browser session cookie, preventing the connection from inheriting the wrong signed-in context.'
        ),
        item(
          'Provider secrets stay out of validation errors',
          'Oversized API keys are rejected at the settings boundary without echoing the submitted value. Valid credentials still reach encrypted storage unchanged.'
        ),
        item(
          'Financial memory creation stays tool-owned',
          'The interface cannot create a financial-state memory unless the action is explicitly forced, preserving the boundary between user-authored notes and numeric state produced by financial tools.'
        ),
      ]),
    ]
  ),
  release(
    "0.2.9",
    "Sep 6, 2026",
    ["Onboarding", "Accounts", "Goals", "Chat", "Desktop"],
    "Resumable setup and Goal creation",
    "Setup forms now preserve progress through account creation, card details, and Goal funding. Account views show balance changes and recent activity, while imported history can inform cash-flow guidance. Chat accepts image drops and keeps readable attachments when another upload fails. You can mark previous Automation runs as read and inspect an installment plan before editing it. Subscription dates follow the effective schedule, and budget pace shows reserve and deficit. This release also improves amount precision, Mission conflict handling, restored conversations, password checks, avatars, and empty or compact views.",
    [
      group("Highlights", [
        item(
          "Set up a ledger through recoverable forms",
          "Choose CSV import or manual setup, review the account and category information, and continue from the saved draft. Completing setup enters the workspace through a welcome flow whose progress belongs to the signed-in user."
        ),
        item(
          "Review account balances and card payments in one journey",
          "Accounts show balance changes and frequently used cards. Statement repayment moves through account selection, amount entry, review and confirmation, including the actual funding amount when currencies differ."
        ),
        item(
          "Create and fund Goals without losing progress",
          "Goal creation has its own page. If funding needs another attempt, the created Goal remains available; the funding panel separates deposits, withdrawals, account management and deposit history."
        ),
        item(
          "Attach images directly to Chat",
          "Drop supported images anywhere on the composer or use the attachment menu, preview the accepted files, and send them through the existing image-aware conversation flow. The plus button can open and close the same menu."
        ),
      ]),
      group("Added", [
        item(
          "Cash-flow guidance from imported history",
          "CSV setup summarizes complete calendar months, converts amounts using transaction-date exchange rates, and reports average income and spending alongside period, stability and availability. Missing conversion data stays visible rather than becoming invented income."
        ),
        item(
          "Account balance changes and recent activity",
          "Account rows can sort by balance changes derived from account snapshots. Frequently used cards follow recorded purchases, and card details filter recent transactions to the selected account before pagination."
        ),
        item(
          "Read all previous Automation runs",
          "Mark the complete history of one Automation as read. Already-read runs are skipped, successful updates remain visible when another request fails, and Chat unread indicators refresh from the resulting state."
        ),
        item(
          "Inspect installment plans before editing",
          "Open a saved installment plan to review its contract, fees, final payment and billing progress. Editing is explicit, and a successful save refreshes the details with the server response."
        ),
      ]),
      group("Changed", [
        item(
          "Subscription dates follow the effective date",
          "Monthly, quarterly and yearly schedules use their effective date as the shared anchor. Editing, CSV import and command-line contracts follow that rule, with month-end clamping retained."
        ),
        item(
          "Amounts retain precision across entry styles",
          "Large payment forms share animated amount entry and currency attributes; compact settings fields retain native text entry. Raw decimal precision, focus, blur, required fields and invalid states remain available to the owning form."
        ),
        item(
          "Account identity is consistent across forms",
          "Account selectors, transaction forms, CSV review and demonstrations share network marks and card endings. Missing accounts, categories or tags remain explicit field errors."
        ),
        item(
          "Card details keep management and privacy together",
          "Card details support balance privacy, front and back presentation, color choices, archive and restore, and recent activity. Loading and failure states stay associated with the selected account."
        ),
        item(
          "Goal funding actions have clearer priorities",
          "The current funding amount leads the panel, with target and completion alongside it. Deposit and Withdraw remain direct actions, while changing or unlinking an account and archiving stay in management controls."
        ),
        item(
          "Budget pace shows reserve and deficit",
          "The monthly budget disclosure compares actual, expected and projected spending using the budget pace result. Reserve and deficit replace the unrelated savings-rate display."
        ),
        item(
          "Shared form and action feedback",
          "Settings, imports, budgeting and Automation use shared grouped forms. Primary actions share pointer, keyboard, disabled and reduced-motion behavior, and money privacy transitions use the same presentation primitives."
        ),
      ]),
      group("Fixed", [
        item(
          "Mission conflicts preserve accepted state",
          "Version conflicts produce recoverable outcomes, terminal archival requires the accepted version, and repeated ledger invalidations do not advance an unchanged Mission."
        ),
        item(
          "Incompatible interrupted conversations retire cleanly",
          "Startup and migration retire old conversation checkpoints that cannot continue with the current runtime. Pending permissions and active projections reach a terminal state, while supported admission checkpoints remain restartable."
        ),
        item(
          "Mention deletion respects the caret boundary",
          "Backspace and Delete act only on the adjacent mention, preserving surrounding whitespace and selection behavior. Account and plugin mentions align with the text, and collapsed message fades match their actual background."
        ),
        item(
          "Attachment failures do not discard readable images",
          "File selection and dropping retain successfully read images when another file fails. Text drags are ignored, folders are rejected, and the drop hint clears when the drag leaves or ends."
        ),
        item(
          "Unchanged statements keep their timestamps",
          "Rebuilding a credit-card statement projection with identical values no longer advances its modification time."
        ),
        item(
          "Password checks keep the service responsive",
          "Account creation and authentication run password work outside the main event loop. Creation finishes hashing before taking a database connection, while unavailable users retain the existing verification behavior."
        ),
        item(
          "Avatar replacements receive unique cache versions",
          "Each successful local avatar replacement gets a distinct cache key, including repeated uploads."
        ),
        item(
          "Desktop logs survive a detached development session",
          "A detached backend owns its log file and can continue writing after Electron exits. Readiness follows the current start rather than replaying an old log line."
        ),
        item(
          "Empty and compact views stay useful",
          "An Automation with no history offers a run action, Overview expert covers fill responsive cards, and the payment calendar separates weekday headings from dates."
        ),
      ]),
      group("Security", [
        item(
          "Patched API client generation",
          "The API client generator is updated to a patched release addressing code-injection advisories in generation. This changes the build toolchain rather than adding a new financial-data permission."
        ),
      ]),
    ]
  ),
  release(
    "0.2.91",
    "Sep 11, 2026",
    ["Subscriptions", "Installments", "Chat", "Accounts", "Desktop"],
    "Recurring payment calendars and installment previews",
    "You can now review subscriptions in a shared billing calendar, pause or resume them from their details, and compare installment plans in one table. Changes to active installments can be previewed while preserving paid history. Chat accepts image drops across the window and lets you inspect an image before sending; follow-up answers retain their financial sources and calculations. Bookkeeping suggestions appear as you fill in a form, and amounts remain readable while exchange rates load. This release also improves account details and welcome screens, fixes desktop startup and reload recovery, and strengthens backup verification and update checks.",
    [
      group("Highlights", [
        item(
          "See your recurring payments together",
          "The subscription workspace and Overview share a billing calendar. Select a date to see its charges, recognize services by their icons, and move between the calendar and a subscription table with account, frequency, status and amount details."
        ),
        item(
          "Adjust commitments without rewriting paid history",
          "Pause or resume subscriptions and review changes to their dates, amounts and accounts. For active installment plans, preview how revised terms affect future payments before confirming; payments already recorded keep their original allocation."
        ),
        item(
          "Keep follow-up answers connected to their evidence",
          "Continue a financial discussion or revisit a previous answer with its supporting sources and figures preserved. References remain available when the conversation grows longer or resumes after an approval."
        ),
        item(
          "Get bookkeeping help while you fill in the form",
          "Account, category, tag and title suggestions appear progressively. You can keep editing while they arrive, and a later suggestion does not overwrite a choice you have already made."
        ),
      ]),
      group("Added", [
        item(
          "Compare installment plans in one table",
          "Scan payment frequency, funding account, recorded progress, next payment, paid amount and remaining commitment in one place. Filter or sort the plans and open a row to inspect its details."
        ),
        item(
          "Preview changes to an active installment plan",
          "Review changes to the amount, fees, number of installments, cadence and future funding account before saving. Once payments exist, their currency and recorded progress cannot be rewritten through a contract edit."
        ),
        item(
          "Pause and resume from subscription details",
          "Open an existing subscription to pause or resume it directly. A successful action updates its status and closes the form, without also saving unrelated field edits that you have not submitted."
        ),
        item(
          "Drop images anywhere in the Chat window",
          "While the Chat composer is open, drag supported images over the message area or sidebar as well as the input. The drop hint remains stable as you move around the window and clears when the drag ends."
        ),
        item(
          "Inspect an image before sending it",
          "Open a draft attachment thumbnail in the image viewer, then close the viewer and continue writing with the attachment still in place. Previewing, removing and sending remain separate actions."
        ),
      ]),
      group("Changed", [
        item(
          "Subscription changes stay together",
          "A subscription uses its chosen date and frequency to determine future charges. When a reviewed change includes schedule, account, description or active status, those changes apply together; an outdated edit cannot silently replace a newer one."
        ),
        item(
          "Active services have a browsable visual overview",
          "An animated row of service icons sits above the subscription calendar and excludes paused subscriptions. Hover to pause and inspect the collection, then move away to continue the animation."
        ),
        item(
          "Amounts stay readable while exchange rates load",
          "Subscription and installment summaries retain a dated reference conversion while a live rate is unavailable, or show the original currency when no conversion exists. Live quotes replace estimates when they arrive; display estimates do not determine accounting entries."
        ),
        item(
          "Account cards open into steadier details",
          "Frequently used cards show the signed account balance and reserve space for recent transactions while loading. View detail takes you to the full account page, and horizontal card lists fade naturally at their edges."
        ),
        item(
          "A more polished welcome and everyday workspace",
          "The first-entry welcome introduces Vestry with an animated wordmark and a glass-like backdrop. Buttons, account actions, Overview figures and budget details receive more consistent materials, spacing and feedback, with reduced-motion preferences respected where supported."
        ),
      ]),
      group("Fixed", [
        item(
          "Welcome content no longer blanks the desktop",
          "Opening the welcome experience loads the intended content instead of returning the main application inside it. Missing documents fail clearly instead of recursively opening the workspace."
        ),
        item(
          "Upgrades remember the existing desktop workspace",
          "The desktop keeps its local application address across upgrades, preventing address changes from making saved browser state appear new and repeatedly showing Get started. Conflicting local services produce a startup error instead of being replaced."
        ),
        item(
          "Reload remains available after a page failure",
          "If a page crashes while a dialog was open, the recovery screen still accepts clicks. You can use Reload Vestry to return to the application."
        ),
        item(
          "Automation updates can reconnect after a failure",
          "A failed update connection now closes so the normal reconnect flow can restore live Automation updates instead of leaving the view attached to a broken connection."
        ),
        item(
          "Completed DeepSeek answers finish without an extra rewrite",
          "Complete answers in Chat and CSV review can finish directly. Empty or malformed responses still use bounded recovery, and provider control text is kept out of the final answer."
        ),
        item(
          "Recoverable calculation mistakes get a correction attempt",
          "Malformed tool requests can be corrected within the current response. Financial calculations keep currency, period and percentage meanings consistent, and genuinely incompatible inputs remain explicit failures rather than becoming plausible-looking numbers."
        ),
        item(
          "Credit-card payment reviews show both amounts",
          "Payment proposals display valid decimal amounts for both the card balance being repaid and the funding account being charged. Missing or invalid values remain unavailable instead of appearing as zero."
        ),
        item(
          "Consistent identities for financial formulas",
          "Financial calculations normalize named formula identities and report repairable formula failures to the conversation. A correction can reuse the authored evidence instead of treating the same formula as a different calculation."
        ),
      ]),
      group("Security", [
        item(
          "Backup verification covers nested files",
          "Files named manifest.json inside backed-up folders now receive the same integrity verification as other files, so their contents cannot change unnoticed during backup validation."
        ),
        item(
          "Safer update checks",
          "Update information is read with an updated parser that limits excessive processing of specially crafted content."
        ),
      ]),
    ]
  ),
  release(
    "0.2.92",
    "Sep 16, 2026",
    ["Onboarding", "Accounts", "Credit Cards", "Chat", "Diagnostics"],
    "Setup recovery and provider key verification",
    "Setup now lets you verify provider keys, preview category trees, create accounts with live card previews, and return to unfinished work. You can add another account without losing the first and sign in with another account on the same Mac. Chat resumes after questions and approvals using completed actions, preserves reading position, and shows what evidence checks covered. Open card cycles can be reconciled while new charges continue. This release also fixes deliberate removal of balance corrections and posted subscription charges, runway for depleted assets, usage reporting after failures, xAI continuation, and nested CSV metadata.",
    [
      group("Highlights", [
        item(
          "Resume setup where you left off",
          "Move through your profile, provider keys, category choices and account setup with saved progress. A failed key check or account correction stays available for repair instead of restarting the whole journey."
        ),
        item(
          "Verify provider keys before saving",
          "Settings and onboarding share the same key verification. Invalid keys receive an actionable result, failed replacements preserve an existing saved key, and retrying an incomplete setup does not resave keys that already succeeded."
        ),
        item(
          "Continue from completed financial actions",
          "After answering a clarification, approving a proposal or reconnecting, Chat resumes unfinished work from the recorded result. Already completed writes and their review cards are restored without applying the same action again."
        ),
        item(
          "Reconcile an open card cycle and keep using the card",
          "Record a payment and balance correction together, then continue adding charges. The open statement refreshes from the journal and carries the remaining amount into the next cycle without freezing the statement prematurely."
        ),
      ]),
      group("Added", [
        item(
          "Preview a complete category template",
          "Choosing a category template shows its full tree beside the selector. Change the selection to compare structures before confirmation, with a stacked layout on narrower windows."
        ),
        item(
          "Create accounts with live card previews",
          "Account creation and details share interactive card previews, card colors and changing balance displays. Your selected color follows the account after creation."
        ),
        item(
          "Create another account without losing the first",
          "Continue adding accounts during manual setup or skip an unfinished extra account. Previously created accounts stay saved, and corrected review drafts are checkpointed before setup finishes."
        ),
        item(
          "A welcome you advance yourself",
          "Continue moves through the brand background, workspace preview and privacy explanation. The first two views keep the same introduction, and welcome completes only when you choose Get Started."
        ),
      ]),
      group("Changed", [
        item(
          "Two clear liquidity choices",
          "Accounts use Liquid or Non-liquid. Existing unclassified accounts and setup drafts become Liquid during this update; explicit Non-liquid choices stay unchanged. New accounts start as Liquid, and changing a name never changes the classification used by Quant and Goal analysis."
        ),
        item(
          "One read position for Chat and Automation",
          "History, badges and unread counts use the same saved conversation position. Only displayed events are acknowledged, so opening a view before it finishes loading does not silently mark unseen work as read."
        ),
        item(
          "Financial references keep their authored meaning",
          "Visible numbers remain attached to the evidence explicitly selected for them, including after streaming and replay. Similar amounts are no longer guessed to refer to the same fact."
        ),
        item(
          "Combine compatible sources within one ledger",
          "Financial answers can compose authenticated source scopes from the same ledger while preserving the original query, time period and typed calculation inputs."
        ),
        item(
          "See what the evidence check covered",
          "Chat reports checked numeric references and citation groups, or clearly identifies an empty check scope. This description does not claim that a financial action was executed."
        ),
        item(
          "Sign in with another account on the same Mac",
          "A local installation can serve more than one authenticated account. Profiles, ledgers and paired-device grants remain owned by their account, and deployment environment keys are no longer copied into a user profile."
        ),
        item(
          "More consistent setup and account controls",
          "Profile, account and category setup share the established typography. Category name inputs use the available column, and guidance previews use more restrained corner shapes."
        ),
        item(
          "More room for category names",
          "Inline category-name editing expands within the available column, making longer names easier to review without changing category identity or hierarchy."
        ),
      ]),
      group("Fixed", [
        item(
          "Stop survives ownership recovery",
          "Stopping Chat remains effective when a run is waiting for permission or recovering an expired worker lease. Restarting or reconnecting cannot silently revive the stopped work."
        ),
        item(
          "Clarifications leave actionable repair details",
          "Malformed clarification fields and recoverable tool inputs retain structured repair information. Answering a question can continue the requested action instead of leaving tools disabled for the rest of the conversation."
        ),
        item(
          "Remove a balance correction deliberately",
          "Correction records can be deleted from transaction cards and account activity through their accounting boundary. Their matching journal is voided while direct amount editing remains unavailable."
        ),
        item(
          "Delete a posted subscription charge without recreating it",
          "A posted subscription transaction can be deleted while its occurrence identity stays recorded, preventing a later scheduler retry from adding the same charge again."
        ),
        item(
          "Depleted assets take precedence in runway",
          "Zero or negative available assets report depletion and zero runway consistently in projections, stress scenarios and spending simulations, including when the income branch would otherwise appear stable."
        ),
        item(
          "Provider startup failures stay isolated",
          "A provider that cannot initialize its client no longer prevents other configured providers from warming up. The original error remains available and cancellation still propagates."
        ),
        item(
          "Reported usage survives a failed attempt",
          "Authoritative provider usage is counted even when an attempt later fails or is cancelled. Missing usage is not estimated into existence, and failed benchmark attempts do not become successful samples."
        ),
        item(
          "xAI continuations retain the complete response",
          "Encrypted and unencrypted reasoning fields survive streamed completion and a resumed adapter, preserving the provider context needed to continue the same conversation."
        ),
        item(
          "Unusually nested CSV metadata does not abort an import",
          "Metadata that exceeds the decoder depth is treated as invalid metadata. The original external identifier and transaction amount remain available to the normal import path."
        ),
        item(
          "Category failures are diagnosable",
          "A failed category request returns a stable error response while the diagnostic event retains its exception chain, rather than exposing raw internal error text in the interface."
        ),
        item(
          "Local reset removes dependent state consistently",
          "Resetting a local test workspace clears goal revision references and orphaned Automation events within the owning transaction while preserving other accounts. The development reset entry remains restricted to its designated local test account."
        ),
      ]),
      group("Security", [
        item(
          "Useful diagnostics with less duplicated filtering",
          "Opt-in error diagnostics retain provider status, error causes, canonical request routes and source locations through one reporting boundary per runtime. Raw credentials, prompts, request bodies, SQL values and local variables remain excluded."
        ),
      ]),
    ]
  ),
  release(
    '0.2.93',
    'September 17, 2026',
    ['Desktop', 'Transactions', 'Diagnostics'],
    "Account transaction views and startup fixes",
    "You can now filter the journal and its current- and comparison-period summaries by account, with the selection saved in the page URL. Subscription rows show annual charge counts using your profile timezone, and installment fee adjustments display their payment-period progress. This update also restores startup for affected 0.2.92 workspaces and improves recovery of saved Chat activity after upgrading. Opt-in diagnostics retain the related error, request, run, and account context, with updated privacy information.",
    [
      group('Added', [
        item(
          'Review transactions for one account',
          'Choose an account to filter the journal and both current and comparison-period summaries together. The selection stays in the page URL and can be cleared with the other filters.'
        ),
        item(
          'See this year\'s subscription charges',
          'Subscription transaction rows show the same annual charge count as the subscription preview, using your profile timezone. Counts stay hidden while history is loading or unavailable.'
        ),
      ]),
      group('Fixed', [
        item(
          'Complete the account update and start Vestry',
          'Existing workspaces with previously unclassified accounts can finish the update and open normally. Explicit Non-liquid choices remain unchanged, and the update continues to protect your data with the existing backup and integrity checks.'
        ),
        item(
          'Recover saved Chat progress after upgrading',
          'Previously upgraded workspaces receive the updated recovery checks as well, preserving saved progress and active ownership while removing obsolete checkpoint fields.'
        ),
        item(
          'Follow installment fees through their payment period',
          'Recognized installment fee adjustments display their period fraction and progress indicator alongside other installment entries.'
        ),
      ]),
      group('Security', [
        item(
          'More useful diagnostics when you opt in',
          'Error reports preserve original causes, source context and related request, run and signed-in account identifiers across the app. Credentials and bulk payloads are redacted, and your diagnostics consent is checked before sending. The privacy notice now describes this detail.'
        ),
      ]),
    ]
  ),
  release(
    "0.2.94",
    "September 26, 2026",
    ["Chat", "Accounts", "Imports", "Analysis"],
    "Proposal workbooks and account card faces",
    "Financial proposals can now be reviewed together in a workbook, and accounts can display a chosen card face. CSV resolution uses the imported source evidence, while analysis files and source documents remain available beside the conversation. You can review changes to posted transactions, undo supported actions including category removal, inspect installment deletion, and open accounts from mentions. Account classifications are explicit, and optional charts use answer evidence. This release also improves streamed responses, recurring CSV retries, Goal cash-flow dates, card payments across statement changes, sign-in recovery, idle database connections, and actionable error messages.",
    [
      group("Highlights", [
        item(
          "Review proposals together in one workbook",
          "A Chat reply can collect related financial proposals into one editable workbook. Change supported fields, review the current version, and save before approval or export; partial retries retain rows that were already acknowledged."
        ),
        item(
          "Choose a real card face for each account",
          "Browse the bundled card library, search by card or bank, and filter by region and network. Your selection follows the account across its list, detail, setup and Quick View on this device, with the default appearance available through Reset."
        ),
        item(
          "Resolve CSV questions from the imported evidence",
          "CSV preflight creates reviewable drafts with source identities. Intelligence Resolve chooses within bounded account, duplicate and transfer decisions, keeps unknown outcomes explicit, and leaves final ledger changes under review."
        ),
        item(
          "Continue analysis in a persistent workspace",
          "Chat can work with attached files and session-scoped analysis outputs, run cancellable commands, and return inspectable artifacts. Saved tool outcomes and evidence identities carry through continuation and replay."
        ),
      ]),
      group("Added", [
        item(
          "Review changes to posted transactions",
          "Chat proposals show before-and-after transaction values and bind approval to the reviewed journal revision and FX quote. Stale or unavailable records require renewed review instead of overwriting newer changes."
        ),
        item(
          "Undo a category removal and its budget effects",
          "Supported category removals offer a short-lived Undo action backed by a server receipt. Restoration is atomic and refuses conflicting category, parent or budget changes."
        ),
        item(
          "Open accounts directly from a mention",
          "Account mentions display a small card face inline. Clicking one opens Quick View with a flip from the thumbnail, while account details remain available from the preview."
        ),
        item(
          "Keep source files beside the conversation",
          "Persistent attachments and source tabs open alongside Chat. Proposal workbooks retain pending edits and show lookup failures without discarding the values you entered."
        ),
        item(
          "Review installment deletion before applying it",
          "Deletion previews identify generated transactions affected by a plan. Confirmation checks the reviewed snapshot, preserves the source purchase and voids only entries owned by that installment."
        ),
        item(
          "View or undo supported completed actions",
          "Supported transaction and category results include direct View and Undo actions. Archiving a conversation also offers a short window to view it or restore it, including after the sidebar unmounts."
        ),
        item(
          "Choose explicit account financial classifications",
          "Account setup and editing persist liquidity and debt classifications used by downstream financial analysis. Existing account data is migrated through the same contract."
        ),
        item(
          "Read research insights before entering the workspace",
          "Onboarding finishes with three research insights that you advance yourself, with reference links and an explicit action to enter your workspace."
        ),
        item(
          "Optional charts grounded in answer evidence",
          "Generative UI is available behind a setting that starts off. When enabled, supported pie and Goal line charts bind to answer evidence and retain their context across saved conversations."
        ),
      ]),
      group("Changed", [
        item(
          "Quick bookkeeping uses bounded suggestions",
          "Quick suggestions use configured Jev credentials and model choices, with typed candidate decisions feeding the existing review flow."
        ),
        item(
          "Historical categories keep their original meaning",
          "Posted flows and budgets preserve category ancestry. Referenced categories are archived, active dependencies are checked, and structural changes are reviewed before they affect future allocations."
        ),
        item(
          "Goal observations follow actual cash-flow dates",
          "Goal v4 observations use calendar cash flows while retaining the meaning of incomplete months and historical goal versions."
        ),
        item(
          "One source for financial observations",
          "Ledger, Quant, budget history and financial memory share canonical financial observations. Amounts follow currency precision, and unavailable metrics remain distinct from zero."
        ),
        item(
          "More responsive streamed answers",
          "Answer reveal advances while new deltas arrive, buffered prefixes appear coherently, and offscreen transcript rendering does less work. Thinking and context indicators use a simpler presentation."
        ),
        item(
          "CSV Resolve uses bounded candidate decisions",
          "Intelligence Resolve presents supported row and review choices to Jev through a typed, bounded decision contract. Its accepted selections return to the existing review workspace; model confidence alone does not approve or post an import."
        ),
        item(
          "Import confirmation follows setup typography",
          "Account and category confirmation surfaces use the onboarding typography and spacing, making imported structure easier to review alongside manual setup. This visual alignment does not change when structure or transactions are saved."
        ),
      ]),
      group("Fixed", [
        item(
          "Card payments survive closing and reopening statements",
          "Targeted cash payments keep their statement identity, and only the outstanding balance carries forward. Reopened projections refresh while confirmed history is preserved."
        ),
        item(
          "Retry recurring CSV review changes",
          "Recurring review sends the expected request body and uses the subscription date consistently. Failed edits remain retryable and the displayed state comes from the server."
        ),
        item(
          "Avoid signing out a newly authenticated session",
          "A late unauthorized response from an older request no longer expires a newer session. Admin authorization failures remain separate from ordinary user authentication."
        ),
        item(
          "Recover idle local database connections",
          "Local connection checkout detects dead idle connections before use while retaining explicit configuration overrides."
        ),
        item(
          "Keep floating sidebar controls clickable",
          "Floating sidebar controls remain outside the native window drag regions, with normal dragging restored when the sidebar closes."
        ),
        item(
          "Make errors readable and actionable",
          "Structured validation errors show field paths and messages without input values. Startup and render failures expose diagnostic details with copy and reload actions."
        ),
        item(
          "Preserve provider continuation and shutdown behavior",
          "DeepSeek, GLM and Qwen streaming tool calls use consistent continuation contracts. Closing the desktop app reaps its owned sidecar and analysis process trees."
        ),
        item(
          "Handle absent missions and invalid ranges precisely",
          "Sessions without a mission return an empty lookup. Invalid public date ranges remain distinct from internal repository failures."
        ),
        item(
          "Fit subscription artwork to its visible content",
          "Subscription tiles account for transparent artwork margins while retaining normal rendering when image pixels cannot be read."
        ),
        item(
          "A clearer failed-key verification indicator",
          "The failed provider-key check uses a distinct filled error mark with a contrasting cross. The change makes verification feedback easier to identify while preserving the existing saved key and retry workflow."
        ),
        item(
          "Generated charts run in the packaged desktop app",
          "The chart worker can be bundled into the desktop runtime without the unsupported top-level-await failure. It retains evaluator exchanges, completion and disconnect handling; chart generation still requires the existing opt-in setting."
        ),
      ]),
      group("Security", [
        item(
          "Update a vulnerable identifier dependency",
          "The spreadsheet dependency tree moves Nano ID to a patched compatible version, addressing the non-secure generator negative-length infinite loop."
        ),
      ]),
    ]
  ),
  release(
    "0.2.95",
    "Oct 02, 2026",
    ["Memory", "Chat", "Analysis", "Ledger", "Workspace"],
    "Editable Memory and Chat recovery",
    "You can now inspect and edit a source-linked Memory workspace, organize it in the background, and explore daily Chat suggestions based on your own context. Failed conversations can resume, with analysis commands retaining their evidence and Missions completing with the conversation. Card payments include a review step, balance reconciliation is separate, and transaction rows show installment progress. Category creation, colors, navigation preferences, and reporting-currency display have also been refined. This release improves CSV acceptance, provider usage and failure reporting, shared market requests, desktop recovery, and consent-controlled diagnostics, while preserving financial scope across ledger and Quant reads.",
    [
      group("Highlights", [
        item(
          "Inspect and edit personal memory",
          "Memory is now a collection of private files with source links, an inspectable summary and explicit editing. Dream remains a separate profile, while current financial balances continue to come from the ledger."
        ),
        item(
          "Resume work after a failed turn",
          "Submitted inputs and completed tool steps survive failed or interrupted conversations. Reconnects and retries retain the committed execution boundary rather than silently discarding useful work."
        ),
        item(
          "Review a card payment before recording it",
          "Choose a funding account and payment amount, inspect the server preview, and confirm the payment. Statement dues, credits and account history follow one ledger projection."
        ),
        item(
          "Discover worthwhile questions from your own sources",
          "Chat suggestions use recent conversations, memory and available financial evidence. Everyday-life and professional research remain independent, with selected facts supporting the final question."
        ),
      ]),
      group("Added", [
        item(
          "A source-linked memory workspace",
          "Open memory files, inspect their origins, review the current processing state and maintain explicit notes. The memory view and Dream profile keep their own navigation and purpose."
        ),
        item(
          "Background memory organization",
          "Useful context is extracted and organized through actor-isolated background work. Explicit notes can request organization, completed source work is retained, and interrupted leases can be reclaimed. Source updates, user instructions, and processing status remain distinct; a current account balance is still read from the ledger rather than assumed from an old memory."
        ),
        item(
          "Evidence-bound analysis commands",
          "Analysis commands bind named input files and their source evidence to a persistent sandboxed workspace. Interactive processes, generated calculations, and returned artifacts retain inputs and derivations for inspection. Execution proof and financial-source proof remain distinct, and unsupported derivations are reported rather than replaced by an inferred citation."
        ),
        item(
          "Separate card balance reconciliation",
          "Compare the recorded card balance with the bank balance and review the difference independently of a repayment. A payment no longer silently doubles as a balance correction."
        ),
        item(
          "Explicit installment progress in transactions",
          "Journal rows expose installment identity, payment number and total from source metadata. Editing a description does not erase or invent installment progress."
        ),
        item(
          "Daily personalized Chat suggestions",
          "Suggestion batches follow the profile-local day and the available source context. Everyday-life discovery and professional research are separate inputs, and selected source facts support the final questions. A successful batch stays visible while a refresh is pending or unavailable; using a suggestion starts a prompt, not a financial action."
        ),
        item(
          "Focused category creation and color selection",
          "Create a category through a dedicated dialog and choose its color through the shared picker. Tree editing retains group identity, selection and contextual actions."
        ),
        item(
          "Persistent navigation preferences",
          "Sidebar preferences persist, workspace tabs support switching and closing with coordinated motion, and keyboard interactions follow the same active navigation state. These presentation choices do not alter conversation ownership or ledger records."
        ),
        item(
          "Everyday-life research from explicit context",
          "A Life patterns skill explores activities, occasions, gifts, and experiences using stated interests and supporting records. It distinguishes payments from activities and encounters: a merchant, membership charge, or single purchase does not by itself establish companions, attendance, or a lasting preference."
        ),
      ]),
      group("Changed", [
        item(
          "One quantity and citation presentation",
          "Answers, source details, streaming, and copied text share exact-value formatting and authored quantity identity. Currency, dimension, financial period, and source scope remain part of the evidence; an equal-looking number is not sufficient to bind a fact. Formula provenance survives display formatting and conversation replay."
        ),
        item(
          "History-preserving conversation compaction",
          "Local summaries keep original source history, tool evidence, and structured continuation outside the shortened model context. Follow-up work retains the identity of earlier facts; compaction does not mean saved conversations or source files have been deleted."
        ),
        item(
          "Financial Missions complete with the conversation",
          "Mission progress is reconciled with its owning canonical Chat result, including interruption and failure. A transient answer preview or intermediate step cannot independently mark the Mission complete, and step labels do not grant extra tool permissions."
        ),
        item(
          "Wealth advice begins with your purpose",
          "Financial skills organize recommendations around the user goal and available evidence, keeping assumptions and missing information visible."
        ),
        item(
          "Consistent transaction reporting currency",
          "Primary transaction amounts use the ledger reporting currency. When the original currency differs, its amount is available from the currency marker without crowding the journal row."
        ),
        item(
          "Shared money and selection surfaces",
          "Proposal cards use the shared amount-first formatting and ISO currency precision. Account previews and currency pickers share the same selection surfaces."
        ),
        item(
          "CSV actions follow actionable rows",
          "Bulk progress and unresolved states reflect the rows that can actually be processed. Opening row details does not automatically select the row for a bulk action."
        ),
        item(
          "Clearer workspace headings and account loading",
          "Settings and ledger pages use simpler headings, while account surfaces distinguish loading from a ready empty result."
        ),
      ]),
      group("Fixed", [
        item(
          "Keep CSV acceptance tied to its source snapshot",
          "CSV dates are normalized from source values, including supported source-type aliases, and joint category resolution retains the accepted review snapshot. Imported original and settled money remain distinct; display formatting or a later refresh must not silently change the source record being approved."
        ),
        item(
          "Preserve provider budgets and admission failures",
          "Provider output budgets, structured tool arguments, and the selected model configuration stay explicit across adapters. Invalid model configuration, skill-admission errors, and malformed arguments produce actionable failures rather than silently changing the intended model, permissions, or execution."
        ),
        item(
          "Coalesce desktop backend recovery",
          "Concurrent recovery requests share one backend restart and wait for actual readiness. Failed starts can retry without accepting a foreign listener or spawning duplicate children."
        ),
        item(
          "Correlate consent-controlled diagnostics",
          "Runtime and tool diagnostics retain the correct user, session and call identity under concurrent work. Optional telemetry still follows the saved consent settings and redacts credentials."
        ),
        item(
          "Finish shared market requests after cancellation",
          "A shared market-history producer completes its cache and inflight cleanup even if every waiting caller cancels, preventing finished tasks from remaining stuck."
        ),
        item(
          "Keep cloud parsing independent of the desktop composition root",
          "Requests carrying device context do not load the Chat composition root. Desktop account context is resolved only when that local context is needed."
        ),
        item(
          "Preserve financial scope in ledger and Quant reads",
          "Financial observations retain their account, period, reporting currency and payment-calendar meaning through downstream analysis."
        ),
      ]),
      group("Security", [
        item(
          "Update a vulnerable networking dependency",
          "The spreadsheet dependency tree uses a patched compatible gRPC version, correcting how certificate authorization is reported without changing the spreadsheet workflow."
        ),
      ]),
    ]
  ),


  release(
    '0.2.96',
    'October 6, 2026',
    ['Memory', 'Chat', 'Analysis', 'Ledger', 'Accounts', 'Goals', 'Onboarding'],
    "Memory wiki and account management in Chat",
    "Memory now organizes conversations into editable topics with linked sources, groups, search, dedicated settings, and source tabs. Chat can prepare account changes for review, while setup supports timezones, category previews, custom account artwork, and unfinished account drafts. You can restore archived Goals, undo supported deletions, review recurring plans together, and use a combined payment calendar. Historical statements retain their confirmed facts, with actual cash-payment dates and issuer-provided minimum dues. DeepSeek Flash and Pro are available as model choices. This release also improves financial comparisons, partial analysis results, Goal proposals, account activity, CSV previews and exports, diagnostic delivery, and background recovery when your connection returns.",
    [
      group('Highlights', [
        item(
          "A source-backed knowledge wiki",
          "Organize your conversations into current topics with summaries, linked pages, and original sources. Edit, regroup, or delete a topic; deleted topics stay deleted when Memory is organized again."
        ),
        item(
          "Account changes reviewed in Chat",
          "Ask Vestry to create, edit, or delete an account and review the proposed values before approval. Account forms and Chat share validation, exact amounts, and protections for records with financial history."
        ),
        item(
          "Historical statements and real payment dates",
          "Confirmed and paid credit-card statements retain their historical facts. Cash payments use their actual posting date, while refunds and credits remain separately identifiable."
        ),
      ]),
      group('Added', [
        item(
          "Choose your setup timezone",
          "Set your timezone with the shared map picker during profile setup. The selection is saved to your profile, retained in setup checkpoints, and used when creating accounts."
        ),
        item(
          "Restore archived Goals",
          "Archived Goals show Unarchive goal and can return to the active state. Archiving a funded Goal opens the funding-return review, and archive, unarchive, and failure results provide notification feedback."
        ),
        item(
          "Resume unfinished account setup",
          "Account drafts survive refresh and can be reopened and edited before completion. Completion follows valid account fields, so changing artwork on a complete account does not make it a draft again. Switching or deleting an account preserves the remaining entries and their correct count. Manual setup and CSV initialization share the confirmed account data while keeping the import extraction step recoverable."
        ),
        item(
          "Undo supported deletions",
          "Undo a deleted transaction using its server-issued deletion receipt. Memory topics offer a ten-second Undo that restores the original content, sources, and unchanged incoming links without overwriting later edits. Archived chats and Automations also provide a short recovery window, keeping their authoritative state visible after reconnect."
        ),
        item(
          "A combined payment calendar",
          "Overview brings subscription and installment due dates together, distinguishing account cash payments from charges that first become card debt. Known payments remain visible when another obligation has incomplete dates."
        ),
        item(
          "Review recurring plans as a group",
          "Subscription and installment proposals share a carousel with editable values, status, and consistent approval controls. Related transactions retain useful descriptions without repeating the group memo."
        ),
        item(
          "A focused first welcome",
          "The first welcome introduces Vestry and its privacy notice in two steps, with links to the fuller disclosures before you enter the workspace."
        ),
        item(
          "Memory topics, groups, and dedicated settings",
          "Open Memory from the sidebar, browse topic titles and summaries by group, and maintain the topic body and sources. Organization settings show the actual stage and percentage and report completion."
        ),
        item(
          "Memory sources in workspace tabs",
          "Open a cited Memory topic in its own workspace tab without leaving the answer. Source lists show readable titles, and original conversations remain available for inspection."
        ),
        item(
          "Search your current knowledge",
          "Global search now covers current Memory titles, bodies, and aliases. Results open the topic directly; unavailable Memory is reported explicitly rather than appearing as an empty result."
        ),
        item(
          "Exact cash-flow comparison windows",
          "Compare cash flow over explicit start and end dates, including incomplete months. Confirmed onboarding income and spending estimates remain separate from recorded transactions."
        ),
        item(
          "Custom account artwork",
          "Choose gallery artwork or upload an image for an account card. Preview and list cards retain their proportions, while cancelled or superseded uploads clean up temporary results."
        ),
        item(
          "DeepSeek Flash and Pro choices",
          "Choose the current DeepSeek Flash or Pro profile and reasoning effort in Chat and Automations. Existing preferences migrate to the supported choices, using credentials owned by the signed-in user."
        ),
      ]),
      group('Changed', [
        item(
          "Start with a blank ledger",
          "The first-run flow defaults to manual setup and skips the upload-or-blank selection page. Existing CSV initialization remains available through its import flow."
        ),
        item(
          "A calmer account setup",
          "Setup uses compact dark blue-black primary buttons, clearer spacing, and a quieter profile avatar with an Upload your own action. Provider logos appear above the key fields, and account cards animate when added, removed, or switched without their dashed selection outlines changing the layout."
        ),
        item(
          "Preview category templates before choosing",
          "Hover or focus a template to inspect its category tree before selecting it. The preview retains its vertical transition, while confirming the same template keeps the current tree in place rather than replaying its entrance."
        ),
        item(
          "Clearer Goal proposals in Chat",
          "Goal descriptions use the available card width, long titles truncate, and approval or rejection status appears inside the upper-right corner. Funding accounts use the shared card mention; an unlinked account shows a muted No account placeholder. Increased internal and surrounding spacing separates the content, while redundant status, schedule, and explanatory lines are removed."
        ),
        item(
          "Shared card-payment controls",
          "Card repayment uses the shared date picker with a latest allowed date, account mentions, and consistent amount and completion typography. Funding-account choices include a card thumbnail."
        ),
        item(
          "Explicit diagnostic choices at first welcome",
          "Product analytics and crash reports are selected initially in the privacy notice and can be switched off before continuing. Collection starts only after those choices are saved; previously saved preferences are retained."
        ),
        item(
          "Background work follows your connection",
          "Memory organization and scheduled Automations pause while the account is offline. Reconnection resumes durable jobs and combines missed schedule occurrences without consuming a retry for the time spent disconnected."
        ),
        item(
          "Simpler installment records",
          "Installment plans use accounting flags and journal links to describe existing debt and budget treatment. Retired origin metadata and conversion-context fields no longer appear in creation, approval, or stored plan contracts."
        ),
        item(
          "Suggestions when you request them",
          "Manual transaction entry fetches intelligent suggestions after you ask for them, keeping ordinary editing responsive and preserving the form you have already filled in."
        ),
        item(
          "Analysis with consistent quantities",
          "Named formulas support min, max, and abs, calendar periods, currency rates, and explicit period conversions. Equivalent dimensionless names retain one canonical ratio, while conflicting currency or time declarations are rejected."
        ),
        item(
          "Relevant skills and goal context",
          "Chat discovers available tools and skills individually and reads goal context when the question needs it. Explicit skill requests remain available without a classifier recommendation."
        ),
        item(
          "A clearer Overview",
          "Overview uses a consistent expert cover and avoids repeating the same spending information. Account activity and payment summaries retain their own financial scope."
        ),
        item(
          "Current help and privacy disclosures",
          "The help pages cover setup, ledger work, Chat evidence, Memory, Automations, recovery, and data handling. The in-app privacy notice follows the same descriptions of retention and external requests."
        ),
        item(
          "Memory publication with recovery",
          "Memory reviews candidate topics against their sources before publishing the complete wiki. Publication is atomic, failures roll back, and concurrent or cancelled work retains a recoverable organization lease."
        ),
        item(
          "Independent analysis results survive partial errors",
          "Analysis accepts named variables, Unicode identifiers, and forward references. If one result is invalid, independent valid results remain available with their evidence; errors identify the affected values and dependencies."
        ),
        item(
          "Canonical financial evidence",
          "Displayed quantities, formulas, and source records share one canonical identity. Foreign-exchange precision and historical verification limits remain attached across follow-up questions."
        ),
        item(
          "Consistent action and notification feedback",
          "Buttons retain their action labels while busy, and saves, copies, approvals, archives, and failures use consistent notification icons and presentation. Existing permission and submission behavior remains authoritative."
        ),
        item(
          "Issuer-owned minimum card payments",
          "Account creation, editing, and Chat proposals no longer save account-level automatic-payment or fixed minimum-payment preferences. Minimum due comes from confirmed issuer statements; an unknown minimum is not replaced with the full balance."
        ),
      ]),
      group('Fixed', [
        item(
          "Historical opening balances use their business date",
          "Imported opening balances retain their business date and remain visible in historical account views even when the account was recorded later. Goal-owned funding accounts begin at creation, preserving their separate lifecycle."
        ),
        item(
          "Distinguish cash, debt, and scheduled obligations",
          "Ledger reads distinguish recorded balances, scheduled obligations, actual cash payments, and new credit-card debt. Installment results retain remaining principal, fees, and payment counts; incomplete coverage is identified rather than treated as zero or a complete total."
        ),
        item(
          "Remove the desktop setup reset control",
          "The test-only Reset onboarding action is removed from the desktop workspace, keeping data-clearing controls out of ordinary onboarding navigation."
        ),
        item(
          "Table links no longer blank Chat",
          "Internal citation links are normalized before final publication. Historical unsupported links display their label safely, preserving the rest of the conversation and its valid evidence controls."
        ),
        item(
          "Account-aware reconciliation dates",
          "A balance correction with no explicit date uses the account owner's business date. Unexpected failures show a retryable message while their internal details remain in the service log."
        ),
        item(
          "Stable desktop readiness",
          "The desktop connection checks the required database and runtime resources before attaching, using the existing runtime identity to avoid connecting to an incompatible sidecar."
        ),
        item(
          "Keep source currencies in Quant",
          "Asset breakdowns and account evidence retain their original currency and debt or liquidity classification, allowing reporting totals to be inspected against the underlying accounts."
        ),
        item(
          "Fresh avatars after replacement",
          "Replacing a cloud avatar gives the new image its own cache version so the profile can show the uploaded image immediately."
        ),
        item(
          "Recoverable setup navigation",
          "The setup header can drag the desktop window while its controls remain clickable. The account menu supports logout, and retired restart and registration links are removed."
        ),
        item(
          "Account identity in transaction activity",
          "Account mentions, labels, and recent activity resolve the real account ID and show consistent card digits and date groups, including accounts with matching names."
        ),
        item(
          "Actionable goal validation",
          "Incomplete goals identify the specific name, metric, boundary, observation window, or funding-account error. Correct the highlighted fields before a creation request is sent."
        ),
        item(
          "Statement settlement and reminder boundaries",
          "Future-dated payments and mismatched target statements are rejected. Manual dismissal suppresses reminders without rewriting balances, and repeated payment submissions preserve the same settlement."
        ),
        item(
          "Accurate query filters and totals",
          "Currency exclusions and income, expense, and budget flags now follow the same ledger query contract. Reporting totals distinguish a page of results from the full matching set."
        ),
        item(
          "Table citations with meaningful context",
          "Table evidence retains the row axis, column heading, and surrounding section. Adjacent units are checked consistently, and identifiers without units are not mistaken for financial values."
        ),
        item(
          "Recoverable answer authoring",
          "Answers retain their original prose while evidence is bound for final publication. Invalid bindings receive explicit verification flags, and cancellation, steering, compaction, and replay preserve message and tool identity."
        ),
        item(
          "Conversation title lifecycle",
          "New and resumed conversations use their persisted title context. Failed or cancelled title work keeps the actual failure and releases background tasks."
        ),
        item(
          "Structured suggestions within provider limits",
          "Suggestions use structured criteria over current Memory and ledger facts, with bounded input sizes and fact counts. Cancelled research closes its tasks and tool pool, and provider failures retain useful context."
        ),
        item(
          "CSV preview and export from the workspace",
          "CSV proposals open with their original proposal identity, adapt to the actual sidebar width, and export the proposal data. Empty and cancelled previews remain explicit."
        ),
        item(
          "Opt-in diagnostic delivery and retry",
          "When crash reporting is enabled, diagnostics retain the original exception chain, request and response context, input attachments, and desktop backend logs. Offline delivery can retry later; diagnostic content may include raw headers, bodies, and uploaded data."
        ),
      ]),
      group('Security', [
        item(
          "Update the proxy-address dependency",
          "The dependency tree uses the patched compatible proxy-addr release without changing the application request workflow."
        ),
      ]),
    ],
  ),
  release(
    '0.2.97',
    'October 7, 2026',
    ['Memory', 'Chat', 'Accounts', 'Desktop'],
    "Memory provider settings and desktop business updates",
    "Memory extraction and organization now use the provider credentials configured for your account and show the task's current stage across pages. Compatible business updates can be applied after active work finishes, and full application updates can reuse unchanged download data. Chat preserves images, tool results, and evidence through follow-ups and restored conversations, including evidence in questions and tables. Account views retain complete upcoming-payment schedules and show the account associated with each installment. Background suggestions and recurring work follow account presence, while collapsed activity spacing and Automation skill names have been improved.",
    [
      group('Highlights', [
        item(
          'Memory generation with your configured provider',
          'Automatic extraction and Organize use the same account credentials as Chat. Temporary connection interruptions can recover through the existing retry flow, and a result is published only after the task completes.'
        ),
        item(
          'Signed business updates',
          'After this application upgrade, compatible business-code fixes can be downloaded and applied when current work finishes. Updates verify their signature and compatibility, retain verified code for offline startup, and restore the previous code if startup fails. Runtime dependencies and database changes continue to use full application releases.'
        ),
      ]),
      group('Changed', [
        item(
          'Honest Memory status across pages',
          'Organize shows its actual stage without inventing a percentage. A notification follows the task across pages and reports completion for the current account.'
        ),
        item(
          'Attachments through the complete conversation',
          'Images retain their original content and attachment identity through new messages, history, and inputs added during a running task. Choosing an image preserves your selected model.'
        ),
        item(
          'Evidence in questions and tool results',
          'Question labels, options, descriptions, and tool tables can display supported formatting and open the evidence associated with the message.'
        ),
        item(
          'Complete upcoming payments',
          'The account overview retains the complete upcoming payment schedule. Installment rows show the associated account card alongside their payment and period information.'
        ),
        item(
          'Smaller full-update downloads',
          'Full application updates provide differential download resources so compatible installations can reuse unchanged archive data. Download and restart remain under your control.'
        ),
      ]),
      group('Fixed', [
        item(
          'Background work follows account presence',
          'Suggestions stop when their account goes offline or signs out. Local recurring payments use authenticated accounts and release cancelled work without retaining an old account task.'
        ),
        item(
          'Restored tool results and evidence',
          'Historical tool results migrate to the current replay contract while preserving call identity and order. Tool evidence uses the same transaction as the owning operation.'
        ),
        item(
          'No empty gap after work collapses',
          'Automatically collapsed work releases its reserved space after an answer completes. Manually collapsing work preserves your reading position.'
        ),
        item(
          'Readable automation skill names',
          'The available-skills list uses each skill’s official display name.'
        ),
      ]),
    ],
  ),
  release(
    '0.2.98',
    'October 8, 2026',
    ['Memory', 'Desktop'],
    "Incremental Memory publishing",
    "Reviewed Memory topics now become available while organization continues. Manual organization checks eligible conversations for new or changed sources, skips unchanged successful work, and retains completed topics when another topic needs attention. Pages link back to original conversations and distinguish confirmed facts from proposals, with improved headings, update dates, and related-topic links. Progress includes the current explanation and reports partial results. This release also improves concurrent publication, manual takeover of background work, reset behavior, and handling of older or empty conversation sources.",
    [
      group('Highlights', [
        item(
          'Reviewed topics appear during organization',
          'Each topic becomes available after its source review succeeds. One failed topic no longer cancels other topics, and a partial result reports the work that remains.'
        ),
        item(
          'Organize includes eligible conversation changes',
          'A manual organization checks all conversations that permit learning, extracts changed sources, and skips unchanged successful results. Failed sources can be retried without resetting completed work.'
        ),
      ]),
      group('Changed', [
        item(
          'Knowledge grounded in original conversations',
          'Memory focuses on supported preferences, relationships, decisions, and project context. Original records remain available through citations, while topic text distinguishes confirmed facts from proposals and unresolved choices.'
        ),
        item(
          'Current explanations and truthful outcomes',
          'The organization notification displays the model’s current explanation above its stage, reports partial completion, and retires stale progress when Memory is reset or the backend restarts.'
        ),
        item(
          'Readable topic bodies and available links',
          'Topic pages avoid repeating their title and summary, preserve useful content headings, and display the update date. Related-topic links become interactive when their destination has been published.'
        ),
      ]),
      group('Fixed', [
        item(
          'Published knowledge survives interrupted bookkeeping',
          'Readers use a consistent published revision. Concurrent edits to different topics can coexist, overlapping edits require a fresh review, and deleted knowledge stays protected from stale background updates.'
        ),
        item(
          'Manual and background task ownership',
          'A manual organization takes over from background maintenance without losing its own progress identity. Reset cancels the account’s tasks and clears their obsolete state.'
        ),
        item(
          'Historical and empty conversation sources',
          'Older message formats remain readable as source evidence, media data is omitted from extraction input, and genuinely empty sources finish without an unnecessary provider request.'
        ),
      ]),
    ],
  ),
  release(
    '0.2.99',
    'October 8, 2026',
    ['Memory', 'Goals', 'Chat', 'Desktop'],
    "Memory progress and first-goal setup",
    "Memory now explains what it is doing throughout extraction, organization, and source review, using your language and retaining the last useful explanation between stages. The final Getting Started step opens a conversation to define your first financial Goal and prepare a proposal for review. Initial financial advice uses the income, expenses, and surplus confirmed during setup alongside current balances and obligations. Desktop upgrades also retain the legacy resources needed to back up and restore older Memory databases.",
    [
      group('Highlights', [
        item(
          'Continuous Memory explanations',
          'The organization notification shows a short explanation in your language during extraction, organization, and source review. It keeps the last useful explanation while the next one is being prepared, and longer text can be read on hover.'
        ),
        item(
          'Create your first goal',
          'The last Getting Started step opens a fresh conversation to clarify your financial goal, assess a realistic plan, and prepare a proposal for your approval. Its preview and icon now match the goal-creation journey.'
        ),
      ]),
      group('Changed', [
        item(
          'Financial advice starts with your confirmed context',
          'First financial analyses use the income, expenses, and surplus you confirmed during setup alongside current balances and known obligations. Missing transaction history no longer substitutes empty historical averages for that planning baseline.'
        ),
      ]),
      group('Fixed', [
        item(
          'Backup and restore for older Memory databases',
          'Desktop upgrades retain the legacy database extension resources required to create a pre-migration backup and restore it when needed, while the current Memory system continues to use its existing storage.'
        ),
      ]),
    ],
  ),
  release(
    '0.3.0',
    'October 10, 2026',
    ['Appearance', 'Chat', 'Memory', 'Accounts', 'Ledger', 'Desktop'],
    'Appearance settings and batch bookkeeping',
    'Vestry now offers light, dark, and system appearance across the desktop workspace, with new account artwork and clearer account references in Chat. You can prepare categories and budget tags for batches of transactions, change categories in bulk, and review credit-card statement controls before applying them. Saved conversations load more efficiently, and a conversation rail helps you revisit earlier questions and answers. Memory pages support richer formatting, while organization preserves original sources and reports the current stage. This release also improves CSV import recovery, budget comparisons, reporting currencies, historical exchange rates, and credit-card balances and payments. Feedback can recover from offline delivery, and desktop updates recover interrupted business-package downloads while keeping your selected application update channel.',
    [
      group('Highlights', [
        item(
          'Light, dark, and system appearance',
          'Choose the appearance of your desktop workspace or let it follow the system. Settings, financial pages, Chat, menus, and dialogs use the selected appearance, while account artwork retains its original colors.'
        ),
        item(
          'Review transaction batches together',
          'Chat can suggest categories and budget tags for multiple transactions, using the same transaction details as CSV imports. Review and edit the proposed values before approving the batch, and retain completed classification when an import resumes.'
        ),
        item(
          'Manage statement state from Chat',
          'Prepare proposals to close or reopen a credit-card statement, or pause and resume its carry-forward plan. Each proposal shows the affected account, statement, and current state before you approve the change.'
        ),
        item(
          'Find your place in long conversations',
          'Saved conversations restore with less repeated work. The conversation rail lets you preview earlier questions and published answers, then jump to the turn you want to revisit without searching through the entire transcript.'
        ),
        item(
          'Richer Memory pages and clearer organization',
          'Memory pages display tables, code, and mathematical formulas alongside ordinary text. Organization distinguishes waiting from active work, protects original source records, and keeps reviewed topics available as the remaining work continues.'
        ),
      ]),
      group('Added', [
        item(
          'Desktop appearance settings',
          'Desktop settings include light, dark, and system appearance. Your choice is saved and applied across the workspace, including native menus and dialogs.'
        ),
        item(
          'New account card designs',
          'Choose Cotton, Umber, or Facets artwork for a Vestry account, or use the new WeChat Pay, Alipay, and Huabei designs. The same artwork appears when creating, editing, selecting, and opening an account.'
        ),
        item(
          'Categories and budget tags for transaction batches',
          'Ask Chat to prepare categories and budget tags for a group of transactions. Suggestions remain attached to their original rows and can be edited before the transactions are approved.'
        ),
        item(
          'Bulk category changes and parent-category entries',
          'Change categories for multiple transactions in one proposal and record a transaction directly under a parent category. Category identity follows the selected hierarchy, including leaf categories with matching names under different parents.'
        ),
        item(
          'Credit-card closing and carry-forward proposals',
          'Chat can prepare statement closing, reopening, and carry-forward controls for review. The proposal displays the current statement state and requires approval before applying the requested change.'
        ),
        item(
          'Read public web-page content',
          'Chat can read the body of a public web page alongside search results. The page title and URL remain attached to the content so the answer can cite the original source.'
        ),
        item(
          'Turn navigation and answer previews',
          'Use the conversation rail to preview questions and completed answers, click a turn to revisit it, or drag through a longer conversation. The rail adapts to the available window width.'
        ),
      ]),
      group('Changed', [
        item(
          'Account identity across financial actions',
          'Goals, subscriptions, repayments, and bookkeeping use consistent account choices and identity. Chat account references use smaller card thumbnails, account labels, and the same last-four-digit presentation as transaction views.'
        ),
        item(
          'Large CSV proposals retain editing context',
          'Large transaction tables scroll and edit more smoothly. Saving preserves the selected cells, editing context, and undo history, while completed classification can be reused when an import continues.'
        ),
        item(
          'Optional budget tags in Chat proposals',
          'Transaction proposals in Chat can be reviewed and approved without a budget tag. When a tag is supplied, it remains part of the proposed transaction and its budget scope.'
        ),
        item(
          'Attachment controls and file dropping',
          'Attachment removal controls appear on hover or keyboard focus. The file-drop overlay gives the file illustration, action label, and supporting text more balanced spacing while retaining the current conversation draft.'
        ),
        item(
          'Formatted answers and inspectable sources',
          'Chat answers support aligned tables, task lists, and mathematical formulas. Account references take less space, and figures remain connected to the facts and sources available for inspection.'
        ),
        item(
          'Memory reading and task progress',
          'Memory pages preserve Markdown tables, code blocks, and mathematical formulas. Organization reports waiting and active stages separately, and the sidebar no longer repeats the page update date.'
        ),
        item(
          'More efficient conversation restoration',
          'Saved conversations restore earlier messages, tool results, and approvals with less repeated work. Streaming updates and restored snapshots preserve message order and the current conversation.'
        ),
        item(
          'Budget comparisons and currency reporting',
          'Budget comparisons use an explicit reporting currency, and historical totals use the relevant exchange rates. Switching reporting currency refreshes the displayed values across the affected financial views.'
        ),
        item(
          'Suggestions based on current financial context',
          'Suggested questions use transaction, installment, and goal-planning facts from your workspace. Daily generation limits persist across restarts, reducing repeated background requests while cached suggestions remain available.'
        ),
        item(
          'Feedback with account-scoped delivery',
          'User feedback follows one delivery path and can retry after a connection interruption. Queued feedback stays with its account, and conversation diagnostics are included only when the corresponding consent is enabled.'
        ),
      ]),
      group('Fixed', [
        item(
          'Independent category approvals',
          'Approving a category change no longer alters sibling category proposals. Transaction approvals can record confirmed original-currency amounts when a reporting exchange rate is temporarily unavailable.'
        ),
        item(
          'Completed imports stay completed',
          'Chat reuses the result of an import that has already completed instead of processing it again. CSV saves retain their selection and proposal identity when the conversation resumes.'
        ),
        item(
          'Pending approvals survive waiting and reconnects',
          'A proposal no longer expires simply because it is awaiting your decision. Restored proposal cards read the current approval state, while version conflicts and non-actionable proposals still require a fresh review.'
        ),
        item(
          'Backdated transactions after zero-balance snapshots',
          'Transactions entered later with an earlier business date remain included in account balances, including periods following a zero-balance snapshot. Reports no longer retain stale amounts after a reporting-currency change.'
        ),
        item(
          'Statement balances and historical payments',
          'Credit-card statements account for refunds, overpayments, signed balances, and changes to the statement cycle. Historical payments retain their statement attribution, and closed statements no longer appear as repayment candidates.'
        ),
        item(
          'Cash repayments exclude refunds and adjustments',
          'Refunds and balance adjustments no longer count as cash paid toward a credit card. Repayment amounts reflect the actual cash movement recorded in the ledger.'
        ),
        item(
          'Memory organization uses the intended workspace',
          'Organization resolves its working directory correctly and avoids false source-protection errors. Original source and control files remain read-only, while reviewed knowledge and temporary output use their permitted locations.'
        ),
        item(
          'History failures have an actionable outcome',
          'If a saved conversation cannot connect, loading ends with a retry action. Reconnection preserves its delay until the conversation is available, preventing permanent errors from keeping the page in a loading loop.'
        ),
        item(
          'Verification messages stay out of answers',
          'Internal validation text no longer appears in the user-facing response. Dates and filenames are not mistaken for unsupported financial figures, while numeric claims retain their source checks.'
        ),
        item(
          'Interrupted model output preserves tool state',
          'Provider responses recover from truncated output without publishing an incomplete answer or blindly repeating a tool action that may already have run. Pending tool calls retain their identity until the response is complete.'
        ),
        item(
          'Automation instructions finish before saving',
          'Instruction generation detects truncated output and retains the complete rewritten result. A failed generation keeps the existing instructions instead of saving an unfinished replacement.'
        ),
        item(
          'Empty suggestion results clear old prompts',
          'When no current suggestions are available, outdated prompts are removed. Restarting, consuming a suggestion, or re-enabling suggestions does not bypass the daily generation limit.'
        ),
        item(
          'Update downloads recover on the selected channel',
          'Business-package downloads can retry a temporary interruption while reading the response body. Full application updates keep the selected beta or stable channel when a request fails, preserving the original error and the current working version.'
        ),
        item(
          'Visible transaction labels in dark appearance',
          'Transaction-type and category pills retain visible outlines in dark appearance. Their account references use the same compact identity presentation as the rest of the transaction view.'
        ),
        item(
          'Stable subscription calendar icons',
          'Subscription icons keep their position during calendar animation instead of jumping as the surrounding view updates.'
        ),
        item(
          'Offline feedback survives application upgrades',
          'Feedback queued by an earlier installation remains available for delivery after an upgrade. Its original account and diagnostic consent continue to govern what is sent.'
        ),
      ]),
    ],
  ),
  release(
    '0.3.1',
    'October 12, 2026',
    ['Settings', 'Memory', 'AI usage'],
    'Memory history and usage details',
    'Personalize chat models and suggestions, inspect Memory organization history, and review AI usage by conversation run. This update also brings consistent tables and more reliable financial figures.',
    [
      group('Added', [
        item('Chat preferences', 'Choose your default model, control which models appear in chat, and adjust or manually refresh suggested prompts.'),
        item('Memory history', 'Inspect file changes from each organization run. History stays visible while the model reports its current progress.'),
        item("What’s new", 'Read the latest three releases from the Help menu. Saved updates remain available offline and refresh when connectivity returns.'),
      ]),
      group('Changed', [
        item('Settings and appearance', 'Search settings, review your bookkeeping activity, and adjust theme hue, saturation, and brightness independently. Open settings with the keyboard shortcut.'),
        item('AI usage', 'Related requests are grouped by run with expandable details. Date filters, local-day totals, historical pricing, and reporting currency follow the same rules.'),
        item('Consistent tables', 'Cash-flow tables use sticky section headers; tables and settings share inset separators. Dark-mode dialogs use neutral shadows.'),
      ]),
      group('Fixed', [
        item('Financial figures', 'Currency rounding, date ranges, and average counts stay consistent across calculations, streamed answers, and restored conversations.'),
        item('Handled credit-card statements', 'Statements already marked as handled retain their accounting status across payment controls and confirmations.'),
      ]),
    ],
  ),
  release(
    '0.3.2',
    'October 15, 2026',
    ['Vestry Intelligence', 'Accounts', 'Notifications', 'Memory', 'Desktop'],
    'Approval modes and saved analysis files',
    'Choose how Vestry applies financial changes: review each proposal, delegate approval, or use Unlimited Beta for direct execution. Analysis files stay with their conversation, final answers retain their evidence when reopened, and Memory organization can recover from saved progress. Account history and spending forecasts, a notification inbox, clearer usage, and improvements across chat, spreadsheets, and desktop recovery complete this release.',
    [
      group('Highlights', [
        item(
          'Choose how AI makes changes',
          'Ask for approval keeps you in charge of each proposal. Approve for me shows proposed changes and approves them automatically. Unlimited Beta lets Chat apply database changes directly, without preview cards.'
        ),
        item(
          'Return to the work behind an answer',
          'Published analysis files remain available with their conversation after temporary workspace cleanup. Final answers, cited sources, and formatted values follow the same publication and restoration path.'
        ),
        item(
          'Understand accounts and follow financial activity',
          'Inspect account balance history and monthly spending estimates, then follow subscriptions, installments, Automations, Memory, budgets, and usage activity from one notification inbox.'
        ),
        item(
          'Memory that can continue interrupted work',
          'Organization jobs save compatible recovery checkpoints and cumulative budgets. Reviewed topic revisions remain available even when a later topic cannot finish.'
        ),
      ]),
      group('Added', [
        item(
          'Account balance history',
          'Overview shows the last available balance in the selected period, the change across covered history, and account details. Historical Data lists transactions for the selected date range in reverse date order.'
        ),
        item(
          'Monthly spending forecasts',
          'Compare the previous five months, the current month, and the next five months. Estimates use the average of covered, completed historical months; credit-card spending uses the associated statement charges. Missing coverage or required statement records remains unavailable rather than becoming zero.'
        ),
        item(
          'Reviewable account-history repair',
          'Diagnose ledger history and prepare supported repairs for review. Dated balance evidence can supply a historical baseline without assigning every imported balance to its import date.'
        ),
        item(
          'A notification inbox',
          'Filter activity from subscriptions, installments, Automations, Memory, budgets, and usage thresholds. Notifications and their handling state are saved for the account, with repeated delivery of the same activity deduplicated.'
        ),
        item(
          'Read, favorite, delete, or remind later',
          'Mark individual notifications read or unread, mark the currently loaded notifications read together, save favorites, or delete items. Snooze with a quick time, typed time, or custom date and time; supported recurring reminders also offer the next cycle. A scheduled reminder can be cancelled.'
        ),
        item(
          'Subscription and installment notification details',
          'Open the related recurring activity and inspect the saved payment information available for it. Subscription details include renewal dates, payment accounts, amounts, and payment history; pausing a subscription offers an undo action.'
        ),
        item(
          'Memory and Automation notification details',
          'Inspect Memory topic changes and the saved result of an Automation run, including its trigger, duration, and errors where recorded. Copy a notification link, title, or body, or open its linked page in another tab or window.'
        ),
        item(
          'Analysis files saved with the conversation',
          'Published analysis files survive temporary workspace cleanup and can be browsed or downloaded when you reopen their conversation. Their lifetime follows the conversation, including its deletion; they are separate from cited web, Memory, and session sources.'
        ),
        item(
          'Ask for approval and Approve for me',
          'Choose explicit review of ledger proposals or automatic approval with the proposed changes still visible. Failed automatic approvals retain their explanation. The preference is saved for your account and applies to new proposals.'
        ),
        item(
          'Unlimited execution in Chat',
          'Unlimited Beta authorizes direct database changes in Chat without proposal preview cards. Execution results remain recorded and affected financial views refresh, including changes completed before a later step fails or stops. Stopping a run does not undo changes already applied.'
        ),
        item(
          'Backup stage notifications',
          'Encrypted backup export and restore report their current stage. Reloading the interface reconnects to an active operation or its unacknowledged result. Completion and errors appear as temporary notifications; cancellation dismisses progress. Restore retains its data-replacement confirmation.'
        ),
        item(
          'Life-cycle consumption analysis',
          'A new financial skill and reference material support analysis of income, wealth, consumption over time, liquidity constraints, and uncertainty. The method works within Chat and keeps its assumptions and evidence requirements explicit.'
        ),
      ]),
      group('Changed', [
        item(
          'Recoverable Memory jobs and budgets',
          'Interrupted organization can continue from a valid, compatible checkpoint. Request and cost budgets accumulate across retries and recovery, so restarting work does not reset its allowance.'
        ),
        item(
          'Reviewed Memory revisions',
          'Topic changes publish after review, and history reads the corresponding revision. A later failure preserves topics already published successfully while leaving unreviewed changes unpublished.'
        ),
        item(
          'Memory diffs retain their place',
          'Diff views wait for content and highlighting to be ready before display, reuse shared processing, and retain expanded items as results update.'
        ),
        item(
          'Configured account allowance',
          'Account menus and usage views read the monthly token allowance configured by the service. Monthly boundaries and daily activity follow the account timezone.'
        ),
        item(
          'Recorded conversation usage',
          'After a run finishes, its conversation can load recorded token consumption without loading a full usage report. Loading, retry, and missing-data states remain distinct; unavailable usage is not presented as zero.'
        ),
        item(
          'Plan and usage context',
          'Review monthly records, model distribution, daily usage, and usage estimates. Plan names and prices remain a Beta preview. On-Demand Usage and Spend Limit are local account preferences and do not enable billing or enforce a provider spending cap.'
        ),
        item(
          'Long conversations and inactive workspaces',
          'Chat reuses stable message views, retains active content and pending approvals, and reduces updates in hidden workspaces. These changes reduce repeated rendering while keeping the current conversation state available.'
        ),
        item(
          'Session lists and restored tabs',
          'Active sessions, archives, and message previews share more consistent identity handling. Restored workspace tabs retain the intended conversation, and sidebar titles and menus handle long names more consistently.'
        ),
        item(
          'Separate files and sources panels',
          'Analysis files and cited sources have distinct views and independently saved panel widths. Source navigation keeps the relevant conversation and reference identity.'
        ),
        item(
          'CSV parsing and spreadsheet drawing',
          'CSV parsing and supported read-only workbook drawing use workers. Editing, selection, formulas, and commands retain their existing workbook ownership. Hidden tables pause extra drawing, and stale frames are discarded after data, sheet, theme, or size changes.'
        ),
        item(
          'Literal CSV contents and cancellation',
          'CSV cells retain their original text rather than being silently reinterpreted. Cancelling parsing stops its worker, and loading failures and workspace switches keep their own handling.'
        ),
        item(
          'Command menus and composer controls',
          'Command menus share sizing, scrolling, keyboard selection, and focus behavior. Model and reasoning shortcuts, account mentions, attachment icons, and account last-four-digit labels receive corresponding refinements.'
        ),
        item(
          'Filters and date selection',
          'Multi-select filters, category selection, and operator menus preserve the intended selection. Date ranges handle initial positioning and subsequent changes more consistently.'
        ),
        item(
          'Tooltips and interface surfaces',
          'Tooltips share hover delays, consecutive switching, Escape dismissal, and behavior after clicks or focus loss. Dark surfaces, dialogs, and feedback controls use more consistent neutral backgrounds and text.'
        ),
        item(
          'Complete financial reads',
          'Complete transaction queries retain the requested scope and include the account, category, status, and billing-period context of subscriptions and installments. Repeated complete reads can reuse their results without dropping evidence references.'
        ),
        item(
          'Account search and market requests',
          'Account search loads balances for matching accounts instead of unrelated accounts. Blocking market-quote requests are isolated from other analysis work.'
        ),
        item(
          'Financial methods with fewer fixed templates',
          'Skills retain domain methods, factual sources, assumptions, and applicability conditions while removing repeated instructions and rigid report templates. The analysis can follow the question without requiring the same report shape each time.'
        ),
        item(
          'Product guides and privacy explanations',
          'Updated guides cover General, Profile, data controls, model preferences, suggestions, Memory, usage, Help, and sources. General and Plan & usage documentation distinguishes reporting currency, actual usage, configured allowances, and preview pricing; navigation, privacy, and troubleshooting explanations are also updated.'
        ),
      ]),
      group('Fixed', [
        item(
          'One final answer in live and restored chat',
          'Final answers complete evidence checks before publication and restore through the same canonical path. Reopening a conversation retains that result instead of constructing a different final answer.'
        ),
        item(
          'Restored sources, values, and copied answers',
          'Saved conversations preserve source identity, complete formatted-value markers, and copyable answer content that could previously be lost during restoration.'
        ),
        item(
          'Evidence attached to the intended claim',
          'Checks preserve the correspondence between amounts, dates, literal text, record identity, table references, and formula inputs. This addresses misplaced references even when a displayed number itself looks correct.'
        ),
        item(
          'Typed transaction fields',
          'Transaction queries and subsequent processing retain field names and the meaning of dates and other typed values, along with their account and recurring-record context.'
        ),
        item(
          'Publication dates and source excerpts',
          'Web sources expose publication dates when confirmed by their metadata and excerpts when available. Fetch time is not substituted for a missing publication date.'
        ),
        item(
          'Cancellation, failures, and pending approvals',
          'Cancelled or failed runs withdraw temporary answer previews. Conversation restoration retains pending approval state and avoids publishing the final answer twice.'
        ),
        item(
          'Credit-card statement attribution',
          'Balance adjustments settle only explicitly associated credit-card statements instead of also handling unrelated statements.'
        ),
        item(
          'Mixed proposal decisions',
          'Proposal cards retain each item’s actual outcome when some changes are approved and others rejected. The display follows the server-owned proposal group.'
        ),
        item(
          'Precise amounts and reconciliation details',
          'Amounts returned as exact decimal strings display correctly. Reconciliation cards and expanded account details preserve their intended values and interactions.'
        ),
        item(
          'Suggestions follow input intent',
          'Automatic composer focus no longer opens suggestions on its own. Pointer interaction, typing, Chinese input composition, and paste can reveal them; leaving the composer hides the list while retaining a selected prompt.'
        ),
        item(
          'Suggestion research retries',
          'Temporary network or model-service failures receive bounded retries. Inputs that exceed the available budget stop ineffective retries, while previously cached suggestions remain available.'
        ),
        item(
          'DeepSeek streaming and output limits',
          'Temporary response phases and streamed content retain their intended meaning. Reaching the output budget preserves the actual stop reason instead of causing ineffective repeated requests.'
        ),
        item(
          'Continuing an approved tool operation',
          'Permission resumes validate the capability being continued, fixing supported operations that could not proceed after approval.'
        ),
        item(
          'Chart ranges, axes, and reveal transitions',
          'Changing a chart range keeps its data and axes synchronized with the reveal transition. Hidden or zero-sized charts retain their last valid measurement for redisplay, addressing empty frames and incorrect ranges.'
        ),
        item(
          'Desktop renderer and backend recovery',
          'Trusted application pages can reload after renderer loss without unexpectedly reloading during application exit. Backend recovery refreshes related data, and application links reuse an existing window where appropriate.'
        ),
      ]),
      group('Security', [
        item(
          'Category and ledger ownership checks',
          'Budget changes validate active categories, and installment confirmation validates the owning ledger before modifying records.'
        ),
        item(
          'Bounded diagnostics and attachments',
          'Error diagnostics limit object traversal and attachment size before encoding, including large objects and circular references.'
        ),
      ]),
    ]
  ),
  release(
    '0.3.3',
    'October 17, 2026',
    ['Credit cards', 'Accounts', 'Budgeting', 'Chat'],
    'Redesigned credit-card payments',
    'The redesigned credit-card repayment view puts the amount due, minimum payment and due date together before you record a payment. Favorite accounts stay within reach in the sidebar, with recent activity and repayment progress on hover. This release also expands category budget forecasts, improves account history and preserves more of your work as you move between pages and conversations.',
    [
      group('Highlights', [
        item(
          'Redesigned credit-card payments',
          'Open Make a payment from an eligible issued statement to review the remaining balance, unpaid minimum and due date. Continue to choose a funding account, payment amount and date, or return to the overview before recording the payment.'
        ),
        item(
          'Favorite accounts with activity previews',
          'Keep favorite accounts in the sidebar and hover to inspect account information, recent transactions and credit-card repayment progress. Open the account from the same entry to continue into its full details.'
        ),
        item(
          'Category spending forecasts',
          'The category budget view now brings actual spending, committed payments, variable-spending estimates and the expected budget exhaustion date together. Daily activity, subcategory spending and historical statistics provide the detail behind the forecast.'
        ),
      ]),
      group('Changed', [
        item(
          'Statement activity and editable cycle dates',
          'Credit-card details show statement amounts, spending and repayments across the billing cycle and payment window. You can edit the concrete closing and due dates for the statement; conflicting changes are detected before they overwrite newer settings.'
        ),
        item(
          'Full account details from more places',
          'Account cards, account mentions in Chat and completed proposal results now open the full account detail view. Flip the account card to edit its properties, including supported card identity fields. Archived accounts keep their history available and can be restored.'
        ),
        item(
          'Balances beside account transactions',
          'Historical Data in account details now includes the account-currency balance after each covered transaction. Date filtering applies to both the result count and paginated rows. When historical balance coverage is unavailable, the interface does not present a fabricated balance.'
        ),
        item(
          'A twelve-month budget spending view',
          'Budget spending history now combines six previous months, the selected month and five following months. Actual spending, the selected month’s forecast and estimates based on historical averages remain distinguishable.'
        ),
        item(
          'Daily activity and subcategory detail',
          'The category budget view brings daily spending previews, subcategory contributions and period transactions alongside the forecast. These existing inspection workflows stay scoped to the selected category and period, with access to allocation editing.'
        ),
        item(
          'Historical spending statistics in context',
          'Review the saved budget plan’s monthly average, spending variation, P75, P90 and P95 estimates alongside category detail. Covered months with no spending remain part of the historical context instead of being silently discarded.'
        ),
        item(
          'Budget previews from Overview',
          'The monthly budget hover preview brings spending progress, the month-end estimate and remaining budget context into Overview. Missing forecast evidence and overspending have distinct states.'
        ),
        item(
          'Navigation that preserves your work',
          'Returning to a workspace preserves its filters, scroll position and supported drafts. Account favorites and settings return destinations remain available across navigation, while preparing destination data reduces repeated loading.'
        ),
        item(
          'Pinned conversation ordering',
          'Drag a pinned conversation to place it before or after another pinned conversation. Keyboard users can use Alt with the Up or Down arrow. Cancelling a drag leaves the saved order unchanged, and filtered-out conversations retain their relative order.'
        ),
        item(
          'Conversation previews',
          'Hover over a conversation to inspect its preview before opening it. Previews are dismissed while reordering, renaming or interacting with a conversation menu so they do not compete with the active action.'
        ),
        item(
          'Message timestamps',
          'Chat messages now provide timestamps in your selected time zone, including restored conversations and completed streamed messages. Recent messages use today, yesterday or weekday context, while older messages include a date.'
        ),
        item(
          'Clearer send and stop states',
          'The composer distinguishes sending, attachment uploads, queued messages, steering an active response and stopping. Attachment and drag-in transitions continue to respect reduced-motion preferences.'
        ),
        item(
          'Context usage reminders',
          'The context indicator now turns red when usage exceeds 80%, making it easier to notice when a conversation is approaching its context limit.'
        ),
        item(
          'Default model and reasoning settings',
          'Model settings now focus on the default model for new conversations and its reasoning effort. The duplicate model-enablement list, search controls and add-model dialog have been removed from this settings surface.'
        ),
        item(
          'Response feedback',
          'Thumbs-up and thumbs-down choices are saved immediately. The issue-reporting dialog follows the feedback interaction without opening unexpectedly after you switch conversations.'
        ),
        item(
          'Feedback reports with diagnostics',
          'The feedback window uses a simpler category and problem selection flow and includes diagnostic information with submissions.'
        ),
        item(
          'Money, date and currency fields',
          'Money inputs keep partially typed decimal values while adding digit grouping, including during CSV review. Date and currency pickers support field-level triggers, with more consistent buttons, menus, table separators and scroll fades.'
        ),
        item(
          'Updated Docs and Learn',
          'Documentation now covers account and credit-card workflows, budget forecasting, financial analysis, evidence, Memory and workspace controls with expanded examples and navigation.'
        ),
      ]),
      group('Fixed', [
        item(
          'Repayments stay tied to the issued statement',
          'Payment entry is limited to the current issued statement. A future or still-open billing cycle remains available to inspect without becoming a repayment target, and a passed due date does not silently switch the bill being paid.'
        ),
        item(
          'Partial, cross-currency and retried repayments',
          'After a partial payment, the minimum-payment choice reflects only the unpaid portion. Cross-currency payments preserve the actual sent and received amounts. Repeated clicks and retries reuse the payment identity to avoid recording the same repayment twice, and rejected amounts remain editable.'
        ),
        item(
          'Drafts when leaving Chat',
          'Switching conversations or navigating away from Chat saves pending draft changes. The clipboard fallback restores the input’s focus and selection after copying.'
        ),
        item(
          'Accidental sidebar resizing',
          'Resizing starts only after deliberate pointer movement. Cancelling the gesture restores the starting width rather than committing a partially completed resize.'
        ),
        item(
          'Unread notification counts',
          'Read, unread, snooze and delete actions now reconcile the sidebar count with the acknowledged result. Failed actions keep their unread state instead of making the badge suggest that the change succeeded.'
        ),
        item(
          'Opening Memory updates',
          'Memory notification navigation now resolves the corresponding published revision, keeping the opened update aligned with the notification.'
        ),
        item(
          'Analysis results and their evidence',
          'Large analysis outputs remain available in complete source snapshots while the content passed back to the model stays bounded. Stored evidence retains its original text and identity, and only temporary storage failures are retried.'
        ),
        item(
          'Failed commands in analysis',
          'A failure earlier in a shell pipeline is now reported as a failure even when a later command exits successfully, so the analysis does not treat an incomplete operation as completed.'
        ),
        item(
          'Long-conversation recovery',
          'DeepSeek context-limit errors enter the conversation-compaction recovery path. Evidence retained for the continued conversation follows the references in its replacement history.'
        ),
        item(
          'Continuing interrupted Memory work',
          'Memory jobs that reach their execution budget now stop explicitly. Choosing to continue grants a fresh allowance instead of repeatedly retrying with the exhausted budget.'
        ),
        item(
          'Unlimited mode instructions',
          'Unlimited mode now retains the shared financial instructions and skill-loading guidance while applying its direct-execution permissions. This improves continuity between approval modes; tool use itself was already available in Unlimited.'
        ),
        item(
          'Exact reconciliation amounts',
          'Reconciliation results preserve exact decimal amounts when returned to the interface, avoiding a loss of precision during response formatting.'
        ),
        item(
          'Desktop startup failure details',
          'Backend startup failures now retain recent process output for diagnosis. Startup waits that time out are cleaned up so they do not interfere with a later recovery attempt.'
        ),
      ]),
    ]
  ),
  release(
    '0.3.31',
    'October 17, 2026',
    ['Credit cards', 'Budgeting', 'Subscriptions'],
    'Credit-card statement fixes',
    'Payments now stay on the chart for the statement they repay, even when billing cycles and payment windows overlap. Turning off balance carry-forward also updates later statements and repayment calculations consistently. This release includes chart refinements and a fix for invalid subscription icon links.',
    [
      group('Fixed', [
        item(
          'Repayments appearing in the next billing cycle',
          'A payment linked to one statement now appears only on that statement’s payment chart. Paying last month’s bill during the new billing cycle no longer inflates the new statement’s payment total or repayment percentage.'
        ),
        item(
          'Later statements after disabling carry-forward',
          'Turning off carry-forward now updates subsequent derived statements, their repayment amounts and daily balance curves together. Excluded prior debt stays separate from the new bill instead of remaining in some statement calculations.'
        ),
        item(
          'Payments toward excluded prior debt',
          'A payment used to settle excluded debt no longer reduces a later statement a second time. The correction keeps statement planning aligned without rewriting already posted account balances.'
        ),
        item(
          'Statement breakdowns and Chat answers',
          'Statement details and the statement information available to Chat now carry the same excluded-debt context as repayment calculations, so explanations follow the corrected statement balance.'
        ),
        item(
          'Invalid subscription icon links',
          'Malformed icon source links now fall back to a letter icon without interrupting subscription setup.'
        ),
      ]),
      group('Changed', [
        item(
          'Budget and statement chart readability',
          'Refined light-theme chart colors, payment-window shading and legend alignment to make spending, repayments and statement reference amounts easier to distinguish.'
        ),
      ]),
    ]
  ),
  release(
    '0.3.32',
    'October 17, 2026',
    ['Notifications', 'Memory', 'Budgeting', 'Accounts'],
    'Budget and payment details in Inbox',
    'Budget alerts, installment payments and usage notifications now open into detailed views inside Inbox. Memory updates show changes in formatted text with sources from the published revision. Budget forecasts and health indicators are also aligned across the budget workspace, Overview and Chat, including upcoming payments, refunds and months with no spending.',
    [
      group('Highlights', [
        item(
          'Explore a budget alert without leaving Inbox',
          'Open a budget alert to inspect the relevant month and its total, category or business-tag budget. Category details bring the forecast, spending progress, daily activity, subcategories, period transactions and historical statistics into the notification view.'
        ),
        item(
          'Installment payment details and timeline',
          'Installment notifications now show the posted principal and fees for the selected payment period, alongside repayment progress, remaining amounts and the plan timeline. Account and category details help you identify the payment without leaving Inbox.'
        ),
        item(
          'Read Memory changes with their sources',
          'Memory updates now show additions and removals within formatted prose, including headings, lists and tables. Navigate changed topics and inspect references from the revision that produced the notification.'
        ),
      ]),
      group('Changed', [
        item(
          'Usage details for the alert month',
          'Usage notifications now open the same plan-usage card used in settings, with model usage, daily activity, costs and access to request details. The view follows the month recorded in the alert rather than automatically showing the current month.'
        ),
        item(
          'Memory diff controls',
          'Expand or collapse the full text diff and choose whether long lines wrap. The formatted preview and raw diff remain available together for close review.'
        ),
        item(
          'Memory source previews',
          'Open a citation to read its saved excerpt and source context, with a link to the source conversation where available. The sidebar’s reference group can be collapsed without fetching every source.'
        ),
        item(
          'Consistent Memory document formatting',
          'Memory content and Chat answers now share Markdown rendering for headings, lists, tables, code and math. Revision previews preserve the distinction between removed text and added text.'
        ),
        item(
          'Resizable notification list',
          'Drag the divider to adjust the Inbox list width while preserving space for the selected notification’s details.'
        ),
        item(
          'Notification detail transitions',
          'Switching notifications keeps the detail-panel shell mounted while the selected content loads. Superseded selections do not replace a newer selection, and detail headers and scroll shading remain consistent.'
        ),
        item(
          'More informative installment summaries',
          'The Inbox row identifies the installment plan and posted period, so you can distinguish recurring payments before opening their details.'
        ),
        item(
          'Account preview artwork',
          'Account hover previews now size Visa, Mastercard, American Express, UnionPay and JCB artwork by the visible logo content. Currency flags are smaller, and separators and transaction markers are lighter.'
        ),
        item(
          'Account date controls beside the view tabs',
          'The date-range control now sits beside Overview and Historical Data in account details, with the existing custom-range and query behavior preserved.'
        ),
      ]),
      group('Fixed', [
        item(
          'Consistent budget health across views',
          'Total budgets, categories, business tags, Overview previews and Chat now use the same forecast and health result. Projected overspending and the expected exhaustion date no longer depend on which surface you open.'
        ),
        item(
          'Upcoming payments on their due dates',
          'Pending commitments now enter the forecast on their scheduled dates. Fixed allocations and scheduled payments are not added twice before or after a payment is posted.'
        ),
        item(
          'Refunds and months without spending',
          'Covered zero-spend months remain part of the historical sample, and refunds retain their negative amounts. Refunds against fixed expenses no longer create an artificial replacement obligation.'
        ),
        item(
          'Uncategorized commitments and installment fees',
          'Total-budget calculations now include eligible fixed commitments without a category and installment fees, keeping those obligations from disappearing from the overall forecast.'
        ),
        item(
          'Unavailable budget evidence',
          'When required daily history, exchange rates or commitment evidence is missing, the budget is not labelled on track on the strength of incomplete inputs.'
        ),
        item(
          'Alerts open the correct budget',
          'Budget details are matched to the notification’s ledger, month and category or tag identity. A missing category, unsaved budget or unmatched alert keeps its original context rather than substituting another budget.'
        ),
        item(
          'Historical installment payment amounts',
          'Payment details use the original-currency principal and fee actually posted for that period, rather than reconstructing an old payment from the current schedule. A fee notification does not count the same fee twice.'
        ),
        item(
          'The selected installment period',
          'The timeline highlights the notification’s payment period even when later installments have already been recorded. Cancelled future periods are not presented as completed payments.'
        ),
        item(
          'Installment transaction filtering',
          'Related activity includes the plan’s principal, fees and associated purchase records. Filtering happens before pagination and counting, so an unrelated transaction does not occupy a page slot or inflate the total.'
        ),
        item(
          'Removed plans and unavailable old payments',
          'A notification remains readable when its installment plan has been removed. Missing old entries are identified explicitly instead of borrowing dates or amounts from the current plan; failed requests can be retried.'
        ),
        item(
          'Memory references stay with their revision',
          'An old notification resolves sources from its own published revision and topic. Removed text keeps its old reference mapping, and unavailable historical evidence is not replaced with a different current source.'
        ),
        item(
          'Memory details refresh when the revision changes',
          'When a notification changes revision, the displayed prose, citation labels and source excerpts refresh together instead of retaining details from the previous revision.'
        ),
      ]),
    ]
  ),
  release(
    '0.4.0',
    'October 22, 2026',
    ['Overview', 'Budgeting', 'Transactions', 'Appearance', 'Desktop'],
    'Weekly summary and Budget insight',
    'Understand recent spending and the month ahead. Weekly summary reviews daily financial activity, while Budget insight connects spending forecasts with cash reserves and upcoming payments. This release also introduces the Vestry icon library, updates spending comparisons and desktop updates, and improves performance across the workspace.',
    [
      group('Highlights', [
        item(
          'Weekly summary',
          'Review the last seven days in Overview with an automatic summary for each day. Vestry identifies the main spending drivers, compares them with recent activity, and explains their significance for your cash flow. Expand a day to inspect its transactions.'
        ),
        item(
          'Budget insight',
          'Get a current-month assessment that connects your spending forecast and category budget pressure with cash reserves, savings rate, and upcoming payments. Each insight includes a practical next step and appears alongside Monthly pace in Overview and Budgeting.'
        ),
        item(
          'A new Vestry icon library',
          'Navigation, Chat, notifications, files, and financial categories now share native Vestry artwork. Category icons settings lets you preview rendering modes, customize colors and gradients, and save changes for the library or individual icons. Classic remains available.'
        ),
      ]),
      group('Changed', [
        item(
          'Spending trend',
          'Budget history is now Spending trend. Compare full-month spending with spending through the equivalent day in earlier months, and inspect the same history for a category. Future-month estimates use the median of available completed months in the preceding six months; the current month follows its budget forecast.'
        ),
        item(
          'Monthly pace',
          'A redesigned budget panel brings Spent, Expected, and Projected amounts together. The progress ruler shows current pace and the month-end outlook, alongside the monthly insight. Overview and Budgeting share the same panels.'
        ),
        item(
          'Appearance settings',
          'Theme, icon style, font, and font weight now live together in Appearance. Choose Inter or SF Pro Rounded, adjust the weight, and switch between Vestry and Classic icons.'
        ),
        item(
          'Transaction editing',
          'Edit accounts, categories, and tags directly from transaction lists. Switching between fields or quickly selecting another transaction keeps the editor on the latest selection. Account artwork is more compact, and account options focus on the account name.'
        ),
        item(
          'Daily transaction lists',
          'Weekly summary brings daily analysis and its transactions into one place, replacing the separate Recent transactions section. List expansion, collapse, and new-row transitions are coordinated, with improved responsiveness when opening a day for the first time.'
        ),
        item(
          'Category appearance across the ledger',
          'Saved category names, icons, and colors now follow the current category across transaction lists, account details, budgets, installments, and review views. Library appearance and category assignments can be customized separately.'
        ),
        item(
          'Live notifications and Automation results',
          'The inbox and Automation previews update as new activity arrives. Reconnecting or switching accounts refreshes the corresponding activity and unread state.'
        ),
        item(
          'Desktop update preferences',
          'General settings now provides automatic update checks, background downloads, and Production or Beta release channels. The desktop prepares a complete application update and offers Restart to Update when it is ready.'
        ),
        item(
          'Startup and returning to the workspace',
          'Saved local sessions can be restored without waiting for a separate cloud-token refresh when the session remains valid. Startup avoids unnecessary database-upgrade work and makes financial reads available before background execution preparation finishes.'
        ),
        item(
          'Financial page loading',
          'Overview summaries, account pickers, and subscription charge counts load only the information they need. Subscription schedules and Automation previews use consolidated reads, while account and currency searches reuse their existing results.'
        ),
        item(
          'Foreground responsiveness',
          'Visible page data takes priority over background preloading. Market quote work runs separately, and waiting for exchange rates no longer holds up unrelated database reads. Repeated AI requests reuse validated tool definitions.'
        ),
        item(
          'Web search and page reading',
          'Web research now uses DeepSeek Search and Fetch for source discovery and direct public-page reads. Results retain source links and supporting text, with search and fetch usage recorded separately from model tokens.'
        ),
        item(
          'Weather integrations',
          'Configured deployments can use WeatherKit for weather context. Open-Meteo remains the default provider, and unavailable optional weather data does not interrupt the main task.'
        ),
        item(
          'Product guides and release history',
          'Updated Docs and Learn instructions for current workflows and settings. Retired CSV and Dream guide links lead to the current statement-review and Memory guides. Expanded the existing 0.3.3, 0.3.31, and 0.3.32 release descriptions.'
        ),
      ]),
      group('Fixed', [
        item(
          'Account archive controls',
          'An archived account now retains its saved archive state in account settings after it leaves the active-account list. Restoring it updates the same state.'
        ),
        item(
          'Goal creation dates',
          'New Goals use the current date in the profile timezone, including when it differs from the device or server calendar date.'
        ),
        item(
          'Unread counts and acknowledgements',
          'Filtering notifications no longer replaces the overall unread badge with a filtered-list count. Read acknowledgements, reconnects, and timestamp offsets keep the badge aligned with saved state.'
        ),
        item(
          'Chat reconnection',
          'Chat can reconnect and send again after its workspace connection is recreated. Startup also avoids rescanning history whose read position has already been initialized.'
        ),
        item(
          'Interrupted Automations',
          'Compatible interrupted runs can resume after unrelated tool-catalog updates while retaining their original model, instructions, and permissions.'
        ),
        item(
          'Supporting models and transaction assistance',
          'Supporting tasks now use their explicitly configured model. Fixed transaction-assistance failures when loading financial context.'
        ),
        item(
          'Transaction editors and expandable content',
          'Fixed crashes when opening transaction field editors or expanding daily summaries. Repeated expansion and collapse stays continuous, including References and transaction lists.'
        ),
        item(
          'Notification action buttons',
          'View, Undo, and links inside desktop notification toasts respond correctly when clicking their nested text or icons.'
        ),
        item(
          'Financial chart readability',
          'Overview no longer overrides budget-chart typography. Chart details include matching legend colors, and expected-spending markers, separators, transaction actions, and hover backgrounds are more consistent across light and dark themes.'
        ),
        item(
          'Welcome and expert artwork',
          'Welcome and privacy artwork retains its intended dark appearance in both themes. Expert cover images fill their frames without the source-image edge gutters.'
        ),
        item(
          'Desktop restart and recovery',
          'Improved update preparation and recovery, window and route restoration, and shutdown of local services. Database upgrade and backup decisions now follow the installed database state.'
        ),
      ]),
      group('Security', [
        item(
          'Component preview tooling',
          'Updated Storybook to fix preview-origin validation in development tooling.'
        ),
      ]),
    ]
  ),
  release(
    '0.4.1',
    'October 22, 2026',
    ['Desktop', 'Fix'],
    'Reliable desktop quitting',
    'Fixes a desktop shutdown failure that could prevent Vestry from quitting, including after the application was replaced by an update.',
    [
      group('Fixed', [
        item(
          'Quit remains available after a failed shutdown',
          'Repeated Quit requests can retry an interrupted shutdown. A changed application bundle no longer blocks normal quitting. If local services cannot stop, the dialog offers Retry, Quit Anyway, or Cancel.'
        ),
        item(
          'Local services close together',
          'Vestry stops accepting new work, closes active sessions and background services, and then shuts down its local database. A failed service cleanup no longer prevents the remaining services from closing.'
        ),
        item(
          'Recovery after an interrupted update',
          'Update recovery waits for the previous local runtime to stop and respects a request to quit. If recovery cannot finish, Vestry explains that it needs to be closed and reopened.'
        ),
      ]),
      group('Changed', [
        item(
          'Installing when an older version cannot quit',
          'If the old version is already stuck and macOS Force Quit is necessary, unfinished work may be interrupted. After it has closed, install version 0.4.1 and reopen Vestry. The fix takes effect when the new version starts.'
        ),
      ]),
    ]
  ),
  release(
    '0.4.2',
    'October 22, 2026',
    ['Insights', 'Budgeting', 'Desktop', 'Performance'],
    'Clearer insights and budget progress',
    'Daily and budget insights focus on interpretation, while Monthly pace keeps overspending and forecasts in proportion. This release also improves desktop update controls, expandable payment lists, and responsiveness across the workspace.',
    [
      group('Highlights', [
        item(
          'Insights that explain rather than repeat',
          'Daily and budget insights use the available financial context to explain what deserves attention, without repeating the visible figures. Their structure follows the evidence instead of a fixed template, and recommendations appear when they are useful.'
        ),
        item(
          'Budget progress beyond the limit',
          'Monthly pace now expands its scale when spending or its projection exceeds the budget. The 100% marker moves to its true position, Expected and Projected remain visible, and Over budget shows the actual excess. Marker gaps have rounded ends, with separate red tones for light and dark themes.'
        ),
      ]),
      group('Added', [
        item(
          'Managed instruction updates',
          'Vestry-authored system and insight instructions can receive published updates without installing another application version. The desktop keeps a verified local copy for offline use and supports restoring an earlier published version.'
        ),
        item(
          'Instruction delivery visibility',
          'An authenticated administration dashboard distinguishes the versions each signed-in device has received from the versions it has actually used. Operators can identify pending updates and unreported accounts, compare versions, and publish or roll back changes. Receipts contain operational metadata rather than financial records or conversation content.'
        ),
      ]),
      group('Changed', [
        item(
          'Quieter desktop updates',
          'Available updates offer Install and Later in a bottom-left notification. Install waits for native preparation before restarting, while Later silences the same version for the current session. Background downloading and preparation stay quiet, and General settings continues to show update status.'
        ),
        item(
          'Expandable upcoming payments',
          'Overview previews six upcoming subscription and installment payments, then lets you expand the complete list and collapse it again. Date filtering preserves the relevant selection, and hidden rows cannot receive keyboard focus. Expert previews now appear before Weekly summary.'
        ),
        item(
          'Smoother spending charts',
          'Budget spending charts retain their proportions, colors, average line, date selection, and tooltips while resizing more efficiently during panel expansion. Keyboard focus stays on the selected chart element.'
        ),
        item(
          'Faster account artwork and page loading',
          'Account cards reuse saved artwork and parsed uploads, and changes refresh only the affected account. General settings loads the account information it needs, navigation avoids unused transaction requests, and Automation updates no longer repeat the same active query refresh.'
        ),
        item(
          'Lighter interface artwork',
          'Navigation and interface icons use a consistent lighter stroke. Financial category artwork retains its authored weight. Palette and Multicolor category pickers now link directly to Category icons settings for color editing.'
        ),
        item(
          'More efficient scrolling',
          'Scroll-edge fades update without repeatedly rendering their containing pages. Chat session grouping also avoids repeated copying while preserving the existing order.'
        ),
        item(
          'Guides, privacy, and release history',
          'Expanded Docs and Learn coverage for summaries, budgets, appearance, transaction editing, web research, and desktop updates. Privacy notices explain instruction distribution, account and device receipts, and their retention. The complete grouped 0.4.0 release record is also restored.'
        ),
      ]),
      group('Fixed', [
        item(
          'Safe quitting during backup and restore',
          'Vestry now keeps backup and restore protected when an ordinary quit attempt fails. Quit Anyway is unavailable during a data operation, and the application checks again before stopping its local services.'
        ),
        item(
          'Reliable insight scheduling under load',
          'Daily and budget insights wait for an execution slot before their generation timeout starts. Closing the application or cancelling a waiting task releases capacity correctly so later insights can still run.'
        ),
        item(
          'No hidden notifications from insights',
          'Daily and budget insight completion no longer creates hidden inbox entries or redundant inbox refreshes. Your own Automations continue to send their normal completion and failure notifications.'
        ),
        item(
          'Update service startup',
          'Fixed an installed-app updater loading failure and a race that could show updates as unsupported while the service was still starting. General settings now distinguishes a development build, disabled updates, and an initialization failure.'
        ),
        item(
          'Invitation request validation',
          'Invitation requests now check field lengths after Unicode normalization, preventing a valid-looking address or source value from exceeding its storage limit.'
        ),
      ]),
    ]
  ),
  release(
    '0.4.21',
    'October 30, 2026',
    ['Chat', 'Desktop', 'Mobile', 'Reliability'],
    'More model choices and native desktop updates',
    'Connect an OpenAI API key or a supported ChatGPT account, choose from the expanded GPT model catalog, and manage application updates in a native macOS window. This release also restores Chinese bold text and pinned table headers, fixes Mobile pairing, and improves ledger and background-request reliability.',
    [
      group('Highlights', [
        item(
          'OpenAI and ChatGPT connections',
          'Manage an OpenAI API key or connect a ChatGPT account in settings. Account discovery determines which subscription models are available. The model picker shows one entry per model and prefers an available ChatGPT connection for a new selection. Existing selections retain their connection, and a failed subscription request does not silently switch to paid API usage.'
        ),
        item(
          'Native macOS update window',
          'Read release notes, follow download and installation preparation, and restart to install from a native update window. You can reopen it from the menu or settings, postpone a reminder, skip a version on the current channel, and control automatic downloads.'
        ),
      ]),
      group('Added', [
        item(
          'Expanded GPT model catalog',
          'The catalog includes GPT-6.1 Sol, GPT-6.1 Terra, GPT-6 Astra, GPT-6 Sol, and GPT-6 Luna with their supported reasoning options. Available choices follow the connected account and credentials.'
        ),
      ]),
      group('Fixed', [
        item(
          'Chinese bold text across answer stages',
          'Bold text beside Chinese punctuation renders consistently while an answer arrives and after it is finalized. Code, escaped asterisks, links, and attached evidence retain their meaning.'
        ),
        item(
          'Pinned headers in long Chat tables',
          'Table headers remain visible while scrolling through a long answer, including tables that also scroll horizontally. Headers keep their column alignment and release when the bottom of the table is reached.'
        ),
        item(
          'Mobile pairing from the desktop',
          'Fixed a desktop connection check that could reject a valid request for a Mobile pairing QR code. Pairing continues to require the authenticated local desktop session.'
        ),
        item(
          'Update startup recovery',
          'An update service that fails to initialize can recover through a manual retry or a scheduled retry. Settings becomes available again when the service recovers.'
        ),
        item(
          'Interrupted local requests',
          'When a local backend response stops midway, the desktop now ends the interrupted request instead of leaving it waiting indefinitely. The application shell remains available.'
        ),
        item(
          'Instruction receipts after session expiry',
          'Pending instruction-delivery receipts wait for refreshed sign-in credentials when the previous credentials have expired, then resume without losing the pending receipt.'
        ),
        item(
          'Ledger selection and connections',
          'Explicitly blank ledger identifiers are rejected instead of falling back to a default ledger. Paginated transaction queries preserve their ledger and market-data context, and database connections retain the requested SSL verification mode.'
        ),
        item(
          'Multiline evidence values',
          'Evidence values containing carriage-return line endings remain intact, with their citation marker kept separate from the original text.'
        ),
      ]),
      group('Security', [
        item(
          'Credential redaction in Memory records',
          'Memory rollout records now redact credential values inside quoted keys and nested JSON escapes while preserving the surrounding record structure.'
        ),
        item(
          'Safer collection validation',
          'Updated data validation to reject collections that exceed their configured size limits before processing their contents, reducing the risk of excessive memory use.'
        ),
      ]),
    ]
  ),
  release(
    '0.5.0',
    'November 1, 2026',
    ['VQL', 'Models', 'Gmail', 'PDF', 'Spreadsheets', 'Chat'],
    'Introducing VQL',
    'Analyze your finances with VQL, Vestry’s new financial query and calculation engine, inspired by Bloomberg BQL and built for personal finance and AI analysis. VQL combines precise financial calculations with reusable query results, reducing query processing time by 24%–72% and AI context usage by 97%–99.95% in local benchmarks against the previous implementation. This release also adds Gmail, PDF, and Spreadsheets plugins, expands model choices, and introduces follow-up suggestions.',
    [
      group('Highlights', [
        item(
          'Introducing VQL',
          'Meet VQL, Vestry’s own financial query and calculation engine. Inspired by Bloomberg BQL and built for personal finance and AI analysis, VQL brings powerful computation and greater efficiency to a faster, more capable financial analysis experience. In our latest local benchmarks, the same tasks took approximately 24%–72% less time to query and 62%–85% less time to generate results. Query results used 97%–99.95% less AI context and 84.7%–99.98% less text, with approximately 22%–30% fewer database accesses. Large-table throughput reached 3.59× the previous version, an increase of approximately 259%. Within the same analysis, repeat queries took approximately 99.95% less time. Local benchmarks compare the previous implementation with VQL; repeat-query results compare reuse with the initial query.'
        ),
        item(
          'OpenAI models',
          'You can now choose OpenAI models for conversations and financial analysis in Vestry. Currently available to users connecting from the United States.'
        ),
        item(
          'More model choices, sooner',
          'All models are now provided and updated by Vestry, with no API key setup required. New models and capabilities can reach Vestry faster, bringing you more choices for conversations and financial analysis.'
        ),
        item(
          'Gmail plugin',
          'You can now authorize Gmail from Plugins and let Vestry automatically extract transaction details from bills, receipts, and subscription notices in your emails and attachments, organizing your income and spending with less manual searching and entry.'
        ),
        item(
          'PDF plugin',
          'Vestry can now read PDF statements, reports, and scanned documents more reliably, with PDF previews available in the conversation side panel.'
        ),
        item(
          'Spreadsheets plugin',
          'Vestry can now read, create, and edit spreadsheets, with formula calculations, charts, and workbook previews to make organizing and analyzing financial data more efficient.'
        ),
        item(
          'Follow-up suggestions',
          'Vestry now recommends follow-up questions based on its answers, helping you compare options, understand their impact, and consider your next steps.'
        ),
      ]),
      group('Added', [
        item(
          "Native VQL queries and results",
          "Financial queries now use native PostgreSQL query plans, exact financial values, and reusable result references. Chat renders native facts and result tables, while calculations retain their source and derivation references across follow-up questions."
        ),
        item(
          "Workbook editing and recalculation",
          "Spreadsheets supports workbook reading, creation, formula editing, recalculation, charts, and PDF previews. Cell references retain worksheet names, addresses, formulas, and cached-value provenance. Generated XLSX files remain available after the execution workspace is cleaned up."
        ),
        item(
          "Packaged document tools",
          "The desktop app now includes the PDF text extraction, rendering, OCR, and spreadsheet recalculation resources used by the plugins. Workbook recalculation and PDF previews run within the existing analysis workspace."
        ),
      ]),
      group('Changed', [
        item(
          "More personal homepage suggestions",
          "Homepage recommendations now use your financial context, interests, and recent conversations. Follow-up suggestions are prepared with the main answer instead of arriving through a separate delayed request."
        ),
        item(
          "One activity row for answer preparation and evidence checks",
          "After querying, Chat shows answer preparation and then updates the same row to Evidence checking with the actual checked/total reference count. Completion or flagged results replace that row in place. Live conversations and restored history use the same presentation."
        ),
        item(
          "Query-specific activity labels",
          "VQL activity uses metadata from the actual query to describe its financial scope and operation. Duplicate evidence and ledger-summary rows have been removed, and commands, documents, and calculations share a consistent expandable layout."
        ),
        item(
          "Email and document previews",
          "Gmail messages and attachments open in the conversation side panel. PDF previews support page navigation, thumbnails, text search, zoom, rotation, and download. Document-reading activity includes file names and page ranges, with links back to the preview."
        ),
        item(
          "Plugin navigation and mentions",
          "PDF and Spreadsheets have dedicated plugin pages and can be mentioned in Chat. Plugin-owned names, descriptions, and icons are shared across cards, mentions, and activity rows. Built-in skill labels have been removed from plugin cards."
        ),
        item(
          "Sources and restored clarification answers",
          "Search results and citations use clearer source names and branded icons. Memory and skill names can open their source previews. Answered clarification questions retain both the questions and your responses in the conversation."
        ),
        item(
          "Financial views and icon updates",
          "Refined spacing in financial overview cards and budget views. Subscription and installment artwork has been updated, navigation and settings icons share a lighter stroke weight, and result attachments have clearer file-type icons and preview layouts."
        ),
        item(
          "Review and approval states",
          "Pending review and approval pills now follow the active theme, with consistent focus treatment across Chat. Plugin mentions and citation logos use matching visual styles."
        ),
        item(
          "Simpler account liquidity settings",
          "Account liquidity is now a yes/no setting across account entry points. Existing asset classifications are migrated to the Boolean setting, preserving which assets count as liquid and retaining debt classifications separately."
        ),
        item(
          "Model catalogs and reasoning preferences",
          "API model choices and subscription-account discovery now use separate catalog paths. Model preferences and DeepSeek Responses reasoning parameters are aligned across the picker and runtime."
        ),
        item(
          "Historical model usage estimates",
          "OpenAI and DeepSeek estimates now share tariff definitions, including historical pricing and cache accounting. Historical OpenAI usage can be estimated with the applicable rates; estimates remain separate from provider invoices."
        ),
        item(
          "Updated product documentation",
          "Documentation now covers managed model access and recovery, Gmail/PDF/Spreadsheets workflows, evidence and financial analysis, privacy and data recovery, and practical lessons. Site documentation entry points have also been refreshed."
        ),
      ]),
      group('Fixed', [
        item(
          "Model choices disabled during discovery",
          "Fixed model lists becoming unavailable while model discovery was still loading, which could require a full refresh before selecting a model. Existing model and reasoning preferences can be restored during initialization."
        ),
        item(
          "Startup recovery after a backend timeout",
          "A backend admission timeout no longer permanently blocks startup. The desktop can retry admission when the backend becomes available instead of requiring the app to be restarted."
        ),
        item(
          "Amounts and currency labels in narrow tables",
          "Fixed financial matrix cells allowing amounts to overlap currency labels in narrow windows. Amounts and currencies retain separate space as the table contracts."
        ),
        item(
          "Budget history, comparisons, and forecasts",
          "Budget statistics, category and tag filters, historical comparisons, pace calculations, and forecasts now use shared reporting periods and precise financial values. History calculations consume the complete statistical inputs rather than incomplete summaries."
        ),
        item(
          "Goal funding and account allocation",
          "Corrected the distinction between planned funding and funds already allocated to a goal. Goal plans, linked accounts, funding allocation, and assessments now read the same funding definitions."
        ),
        item(
          "Subscription schedules after changes and pauses",
          "Batch subscription reads now include revisions, pause intervals, and linked charges when constructing payment schedules. Scheduled amounts and currencies are preserved instead of reconstructing incomplete schedules one subscription at a time."
        ),
        item(
          "Installments and credit-card obligations",
          "Installment exposure, credit-card statements, repayments, and future payment schedules now share precise amounts and source references, keeping payment calculations consistent across the related views."
        ),
        item(
          "Multi-currency reporting and cash flow",
          "Financial overview and analysis now share account balances, exchange rates, reporting periods, and actual cash-flow inputs. Batch transaction posting and historical cash-flow reads retain transaction sources and distinguish actual movements from planned amounts."
        ),
        item(
          "Legacy transaction replays",
          "Transactions migrated without their original request content can no longer be accepted as successful replays of an unverifiable request. Reusing an idempotency key with a changed amount or account is rejected; ordinary retries with matching stored request content remain supported."
        ),
        item(
          "Historical conversations and evidence references",
          "Fixed compatibility between older attribution snapshots and current runtime contracts. Embedded and indexed evidence frontiers are restored before use, preserving stored IDs, amount bindings, and source references without rewriting historical data or rejecting them through duplicate hash checks."
        ),
        item(
          "Follow-up calculations and automations",
          "Execution and derivation references are retained across follow-up turns and automation runs. Unknown or failed references remain errors rather than being replaced with invented evidence or results."
        ),
        item(
          "Completed queries surviving later script errors",
          "When VQL finishes but a later Python step fails, completed native results remain available through their result IDs, answer tokens, exact fields, and workspace references. Subsequent analysis can reuse the completed query instead of unnecessarily running it again."
        ),
        item(
          "VQL parameter and proposal schemas",
          "Invalid query parameters now report the parameters actually accepted by the operation and distinguish operation parameters from row filters. Native proposal schemas retain their definitions at the root so referenced types can be resolved."
        ),
        item(
          "CSV parsing and account matching",
          "CSV import guidance now uses the attachment reader options for header rows, quoted and multiline fields, and exact text values. Imported account names are normalized before matching them to evidence. The original attachment and parser metadata remain the source of truth."
        ),
        item(
          "Mission conflict recovery without an ID",
          "A Mission conflict without a mission ID now looks up the Mission associated with the current conversation. Recovery uses the returned version, or a new command ID when creation must be retried, instead of issuing an invalid lookup with a missing ID."
        ),
        item(
          "Unknown skill identifiers",
          "A misspelled skill ID now returns matching IDs from the skills visible to the current turn, allowing a corrected retry. Suggested skills are not loaded automatically, and the active skill set remains unchanged until an exact ID is requested."
        ),
        item(
          "Gmail attachment selection",
          "Gmail tools dispatch through their native handlers. Attachment retrieval retains message identity and can resolve a matching attachment by name, improving recovery when an attachment selection is incomplete."
        ),
        item(
          "PDF extraction and long file names",
          "PDF text extraction removes unsupported null characters before storing text and preserves source file names. Arbitrary length limits no longer reject otherwise valid file names, paths, and diagnostic text."
        ),
        item(
          "Plain answers and valid web results",
          "Plain Markdown answers remain visible when a provider returns them while structured output is requested. Valid DeepSeek search results are retained and parsed once instead of being discarded or passed through duplicate parsing."
        ),
        item(
          "Provider backpressure and cancellation",
          "Model requests honor provider retry timing across request paths without stacking redundant retry layers. Cancellation remains effective while a request is waiting to retry."
        ),
        item(
          "Native runtime assembly and caching",
          "PDF and spreadsheet resources are assembled before the final Python bytecode cleanup, and spreadsheet resources are included in runtime cache restore and persistence. This prevents otherwise valid packaged resources from failing release validation or disappearing from cached builds."
        ),
      ]),
      group('Security', [
        item(
          "Patched desktop redirect handling",
          "Updated the desktop proxy dependency to preserve custom sensitive-header protections when requests cross JavaScript contexts and follow redirects."
        ),
      ]),
    ]
  ),
  release(
    '0.5.1',
    'November 1, 2026',
    ['Memory', 'Chat', 'Desktop', 'Models'],
    'Clearer memory activity and native Mac updates',
    'Memory activity now shows readable conversation names, focused search results, and expandable changes. This update also improves proposal delivery, startup during database upgrades, and managed model access, and introduces native macOS update controls.',
    [
      group('Highlights', [
        item(
          'Readable memory activity and changes',
          'Memory searches and reads use compact activity rows with source icons and conversation titles. Updates expand into the actual saved changes, with neutral change counts. Raw session metadata, duplicate summaries, and repetitive helper text are removed from the activity view.'
        ),
        item(
          'Native macOS update controls',
          'Update checks, downloads, skipped versions, and installation now use Sparkle and its standard macOS controls. Existing installations retain their update path into this release.'
        ),
      ]),
      group('Changed', [
        item(
          'Memory search and organization',
          'Conversation searches can cover multiple sources in one request and select user messages directly. Memory organization uses the existing background job, and queued work is distinguished from completed changes. Source links retain the original conversation and cited passage.'
        ),
        item(
          'More useful failure reports',
          'Failed analysis commands now retain the command, exit status, and error output needed for diagnosis. Sensitive structured credentials are removed from diagnostic payloads.'
        ),
      ]),
      group('Fixed', [
        item(
          'Proposals appearing only after reload',
          'Financial proposals are projected into the live conversation when their tool result arrives, including proposals prepared through VQL. Live delivery and restored conversations use the same proposal data.'
        ),
        item(
          'Startup during database upgrades',
          'Desktop startup now follows the backend readiness and failure lifecycle instead of terminating a still-running migration at a separate two-minute deadline. A repeated migration operation has also been removed.'
        ),
        item(
          'Managed TypeSafe model access',
          'TypeSafe requests now use the shared managed model connection and request context. Provider credentials remain on the managed service, with usage attributed to the authenticated account and conversation.'
        ),
        item(
          'Insight periods and disconnected conversations',
          'Financial insights use three complete reporting months consistently. Disconnected chat senders are cleaned up through the existing connection lifecycle, preserving the original failure for diagnosis.'
        ),
      ]),
    ]
  ),
  release(
    '0.5.2',
    'November 2, 2026',
    ['Messages', 'Chat', 'Memory', 'Performance'],
    'Messages on your Mac, connected to Chat',
    'Find bank alerts and conversations in Messages, read image attachments, and review outgoing messages directly in Chat. This release also removes repeated work from message searches and financial analysis, and restores links from Memory to their original conversations.',
    [
      group('Highlights', [
        item(
          'Read and search Messages',
          'Connect Messages from Plugins to find conversations, search iMessage, SMS and RCS history synced to this Mac, and count message activity. Results show the sender, conversation, date and message text. You can allow reading per conversation, remember a decision, or choose access for all chats.'
        ),
        item(
          'Review messages before sending',
          'Review and edit recipients, text and attachments before approving a send. Remembered sending permissions and per-tool approval settings remain under your control. Declined or cancelled requests discard their pending drafts, and uncertain send outcomes are not automatically retried.'
        ),
        item(
          'Read message images in the same conversation',
          'Image attachments, including iPhone HEIC photos, can be opened for analysis and previewed in Chat. Saved conversations retain their image references, while image orientation, transparency and proportions are preserved during preparation.'
        ),
      ]),
      group('Changed', [
        item(
          'Less repeated work during analysis',
          'Message searches with reading access already granted no longer run a duplicate permission search. Contact lookups are reused within each query. Financial analysis also avoids repeated evidence serialization and materializes the fields required by the requested calculations and results.'
        ),
      ]),
      group('Fixed', [
        item(
          'Memory links to original conversations',
          'Original-conversation links in Memory topics, revisions and previews now open the matching Chat session instead of navigating to a source-file path.'
        ),
        item(
          'Development login and Messages access',
          'The development launcher keeps a stable renderer address and starts Electron with its own macOS permission identity. An occupied port now produces an explicit startup error instead of silently switching to another login store.'
        ),
        item(
          'Automation ownership during user setup',
          'User setup now finds automation records in their actual database schema, keeping saved automations, runs and attempts assigned to the intended user.'
        ),
      ]),
    ]
  ),
  release(
    '0.5.21',
    'November 2, 2026',
    ['Overview', 'Chat', 'Goals', 'Desktop'],
    'Restored insights and more reliable financial conversations',
    'Overview can generate budget insights and daily summaries again, including replacing previously failed results for the visible week. This update also fixes chat errors after successful ledger changes, goal history queries, and desktop connection-reset exceptions.',
    [
      group('Highlights', [
        item(
          'Overview insights generate again',
          'Budget insights and daily transaction summaries now handle precise financial amounts correctly. After updating, Vestry generates fresh results for the visible week once, including dates whose previous attempts failed.'
        ),
      ]),
      group('Fixed', [
        item(
          'Chat accepts empty source text',
          'Financial tools can return records with empty text fields without interrupting the conversation with a protocol error. Original whitespace is preserved in live responses and restored conversations, while identifiers and evidence consistency remain validated.'
        ),
        item(
          'Goal health history can save its snapshots',
          'Historical goal assessments can save and reuse their completed-period snapshots instead of failing because the query was treated as read-only.'
        ),
        item(
          'Connection resets stay within their affected connection',
          'A reset WebSocket connection is closed without raising an uncaught exception in the desktop host. Other connections and the application remain available.'
        ),
      ]),
    ]
  ),
  release(
    '0.5.22',
    'November 2, 2026',
    ['Messages', 'Chat', 'Desktop'],
    'More reliable Messages searches',
    'Messages conversations remain readable when contact names are unavailable. Date-filtered queries accept ISO dates with time zones, and search approvals keep the selected page instead of repeating the full search.',
    [
      group('Highlights', [
        item('More dependable Messages access', 'Read and search conversations even when contact names cannot be loaded, and use explicit date ranges to narrow the results you approve.'),
      ]),
      group('Fixed', [
        item('Read conversations without contact names', 'Contact-name lookup failures no longer block conversation lists, message reads or searches. Phone numbers and original identifiers remain visible; resolving a recipient by name still requires a definite match.'),
        item('Query messages within a date range', 'Conversation lookup, message reading, search and activity counts accept dates with explicit time zones while retaining checks for invalid or reversed ranges.'),
        item('Distinguish tool failures from declined access', 'Failures while preparing conversation access are reported as tool errors instead of appearing as a permission refusal. Native diagnostics retain the cause for investigation.'),
      ]),
      group('Changed', [
        item('Search once before approval', 'Approving a search retrieves only the selected page of messages. New messages do not enter that page while you review access, and unapproved conversations remain excluded.'),
      ]),
    ]
  ),
  release(
    '0.5.23',
    'November 5, 2026',
    ['Chat', 'DeepSeek', 'Insights', 'Memory', 'Plugins'],
    'Quicker bookkeeping and reliable proposal cards',
    'Record a simple expense with your selected card through a shorter conversation. Proposal cards remain available across approval modes, recovered DeepSeek responses clear temporary errors, and financial insights use richer context in your language.',
    [
      group('Highlights', [
        item('A shorter path from expense to proposal', 'Simple entries reuse your selected account, the current business date and relevant transaction history. Vestry resolves missing details together and returns the proposal without starting an unrelated budget review.'),
        item('Proposal cards in both approval modes', 'Transaction proposals render alongside the answer in Ask for approval and Approve for me, including restored conversations. The card reflects the actual pending or approved state.'),
      ]),
      group('Fixed', [
        item('DeepSeek answers and interrupted streams', 'Structured answers use the provider’s tool-call format consistently. Recovered streams retain successful tool results without repeating completed writes, and temporary stream errors disappear when the run completes. Invalid control text is rejected before final publication.'),
        item('Subscription change previews', 'Changing a schedule, pausing or resuming a subscription now uses the same preview when the proposal is first created and when it is edited.'),
        item('Gmail and Messages input handling', 'Invalid inputs are identified before external requests, date-filtered Messages queries receive clearer timezone guidance, and macOS contact-name lookup uses the correct native representation.'),
        item('Memory resumes after sign-in returns', 'Memory extraction and organization wait for a refreshed online session without spending their recovery allowance. Service connection failures are distinguished from expired credentials.'),
        item('Long conversations keep their context', 'Context compression uses the current evidence contract, preserving selected sources, the active question and available tools for the next turn.'),
      ]),
      group('Changed', [
        item('More useful daily and budget insights', 'Daily insights compare individual days and relevant transactions. Budget insights distinguish posted spending, pending commitments and forecast assumptions, using your language preferences and the figures that explain the decision.'),
        item('Less work during table scrolling', 'Pinned table headers follow the scroll timeline while layout measurements update when the table changes.'),
      ]),
    ]
  ),
  release(
    '0.5.24',
    'November 6, 2026',
    ['Chat', 'OpenAI', 'DeepSeek', 'Budgets', 'Proposals'],
    'Smoother long conversations and consistent financial approvals',
    'Long conversations load and stream with less repeated work. Reopening Chat preserves completed actions, approval modes remain consistent through interruptions, and financial proposals use the same source data and calculations as the ledger.',
    [
      group('Highlights', [
        item('Keep longer conversations responsive', 'Older messages load in pages while Chat renders the visible conversation. Streaming updates change the affected rows, and reopening a conversation restores its saved progress without rebuilding every previous answer.'),
        item('Continue with the context that matters', 'Context compression retains the active task, selected sources and known limitations. OpenAI connections can reuse their completed response context; DeepSeek retains the native history needed for each request.'),
      ]),
      group('Fixed', [
        item('Approval modes stay consistent within a turn', 'A mode change applies to your next message. Interrupted turns and tool approvals retain their admitted mode, while disabling automatic approval revokes unused delegation. Existing pending proposals remain available for manual review.'),
        item('Budgets and payments retain their original sources', 'Proposals stay linked to the ledger result used to prepare them. Budget allocations follow the currency precision used by manual edits, and payment results describe the payment just applied.'),
        item('Installment previews match the saved plan', 'Proposal cards use the same payment schedule as the ledger, including final-payment adjustments, fees and dates.'),
        item('Stops, reconnects and constant calculations', 'Late acknowledgements no longer restart a finished turn. Reconnecting fills missing conversation updates, completed writes remain recorded, and valid constant-only financial formulas display correctly.'),
      ]),
      group('Changed', [
        item('More guidance for everyday bookkeeping', 'New guides cover Messages permissions, checking bank alerts against the ledger and recording routine expenses. Approval-mode and privacy guidance now explains the corresponding controls.'),
      ]),
    ]
  ),
  release(
    '0.5.25',
    'November 9, 2026',
    ['Chat', 'Analysis', 'PDF', 'Desktop'],
    'More responsive conversations and focused, source-linked answers',
    'Stopping and updating an ongoing conversation requires less repeated work. Longer conversations reuse the sources needed for the next answer, while dates and text from financial analysis retain their source links alongside numbers. PDF work now uses the general analysis workspace and image tools.',
    [
      group('Highlights', [
        item('Stop or refine an ongoing turn', 'Stop cancels the active task promptly, and an additional instruction can interrupt a waiting model response within the same turn. Completed actions stay in history, while unprocessed input is resolved consistently at the end of the turn.'),
        item('Carry the relevant sources into the next answer', 'Long conversations load the dependencies of visible references and import historical evidence together, reducing repeated reads and copies while preserving source checks.'),
        item('Keep dates and text connected to their sources', 'Selected analysis cells can retain source links in prose and lists. Focused tables use an explicitly selected result, so their displayed scope matches the underlying data.'),
      ]),
      group('Changed', [
        item('One workspace for PDF analysis and images', 'PDF extraction, rendering and file creation use the general analysis workspace. The image tool displays generated pages and uploaded images, including the bundled rendering path for Chinese documents.'),
        item('Explore with clearer follow-ups', 'Follow-up suggestions can develop a completed answer or explore a related question. Clicking a suggestion sends the message shown on screen.'),
        item('Updated Plugins icon', 'The Plugins navigation icon uses the four-module design across light, dark and supported color modes.'),
      ]),
      group('Fixed', [
        item('Preserve precise field names and resumable work', 'VQL expressions retain distinct Unicode field names. Interrupted work keeps its admitted execution contract when unrelated tool catalog entries change.'),
        item('Diagnose failures without repeated reports', 'Opt-in diagnostics retain the original failure and credential-filtered reproduction inputs. Repeated reports of the same failure are consolidated, with reporting restored after recovery or a failed delivery.'),
        item('Match the actual macOS requirement', 'Desktop helper build targets follow the bundled Electron version instead of a separate hard-coded minimum.'),
      ]),
    ]
  ),
  release(
    '0.5.26',
    'November 16, 2026',
    ['Chat', 'Installments', 'Subscriptions', 'Plugins', 'Desktop'],
    'Reliable conversation recovery and accurate installment statements',
    'Editing earlier messages preserves your draft and conversation until the new branch is ready. Longer conversations reuse saved history with less repeated work. Credit-card purchases converted to installments now flow through the conversion credit, payment schedule and future statements consistently.',
    [
      group('Highlights', [
        item('Continue from earlier messages reliably', 'Edited messages, regenerated answers and side conversations share one submission flow. Failed loading or sending retains the original conversation and draft, including attachments, while completed branches reopen across windows.'),
        item('See installments in the correct statements', 'Converting a purchase links its credit to the original transaction and places each installment in its scheduled billing period. Statement activity, upcoming payments and remaining debt use the same journal and schedule.'),
        item('Manage plugins alongside Chat', 'Plugin installation, credentials, available tools and execution use the current workspace and approval settings. Enabled plugin tools participate in conversation budgets and resumable execution.'),
      ]),
      group('Changed', [
        item('Less repeated work in long conversations', 'Startup and conversation loading materialize the requested history. Checkpoints avoid rewriting unchanged content, context construction omits continuation payloads, and streaming updates recalculate only affected message geometry.'),
        item('Subscription updates reach connected views sooner', 'Committed subscription changes wake the posting service and refresh related notifications, transactions and payment views through the existing update connection. Scheduled recovery still covers time boundaries and reconnects.'),
        item('More consistent financial queries', 'VQL handles Unicode comparisons and typed database values consistently. Bound commands are validated once, installment inputs use the shared lifecycle contract, and invalid parameters return actionable diagnostics.'),
      ]),
      group('Fixed', [
        item('Recover older conversations and evidence', 'Historical references that are examples or malformed text no longer fail integer parsing. Forked answers retain their original evidence identity while loading in the selected conversation, and completed tool activity is restored consistently.'),
        item('Keep amounts and citations aligned', 'Authored evidence values and source citations follow one projection across prose, lists and tables. Preview and final answers retain the same value and citation behavior.'),
        item('Handle interruption and context pressure consistently', 'Provider requests share one context budget, and recovery retains which inputs have already been consumed. Stop remains available while history loads; recovered provider attempts no longer appear as terminal conversation failures.'),
        item('Recover notification and usage reads', 'Abandoned requests are cancelled when their view changes. Notification details retain available snapshots and offer a retry after a failed read; automation errors preserve the underlying capability explanation.'),
        item('Finish desktop shutdown in resource order', 'Restore helpers remain owned until their processes close. Startup failure and normal exit share ordered cleanup with one shutdown deadline, avoiding duplicate lifecycle paths.'),
        item('Run JavaScript analysis without a separate installation', 'Analysis commands and generated views use the JavaScript runtime included with Vestry, so a missing or broken local Node installation does not interrupt them.'),
        item('Preserve budget forecast precision', 'Forecast threshold calculations retain currency precision until display formatting, including currencies with zero or three decimal places.'),
      ]),
    ]
  ),
  release(
    '0.5.27',
    'November 18, 2026',
    ['Chat', 'Memory', 'Budgets', 'Credit cards'],
    'Edit earlier messages in place and track statement payments consistently',
    'Edit an earlier message and continue in the same conversation. Budget views and Chat now use the same spending forecast, and credit-card payment progress follows the selected statement across views.',
    [
      group('Highlights', [
        item('Continue from an earlier message', 'Editing restores the message to the composer in the same conversation. Open a side conversation when you want to keep both paths.'),
        item('See scheduled spending in forecasts', 'Budget forecasts include upcoming subscriptions and installments. Category forecasts add up to the total, and the budget view and Chat use the same rules for excluded transactions.'),
        item('See what remains to pay', 'The sidebar, statement detail and payment dialog use the same statement payment figures. An installment conversion credit in a later cycle no longer inflates the payment percentage for an earlier statement.'),
      ]),
      group('Fixed', [
        item('Get a result when updating memory', 'An explicit request to organize memory waits for the update and reports its outcome.'),
        item('Keep long conversations moving', 'Automatic compaction uses the available space in the outgoing model request. Large queries can publish references to their evidence without putting every value in one chat event.'),
      ]),
    ]
  ),
  release(
    '0.5.28',
    'November 23, 2026',
    ['Chat', 'Memory', 'Budgets', 'Goals', 'Desktop'],
    'See how an analysis ended and what changed in memory',
    'Chat keeps the outcome of an analysis when you reopen a conversation. You can review individual memory page edits and use connected Gmail messages to prepare ledger entries.',
    [
      group('Highlights', [
        item('Review memory edits in Chat', 'Chat can update individual topic pages and show their changes. You can still start a full organization from Memory settings.'),
        item('Read a bank notice and apply a budget plan', 'Chat can search and open messages from a connected Gmail account directly. When you agree to a budget allocation, Chat can use the saved plan and its receipt to report the change.'),
        item('Inspect a sample of transactions', 'Chat can look up transaction fields or request a few example rows. Large ledgers can answer these requests without returning the entire transaction history.'),
      ]),
      group('Fixed', [
        item('Stop and reopen an analysis', 'Stopping an analysis cancels its running command and ledger request. When you return, Chat shows the saved outcome or marks the result unavailable if the command has no final receipt.'),
        item('Read longer Goal descriptions', 'Goal descriptions and metric labels fit their controls, and chart tick labels keep values with their units.'),
        item('Quit during startup or a running session', 'Quitting or installing an update follows the same shutdown sequence. The app releases its local database, active sessions and background work during shutdown.'),
      ]),
    ]
  ),
  release(
    '0.5.29',
    'November 24, 2026',
    ['Chat', 'Bookkeeping', 'Web research'],
    'Continue long chats and reuse the right bookkeeping defaults',
    'Chat carries its condensed conversation into follow-up questions. When you record income or spending, it can draw on previous entries of the same kind.',
    [
      group('Highlights', [
        item('Continue after a long conversation is condensed', 'Follow-up questions use the saved summary and the messages that came after it. An interruption closes the active steps, and a message that has already appeared in the conversation clears from the input box.'),
        item('Record income using income history', 'Chat ranks bookkeeping suggestions using the kind of entry you are recording. Income entries can use earlier income categories and accounts even when you record expenses more often.'),
      ]),
      group('Fixed', [
        item('Look up a source during research', 'Chat can search for sources and open a specific page through the same research tool. Page activity no longer displays an empty HTTP status.'),
        item('Correct ledger queries in fewer attempts', 'When an analysis uses several invalid fields, Chat receives their locations together and can correct them in one attempt. Reading and preparing entries use consistent field names.'),
      ]),
    ]
  ),
  release(
    '0.5.30',
    'November 26, 2026',
    ['Chat', 'Bookkeeping', 'Gmail', 'Automations'],
    'Keep drafts and sources in step with your conversation',
    'Sending a message clears the submitted text while preserving anything you type next. Web sources stay attached to their claims, and Gmail bookkeeping checks which mailbox each payment came from.',
    [
      group('Highlights', [
        item('Continue a chat through a reconnect', 'A connection retry appears within the active turn. If a later analysis step fails, Chat still shows ledger queries that already completed.'),
        item('Find the right ledger records', 'Account and installment filters keep working when you change the columns in a query. Automation rules retain exact amounts and apply the selected category and tag conditions.'),
      ]),
      group('Fixed', [
        item('Connect Gmail and review images', 'Chat checks your Gmail connection before asking to run a mailbox action. Uploaded images can be reopened using their original attachment in the conversation.'),
        item('Use Chat with a SOCKS proxy', 'The desktop app includes proxy support for both WebSocket and HTTP provider connections.'),
      ]),
    ]
  ),
  release(
    '0.5.40',
    'December 3, 2026',
    ['Bookkeeping', 'Chat', 'Gmail', 'Financial reports'],
    'Match payments, review spending and steer an active chat',
    'Chat can read the relevant ledger rows for a spending question, match a batch of payment notices to existing entries and show the evidence for each match.',
    [
      group('Highlights', [
        item('Book several purchases together', 'Expense entries require a spending category and a budget tag. Chat can suggest them from past purchases, and you can edit them before approving the entries.'),
        item('Trace payments back to an email', 'Open a Gmail source to read the message. When several notices could refer to the same payment, Chat can show the possible matches for review.'),
        item('Guide or stop running work', 'Send a follow-up while Chat is working, or stop a running command. The conversation and its queue track which messages were accepted.'),
      ]),
      group('Fixed', [
        item('Resume a CSV review', 'Reopening a draft keeps the choices and errors already recorded. Transfers keep the selected source and destination accounts.'),
        item('Check financial comparisons', 'Cash-flow comparisons use distinct periods and preserve ledger precision. Historical currency conversions retain their quote dates.'),
        item('Inspect answer sources', 'Memory citations open the passage used in the answer. Approval cards keep their identity when you reopen the conversation.'),
      ]),
    ]
  ),
  release(
    '0.5.41',
    'December 3, 2026',
    ['Chat', 'Bookkeeping'],
    'Get ledger answers and review expenses in Chat',
    'Chat can read your ledger when you ask for your net worth or prepare an expense. The conversation keeps tool activity and approvals visible without repeating a thinking row between calls.',
    [
      group('Highlights', [
        item('Read balances and prepare an expense', 'Chat can use successful account and transaction lookups to answer a question or prepare a bookkeeping proposal. The lookup keeps its original evidence for inspection.'),
      ]),
      group('Changed', [
        item('Inspect tool failures on demand', 'Groups of failed calls start collapsed. Expand a group to inspect the individual errors, including when you reopen the conversation.'),
      ]),
    ]
  ),
  release(
    '0.5.45',
    'December 6, 2026',
    ['Chat', 'Accounts', 'Bookkeeping', 'Desktop'],
    'Inspect ledger results as Chat works',
    'Open a Chat tool result to see the ledger rows it returned. Follow-up questions retain the relevant conversation history, and expanding a result keeps your place in the conversation.',
    [
      group('Highlights', [
        item('Inspect results across tables', 'When a ledger query returns several tables, the preview includes rows from each table. Expand the tool activity to inspect the result behind an answer.'),
        item('Check balances in the account currency', 'Chat can read an account balance in its own currency even when a reporting-currency exchange rate is unavailable.'),
        item('Open settings in the workspace', 'Settings now opens as a workspace tab, so you can switch back to the conversation or financial view you were using.'),
      ]),
      group('Fixed', [
        item('Open a new ledger sooner', 'A fresh installation starts with the current ledger schema. Existing ledgers keep their migration and backup history.'),
        item('Download smaller Mac updates', 'Compatible installations can update by downloading the changes since the preceding release.'),
        item('Keep your desktop session across reloads', 'Your online session carries through a background service reload.'),
        item('Continue an unfinished financial question', 'Chat can finish outstanding ledger work before checking and publishing the answer.'),
      ]),
    ]
  ),
  release(
    '0.5.46',
    'December 7, 2026',
    ['Chat', 'Bookkeeping', 'Automations'],
    'Inspect what Chat actually read',
    'Completed activities show the files, spreadsheet ranges and commands used. Grouped activities include failures even when a later call succeeds.',
    [
      group('Highlights', [
        item('Open the image behind an answer', 'Image citations open the image Chat inspected. PDF attachments can be previewed again.'),
        item('Review workbook searches', 'Search details distinguish zero matches from a truncated result and retain cell-level sources.'),
        item('Continue work with skills and automations', 'Chat can read a companion skill file directly and request additional automation history when needed.'),
      ]),
    ]
  ),
]
