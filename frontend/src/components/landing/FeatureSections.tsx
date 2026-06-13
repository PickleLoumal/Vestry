import { MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { AskQuestionCard } from '@/pages/ChatPage/AskQuestionCard'
import {
  ToolPermissionCard,
  ToolPermissionCardLookupDataProvider,
} from '@/pages/ChatPage/ToolPermissionCard'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { Check } from 'lucide-react'
import { FactSpan } from '../widgets/FactSpan'
import {
  DEMO_ASK_QUESTION,
  DEMO_BOOKING_GROUP,
  DEMO_BUDGET_FACTS,
  DEMO_BUDGET_GROUP,
  DEMO_BUDGET_VERIFICATIONS,
  DEMO_FACTS,
  DEMO_INSTALLMENT_GROUP,
  DEMO_LOOKUP_DATA,
  DEMO_MEMORY,
  DEMO_SKILL_WALL,
  DEMO_SUBSCRIPTION_GROUP,
  DEMO_VERIFICATIONS,
} from './mockData'
import { ScrollReveal } from './motion'
import {
  AppWindow,
  AssistantBubble,
  BigTile,
  FeatureBlock,
  SectionTitle,
  SmallTile,
  UserBubble,
} from './primitives'

const noop = () => undefined

const INSTALLMENT_SETUP_CHECKS = [
  'Card and category habits',
  'Monthly posting schedule',
  'Budget treatment',
  'Auto-post preference',
  'Ledger-ready entries',
] as const

// ---------------------------------------------------------------------------
// Compact vignettes — white app-windows that live inside the gray tiles.
// Every one mirrors a real product surface; none of the data is invented
// beyond the demo household used across the whole page.
// ---------------------------------------------------------------------------

/** The double gate: allow the action, then review the exact entries. */
function ApprovalGateVignette() {
  const steps = [
    { n: '1', label: 'You allow the action', detail: 'record_transaction · approved' },
    { n: '2', label: 'You review the entries', detail: '2 line items · edited 1' },
    { n: '✓', label: 'Then it posts', detail: 'journal entry #4,182' },
  ]
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3.5">
        Two approvals — nothing writes itself
      </div>
      <ul className="space-y-3">
        {steps.map((s, i) => (
          <li key={s.label} className="flex items-center gap-3">
            <span
              className={`shrink-0 w-5 h-5 rounded-full flex items-center justify-center text-[10px] tabular-nums ${
                i === 2 ? 'bg-zinc-900 text-white' : 'bg-zinc-100 text-zinc-600'
              }`}
            >
              {s.n}
            </span>
            <span className="text-[13px] text-zinc-800 tracking-tight">{s.label}</span>
            <span className="ml-auto text-[10px] font-mono text-zinc-400 tracking-tight truncate">
              {s.detail}
            </span>
          </li>
        ))}
      </ul>
    </AppWindow>
  )
}

/** Live tool-call log — the transparency surface of the chat stream. */
function ToolLogVignette() {
  const rows = [
    { call: 'get_net_worth()', result: 'HK$214,580 liquid' },
    { call: 'get_burn_rate(months=3)', result: 'HK$32,400 / mo' },
    { call: 'web_search("tokyo costs march")', result: '3 sources' },
    { call: 'Skill("travel-budget")', result: 'playbook loaded' },
  ]
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">
        Streaming live while it works
      </div>
      <ul className="space-y-2.5">
        {rows.map((r) => (
          <li key={r.call} className="flex items-baseline gap-3 min-w-0">
            <span className="shrink-0 w-1 h-1 rounded-full bg-zinc-300 translate-y-[-2px]" />
            <span className="text-[11px] font-mono text-zinc-700 tracking-tight truncate">
              {r.call}
            </span>
            <span className="ml-auto shrink-0 text-[11px] text-zinc-400 tabular-nums tracking-tight">
              {r.result}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3.5 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Every query, search and skill load — visible as it happens
        </span>
      </div>
    </AppWindow>
  )
}

/** Memory rows — reviewable, editable, deletable. */
function MemoryVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3.5">
        What Vestry knows about you
      </div>
      <ul className="space-y-3">
        {DEMO_MEMORY.map((m) => (
          <li key={m.text} className="flex items-baseline gap-3">
            <span className="shrink-0 text-[10px] text-zinc-400 tracking-tight uppercase w-[86px]">
              {m.kind}
            </span>
            <span className="text-[12px] text-zinc-700 leading-[1.55] tracking-tight">
              {m.text}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-4 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Curated overnight — every line editable, every line deletable
        </span>
      </div>
    </AppWindow>
  )
}

/** Skill chip wall — the real library ids. */
function SkillsVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">
        86 expert skills · loaded only when relevant
      </div>
      <div className="flex flex-wrap gap-1.5">
        {DEMO_SKILL_WALL.slice(0, 14).map((id) => (
          <span
            key={id}
            className="text-[10px] font-mono text-zinc-500 bg-zinc-50 border border-zinc-200/70 rounded px-1.5 py-0.5 tracking-tight"
          >
            {id}
          </span>
        ))}
        <span className="text-[10px] text-zinc-400 px-1 py-0.5 tracking-tight">+ 72 more</span>
      </div>
      <div className="mt-3.5 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Turn any skill off — the library is yours to control
        </span>
      </div>
    </AppWindow>
  )
}

/** Guardian verification table — every figure re-derived against its source record. */
const AUDIT_ROWS = [
  { value: 'HK$214,580', label: 'Liquid balance', source: 'matches get_net_worth', ok: true },
  { value: 'HK$32,400', label: 'Monthly burn', source: 'matches get_burn_rate', ok: true },
  { value: 'HK$28,900', label: 'Tokyo cost band', source: 'matches researched sources', ok: true },
  { value: 'HK$1,200', label: '“typical” hotel rate', source: 'no source record', ok: false },
]

function AuditVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3.5">
        Guardian · verifies every number
      </div>
      <ul className="divide-y divide-zinc-100">
        {AUDIT_ROWS.map((row) => (
          <li key={row.label} className="flex items-baseline gap-3 py-2.5">
            <span
              className={`shrink-0 w-1.5 h-1.5 rounded-full translate-y-[-1px] ${
                row.ok ? 'bg-emerald-600/80' : 'bg-amber-500/90'
              }`}
            />
            <span className="text-[13px] text-zinc-900 tracking-tight tabular-nums">
              {row.value}
            </span>
            <span className="text-[12px] text-zinc-500 tracking-tight truncate">{row.label}</span>
            <span className="ml-auto shrink-0 text-[11px] text-zinc-400 tracking-tight">
              {row.source}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          1 figure had no source record → flagged before it reached you
        </span>
      </div>
    </AppWindow>
  )
}

function InstallmentSetupChecklist() {
  return (
    <ul className="space-y-2.5">
      {INSTALLMENT_SETUP_CHECKS.map((item) => (
        <li key={item} className="flex items-center gap-3 text-[14px] text-zinc-800">
          <Check className="size-4 shrink-0 text-vestry-accent" strokeWidth={2.5} />
          <span className="leading-none tracking-tight">{item}</span>
        </li>
      ))}
    </ul>
  )
}

/** Cited answer — production FactSpan underlines, verified footer. */
function CitedAnswerVignette() {
  return (
    <AppWindow>
      <div className="flex justify-end mb-4">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-zinc-100 px-4 py-2.5 text-[13px] text-zinc-800 leading-[1.6] tracking-tight">
          Can I afford 10 days in Tokyo in March without touching the emergency fund?
        </div>
      </div>
      <p className="text-[13px] text-zinc-700 leading-[1.75] tracking-tight">
        Yes — comfortably. Your liquid balance is{' '}
        <FactSpan fact={DEMO_FACTS.liquid} verification={DEMO_VERIFICATIONS.liquid} /> against an
        average burn of <FactSpan fact={DEMO_FACTS.burn} verification={DEMO_VERIFICATIONS.burn} /> a
        month. A researched 10-day Tokyo budget lands around{' '}
        <FactSpan fact={DEMO_FACTS.trip} verification={DEMO_VERIFICATIONS.trip} />, which leaves
        your six-month buffer intact in every scenario tested.
      </p>
      <div className="mt-4 pt-3.5 border-t border-zinc-100 flex items-center gap-2">
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-600/80" />
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Verified — 3 of 3 figures match the books exactly
        </span>
      </div>
    </AppWindow>
  )
}

// ---------------------------------------------------------------------------
// The pipeline strip — one question flowing through four specialists.
// ---------------------------------------------------------------------------

const AGENTS = [
  {
    name: 'Scout',
    role: 'Reads the outside world.',
    sample: 'tokyo march costs · 3 sources',
  },
  {
    name: 'Quant',
    role: 'Computes from your ledger.',
    sample: 'get_burn_rate → HK$32,400 / mo',
  },
  {
    name: 'Guardian',
    role: 'Re-checks every claim.',
    sample: '3 of 3 figures verified',
  },
  {
    name: 'Strategist',
    role: 'Writes the answer you read.',
    sample: 'every figure cited to source',
  },
] as const

function PipelineStrip() {
  return (
    <ScrollReveal>
      <div className="bg-[#f4f2f0] rounded-[20px] px-6 md:px-10 py-10 md:py-12">
        <div className="max-w-[620px] mx-auto">
          <UserBubble>
            Can I afford 10 days in Tokyo in March without touching the emergency fund?
          </UserBubble>
        </div>
        <div className="flex justify-center my-5" aria-hidden>
          <div className="w-px h-7 bg-zinc-300" />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {AGENTS.map((agent, i) => (
            <ScrollReveal key={agent.name} delay={0.06 * i}>
              <div className="h-full bg-white rounded-2xl ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] p-5 flex flex-col">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-[15px] font-medium text-zinc-900 tracking-[-0.01em]">
                    {agent.name}
                  </span>
                  <span className="text-[11px] text-zinc-400 tabular-nums">0{i + 1}</span>
                </div>
                <p className="mt-1.5 text-[13px] text-zinc-700 tracking-tight flex-1">
                  {agent.role}
                </p>
                <div className="mt-4 pt-3 border-t border-zinc-100">
                  <span className="text-[11px] font-mono text-zinc-500 tracking-tight">
                    {agent.sample}
                  </span>
                </div>
              </div>
            </ScrollReveal>
          ))}
        </div>
        <ScrollReveal delay={0.2}>
          <p className="mt-6 text-center text-[12px] text-zinc-500 tracking-tight">
            Researched, computed, verified, then written — the way a family office would do it.
          </p>
        </ScrollReveal>
      </div>
    </ScrollReveal>
  )
}

// ---------------------------------------------------------------------------
// Travel scenario board (the travel-advisor toolchain, condensed).
// ---------------------------------------------------------------------------

const SCENARIOS = [
  {
    name: 'Lean',
    total: 'HK$21,400',
    buffer: '7.1 months after',
    fits: true,
    pick: false,
  },
  {
    name: 'Base',
    total: 'HK$28,900',
    buffer: '6.2 months after',
    fits: true,
    pick: true,
  },
  {
    name: 'Comfort',
    total: 'HK$36,200',
    buffer: '5.7 months after',
    fits: false,
    pick: false,
  },
]

const DEMO_APPROVAL_PACE_PLAN: BudgetPlanResponse = {
  month: '2026-06',
  source_type: 'template',
  effective_month: '2026-06',
  total_amount: 100000,
  currency: 'HKD',
  allocated_amount: 100000,
  tag_allocated_amount: 92000,
  unallocated_amount: 0,
  spent: 92000,
  remaining: 8000,
  utilization_pct: 92,
  period_start: '2026-06-01',
  period_end: '2026-06-30',
  as_of_date: '2026-06-15',
  period_day_count: 30,
  elapsed_day_count: 15,
  remaining_day_count: 15,
  period_daily_budget_amount: 3333.33,
  daily_budget_amount: 533.33,
  pace: {
    status: 'deficit',
    expected_pct: 50,
    actual_pct: 95,
    delta_pct: 45,
    reserve_amount: 0,
    deficit_amount: 45000,
    eta_date: '2026-06-16',
    eta_status: 'runs_out_before_month_end',
    historical_risk_pct: 91.7,
    historical_risk_band: 'critical',
    historical_sample_count: 6,
    historical_required_sample_count: 3,
    historical_window_months: 6,
    historical_unavailable_reason: null,
  },
  categories: [],
  tags: [],
}

function BudgetApprovalPaceCard() {
  return (
    <ScrollReveal delay={0.03}>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,0.92fr)_minmax(0,1fr)] lg:items-end">
        <div className="rounded-[20px] bg-[#f4f2f0] px-5 py-14 md:px-10 md:py-20">
          <div className="mx-auto max-w-[540px]">
            <div className="rounded-[18px] bg-white px-5 py-5 shadow-[0_18px_50px_-34px_rgba(0,0,0,0.35)] ring-1 ring-zinc-900/[0.04]">
              <div className="flex items-center justify-between gap-4 border-b border-zinc-100 pb-4">
                <div className="min-w-0">
                  <p className="truncate text-[17px] font-medium tracking-tight text-zinc-950">
                    Subscription renewal
                  </p>
                  <p className="mt-1 text-[12px] tracking-tight text-zinc-500">
                    Approve against this month's budget pace
                  </p>
                </div>
                <p className="shrink-0 text-[17px] font-normal tracking-tight text-zinc-500 tabular-nums">
                  HK$25,000
                </p>
              </div>
              <p className="mt-5 text-[24px] font-medium leading-[1.08] tracking-[-0.025em] text-zinc-950">
                Approving this bill takes committed spend to 95%.
              </p>
              <MonthlyPaceCard
                plan={DEMO_APPROVAL_PACE_PLAN}
                className="mt-5 border-transparent bg-transparent px-0 pb-0 shadow-none"
              />
            </div>
          </div>
        </div>

        <div className="lg:pb-2">
          <h3 className="text-[28px] md:text-[34px] font-medium leading-[1.08] tracking-[-0.025em] text-zinc-950 text-balance">
            Stop approving spend you'll regret.
          </h3>
          <p className="mt-4 max-w-[48ch] text-[18px] md:text-[21px] leading-[1.45] tracking-[-0.015em] text-zinc-500">
            Every approval shows what's left, what's committed, and the context you need to make
            the right call.
          </p>
        </div>
      </div>
    </ScrollReveal>
  )
}

function ScenarioVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>price out 10 days in tokyo in march — what can I actually afford?</UserBubble>
      <AppWindow>
        <div className="flex items-center gap-2.5 pb-3.5 border-b border-zinc-100">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-600/80" />
          <span className="text-[13px] font-medium tracking-tight text-zinc-900">
            Go — on the Base plan.
          </span>
          <span className="ml-auto text-[11px] text-zinc-400 tracking-tight">
            3 scenarios tested
          </span>
        </div>
        <div className="divide-y divide-zinc-100">
          {SCENARIOS.map((s) => (
            <div
              key={s.name}
              className={`py-3 flex items-baseline gap-3 ${s.pick ? '' : 'opacity-75'}`}
            >
              <span className="w-[72px] shrink-0 text-[13px] font-medium tracking-tight text-zinc-900">
                {s.name}
                {s.pick ? (
                  <span className="ml-1.5 text-[10px] font-normal text-emerald-700">✓</span>
                ) : null}
              </span>
              <span className="text-[14px] text-zinc-900 tabular-nums tracking-tight">
                {s.total}
              </span>
              <span
                className={`ml-auto shrink-0 text-[11px] tracking-tight ${
                  s.fits ? 'text-zinc-500' : 'text-amber-600'
                }`}
              >
                {s.buffer}
              </span>
            </div>
          ))}
        </div>
        <div className="pt-3 border-t border-zinc-100 flex flex-wrap gap-1.5">
          {[
            'hotel ADR · Shinjuku, March',
            'JR Pass repricing · 2026',
            'meal index · 3 sources',
          ].map((e) => (
            <span
              key={e}
              className="text-[10px] font-mono text-zinc-500 bg-zinc-50 border border-zinc-200/70 rounded px-1.5 py-0.5 tracking-tight"
            >
              {e}
            </span>
          ))}
        </div>
      </AppWindow>
    </div>
  )
}

/** Destination research, with the cost band Guardian-verified against its sources. */
function TravelResearchFooter() {
  return (
    <div className="rounded-2xl bg-white ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] p-4">
      <div className="text-[11px] text-zinc-400 tracking-tight mb-2">
        Destination research · live, not recalled
      </div>
      <p className="text-[12.5px] text-zinc-700 leading-[1.6] tracking-tight">
        A 10-day Tokyo budget researched to{' '}
        <FactSpan fact={DEMO_FACTS.trip} verification={DEMO_VERIFICATIONS.trip} /> — built from hotel
        ADR for Shinjuku in March, 2026 JR Pass repricing, and a three-source meal index.
      </p>
      <div className="mt-2.5 pt-2.5 border-t border-zinc-100 flex items-center gap-2">
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-600/80" />
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Guardian verified — the cost band matches the researched sources
        </span>
      </div>
    </div>
  )
}

/** Recovery plan — written before the trip, not after the overrun. */
function RecoveryVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">
        Recovery plan · written before you leave
      </div>
      <ul className="space-y-2.5">
        {[
          'If actuals run 15% over the Base plan…',
          'Pause the Travel piggy-bank top-up for two months',
          'Hold dining at its P50 — no austerity, just discipline',
        ].map((t, i) => (
          <li key={t} className="flex items-baseline gap-3">
            <span className="shrink-0 text-[10px] text-zinc-400 tabular-nums w-3">{i + 1}</span>
            <span className="text-[12px] text-zinc-700 leading-[1.55] tracking-tight">{t}</span>
          </li>
        ))}
      </ul>
      <div className="mt-3.5 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Six-month buffer restored by October — already computed
        </span>
      </div>
    </AppWindow>
  )
}

/** Monte Carlo mini-cone — bands, not promises. */
function ConeVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-2">
        December, simulated 10,000 times
      </div>
      <svg viewBox="0 0 280 120" className="w-full h-auto" role="img" aria-label="Projection cone">
        <line x1="10" y1="100" x2="270" y2="100" stroke="#f4f4f5" strokeWidth="1" />
        <path d="M 10 70 Q 140 60 270 22 L 270 78 Q 140 82 10 70 Z" fill="#18181b" opacity="0.07" />
        <path
          d="M 10 70 Q 140 70 270 50"
          fill="none"
          stroke="#71717a"
          strokeWidth="1.5"
          strokeDasharray="3 5"
          strokeLinecap="round"
        />
        <circle cx="10" cy="70" r="3" fill="#18181b" />
        <text x="240" y="18" fontSize="10" fill="#a1a1aa">
          P90
        </text>
        <text x="240" y="46" fontSize="10" fill="#52525b">
          P50
        </text>
        <text x="240" y="92" fontSize="10" fill="#a1a1aa">
          P10
        </text>
      </svg>
      <div className="mt-2 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          A band of outcomes — never a single confident guess
        </span>
      </div>
    </AppWindow>
  )
}

// ---------------------------------------------------------------------------
// Section A — Your books, written for you.
// ---------------------------------------------------------------------------

function BooksSection() {
  return (
    <section id="books" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Your books, written for you."
          sub="Built by an accountant’s rules, run by conversation. One sentence becomes a proper double-entry record — and nothing posts until you approve it."
        />

        <div className="mt-12 grid grid-cols-1 lg:grid-cols-2 gap-5">
          <BigTile
            title="Say it. It’s booked."
            body="A sentence in chat becomes a pending journal entry — account, category and the executed JP¥→HK$ rate, parsed in one pass. No forms, no receipt-chasing, no spreadsheet at midnight."
          >
            <div className="flex flex-col gap-5">
              <UserBubble>ichiran shibuya 5980 yen on the red card yesterday</UserBubble>
              <ToolPermissionCard
                proposalGroup={DEMO_BOOKING_GROUP}
                messageId={1}
                canAct
                compactTransactionTable
                onApproveProposalGroup={noop}
                onRejectProposalGroup={noop}
                onEditProposalGroupItem={noop}
              />
            </div>
          </BigTile>

          <BigTile
            delay={0.06}
            title="Knows what to book. Asks when it doesn’t."
            body="When a sentence is ambiguous — currency, card, date — Vestry stops and asks instead of guessing. One answer, and the entry is booked right the first time."
          >
            <div className="flex flex-col gap-5">
              <UserBubble>300 on dinner last night</UserBubble>
              <div className="bg-white rounded-2xl ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] overflow-hidden">
                <AskQuestionCard
                  permission={DEMO_ASK_QUESTION}
                  onSubmit={noop}
                  onCancel={noop}
                  className="border-0 rounded-none"
                />
              </div>
            </div>
          </BigTile>
        </div>

        <div className="mt-5 flex flex-col gap-5">
          <FeatureBlock
            title="Routine instalments, handled for you."
            body="Describe it loosely in one sentence. Let Vestry handle the tedious setup."
            textFooterGap="loose"
            textFooter={
              <div className="flex flex-col gap-4">
                <UserBubble tone="paper">
                  I bought an iPhone 17 Pro for HK$10,999 on my usual instalment card, split into 12
                  interest-free monthly payments starting today.
                </UserBubble>
                <AssistantBubble>Please review the proposal.</AssistantBubble>
              </div>
            }
            bottomFooter={<InstallmentSetupChecklist />}
          >
            <div className="flex flex-col gap-5">
              <ToolPermissionCard
                proposalGroup={DEMO_INSTALLMENT_GROUP}
                messageId={2}
                canAct
                onApproveProposalGroup={noop}
                onRejectProposalGroup={noop}
              />
            </div>
          </FeatureBlock>

          <FeatureBlock
            reverse
            delay={0.04}
            title="A recurring bill, set up in one line."
            body="No setup screen, no account to connect. Say it once and the subscription is on the books — name, price, card and billing day captured in a single pass."
          >
            <div className="flex flex-col gap-5">
              <UserBubble>track netflix, hk$78 a month on hsbc one from the 15th</UserBubble>
              <ToolPermissionCard
                proposalGroup={DEMO_SUBSCRIPTION_GROUP}
                messageId={3}
                canAct
                onApproveProposalGroup={noop}
                onRejectProposalGroup={noop}
                onEditProposalGroupItem={noop}
              />
            </div>
          </FeatureBlock>
        </div>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Section B — One question. A whole team.
// ---------------------------------------------------------------------------

function TeamSection() {
  return (
    <section id="team" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="One question. A whole team."
          sub="Every question is researched, computed, verified and then written up — each step a different specialist, all of them visible while they work."
        />

        <div className="mt-12">
          <PipelineStrip />
        </div>

        <div className="mt-5 grid grid-cols-1 lg:grid-cols-2 gap-5">
          <BigTile
            title="Every figure, underlined and cited."
            body="The model reasons about your money — it never invents a number. Each figure in the answer cites the exact record it came from; tap it to see the source."
          >
            <CitedAnswerVignette />
          </BigTile>
          <BigTile
            delay={0.06}
            title="Guardian verifies every number."
            body="Before an answer ships, Guardian re-derives every standalone figure against the record it cites. Anything it can’t tie to a source is flagged before it reaches you. For high-stakes plans, an optional second-model critic can audit the draft too."
          >
            <AuditVignette />
          </BigTile>
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            title="Memory it keeps about you."
            body="Your risk tolerance, the rent date, the goals you care about — remembered, curated overnight, and fully yours to edit."
          >
            <MemoryVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Skills it can call on."
            body="When a question needs a specialist, Vestry pulls the right playbook from a library of 86 — and tells you which one it used."
          >
            <SkillsVignette />
          </SmallTile>
          <SmallTile
            delay={0.12}
            title="You watch every step."
            body="Ledger queries, web searches, skill loads — streamed live as they happen. No black box between question and answer."
          >
            <ToolLogVignette />
          </SmallTile>
        </div>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Section C — Plans, tested before you commit.
// ---------------------------------------------------------------------------

function PlansSection() {
  return (
    <section id="plans" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Plans, tested before you commit."
          sub="Budgets, trips, what-ifs — built from researched costs and your own spending history, stress-tested against your books, and delivered with the working attached."
        />

        <div className="mt-12 flex flex-col gap-5">
          <FeatureBlock
            title="Budgets are proposed — never imposed."
            body="Ask for a budget and Vestry builds competing plans from your own spending statistics — every target defensible against its mean, P75 and P90 history. Approve one for this month or from here onward."
          >
            <ToolPermissionCard
              proposalGroup={DEMO_BUDGET_GROUP}
              messageId={4}
              canAct
              facts={DEMO_BUDGET_FACTS}
              verifiedClaims={DEMO_BUDGET_VERIFICATIONS}
              onApproveProposalGroup={noop}
              onApproveProposalGroupItem={noop}
              onRejectProposalGroup={noop}
              onRejectProposalGroupItem={noop}
              onEditProposalGroupItem={noop}
            />
          </FeatureBlock>

          <BudgetApprovalPaceCard />

          <FeatureBlock
            reverse
            delay={0.04}
            title="Trips priced before you book."
            body="Destination costs are researched from live sources — never recalled from the model’s memory — then tested as lean, base and comfort scenarios against your actual position. The plan that fails tells you exactly why."
            textFooter={<TravelResearchFooter />}
          >
            <ScenarioVignette />
          </FeatureBlock>
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            title="A plan for the month it goes over."
            body="Every trip ships with a recovery plan computed in advance — so an overrun is a step, not a spiral."
          >
            <RecoveryVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Honest about the future."
            body="Projections run thousands of simulated paths through your cash flow and report percentile bands. If the answer is uncertain, you see the uncertainty."
          >
            <ConeVignette />
          </SmallTile>
          <SmallTile
            delay={0.12}
            title="Nothing moves without you."
            body="Vestry is read-only by default. Recording anything takes two approvals — you allow the action, then review the exact entries."
          >
            <ApprovalGateVignette />
          </SmallTile>
        </div>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------

export function FeatureSections() {
  return (
    <ToolPermissionCardLookupDataProvider value={DEMO_LOOKUP_DATA}>
      <BooksSection />
      <TeamSection />
      <PlansSection />
    </ToolPermissionCardLookupDataProvider>
  )
}
