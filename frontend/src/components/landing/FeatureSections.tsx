import mastercardSymbolUrl from '@/assets/cards/mastercard-symbol.svg'
import { MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { AskQuestionCard } from '@/pages/ChatPage/AskQuestionCard'
import { ToolPermissionCard } from '@/pages/ChatPage/ToolPermissionCard'
import type { ToolPermissionState } from '@/pages/ChatPage/types'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { cn } from '@/lib/utils'
import { type PanInfo, animate, motion, useMotionValue } from 'framer-motion'
import { Check } from 'lucide-react'
import { startTransition, useCallback, useEffect, useRef, useState } from 'react'
import { FactSpan } from '../widgets/FactSpan'
import {
  DEMO_ASK_QUESTION,
  DEMO_BOOKING_GROUP,
  DEMO_BUDGET_FACTS,
  DEMO_BUDGET_GROUP,
  DEMO_BUDGET_VERIFICATIONS,
  DEMO_FACTS,
  DEMO_INSTALLMENT_GROUP,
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

const DIRECT_BOOKING_CHECKS = [
  'Multiple HKD entries',
  'Direct ledger posting',
  'Account and category mapped',
  'Review before approval',
] as const

const ASK_CARD_SPACING = 16
const ASK_MAX_VISIBLE_BEHIND = 2
const ASK_SCALE_STEP = 0.04
const ASK_DRAG_THRESHOLD = 50
const ASK_SCROLL_THRESHOLD = 12
const ASK_SCROLL_COOLDOWN_MS = 260
const ASK_STACK_TRANSITION = { type: 'spring', stiffness: 260, damping: 30 } as const
const ASK_DRAG_RESET_TRANSITION = { type: 'spring', stiffness: 300, damping: 30 } as const
const ASK_TOP_HEADROOM = ASK_CARD_SPACING * ASK_MAX_VISIBLE_BEHIND

type AskCardMotionTarget = {
  x: number
  y: number
  scale: number
  opacity: number
  zIndex: number
  rotateX: number
  rotateZ: number
}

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

/**
 * The bookkeeping-defaults matcher (BookkeepingDefaultsService). Every new
 * transaction is scored against your own history with fuzzy text + amount
 * similarity, and the account, category and tags are resolved *each with their
 * own confidence* — high / medium / low — derived from how strongly the top
 * candidate leads the field. It is a match, not a proposal: pre-filled for
 * review, never an action you approve. The shape below mirrors the real
 * output (top_account / top_category / suggested_tags, per-field confidence,
 * matched_terms, match_count, match_basis, per-candidate score).
 */
type MatchConfidence = 'high' | 'medium' | 'low'

const CONFIDENCE_BARS: Record<MatchConfidence, number> = { high: 3, medium: 2, low: 1 }
/** Restrained, single-step accents — emerald / amber / muted zinc. */
const CONFIDENCE_STYLE: Record<MatchConfidence, { bar: string; text: string }> = {
  high: { bar: 'bg-emerald-600/80', text: 'text-emerald-700' },
  medium: { bar: 'bg-amber-500/80', text: 'text-amber-600' },
  low: { bar: 'bg-zinc-400', text: 'text-zinc-500' },
}

function ConfidenceMeter({ level, percent }: { level: MatchConfidence; percent: number }) {
  const filled = CONFIDENCE_BARS[level]
  const style = CONFIDENCE_STYLE[level]
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="flex items-end gap-[2px]" aria-hidden>
        {[0, 1, 2].map((bar) => (
          <span
            key={bar}
            className={cn('w-[3px] rounded-[1px]', bar < filled ? style.bar : 'bg-zinc-200')}
            style={{ height: `${5 + bar * 2}px` }}
          />
        ))}
      </span>
      <span className={cn('text-[11px] tabular-nums tracking-tight', style.text)}>{percent}%</span>
    </span>
  )
}

const MATCH_FIELDS: { label: string; value: string; confidence: MatchConfidence; percent: number }[] =
  [
    { label: 'Account', value: '•••• 1638', confidence: 'high', percent: 96 },
    { label: 'Category', value: 'Food & Dining / Coffee', confidence: 'high', percent: 92 },
    { label: 'Tag', value: '#Everyday', confidence: 'medium', percent: 71 },
  ]

const MATCH_TERMS = ['starbucks', 'coffee']

const MATCH_EVIDENCE = [
  { desc: 'Starbucks · Causeway Bay', meta: 'HK$42 · Jun 2', score: '0.98' },
  { desc: 'Starbucks · Central', meta: 'HK$38 · May 27', score: '0.94' },
  { desc: 'Starbucks · Tsim Sha Tsui', meta: 'HK$45 · May 19', score: '0.91' },
]

function MatchVignette() {
  return (
    <AppWindow>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">Match</span>
        <div className="inline-flex shrink-0 items-center gap-1.5 text-[12px] font-medium leading-none text-emerald-700">
          <span className="inline-flex size-3.5 items-center justify-center rounded-full bg-emerald-600 text-white">
            <Check className="size-2.5" strokeWidth={3} aria-hidden />
          </span>
          <span>Strong match</span>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-baseline gap-x-2 gap-y-1.5">
        <span className="text-[11px] text-zinc-400 tracking-tight">Matched on</span>
        {MATCH_TERMS.map((term) => (
          <span
            key={term}
            className="text-[10px] font-mono text-zinc-500 bg-zinc-50 border border-zinc-200/70 rounded px-1.5 py-0.5 tracking-tight"
          >
            {term}
          </span>
        ))}
      </div>

      <dl className="mt-4 space-y-3">
        {MATCH_FIELDS.map((field) => (
          <div key={field.label} className="flex items-center gap-3">
            <dt className="shrink-0 text-[11px] text-zinc-400 tracking-tight w-[64px]">
              {field.label}
            </dt>
            <dd className="min-w-0 flex-1 text-[13px] text-zinc-800 tracking-tight">
              {field.label === 'Account' ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-zinc-200/70 bg-white px-1.5 py-px text-[11px] font-medium text-zinc-900">
                  <img
                    src={mastercardSymbolUrl}
                    alt=""
                    className="h-3 w-auto shrink-0"
                    draggable={false}
                  />
                  <span>{field.value}</span>
                </span>
              ) : (
                <span className="block truncate">{field.value}</span>
              )}
            </dd>
            <ConfidenceMeter level={field.confidence} percent={field.percent} />
          </div>
        ))}
      </dl>

      <div className="mt-4 pt-3.5 border-t border-zinc-100">
        <div className="text-[11px] text-zinc-400 tracking-tight mb-2.5">
          Evidence · 3 of 14 matched entries
        </div>
        <ul className="space-y-2">
          {MATCH_EVIDENCE.map((row) => (
            <li key={row.desc} className="flex items-baseline gap-3">
              <span className="min-w-0 flex-1 truncate text-[12px] text-zinc-700 tracking-tight">
                {row.desc}
              </span>
              <span className="shrink-0 text-[11px] text-zinc-400 tabular-nums tracking-tight">
                {row.meta}
              </span>
              <span className="shrink-0 w-[28px] text-right text-[11px] text-zinc-500 tabular-nums tracking-tight">
                {row.score}
              </span>
            </li>
          ))}
        </ul>
      </div>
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

function DirectBookingChecklist() {
  return (
    <ul className="space-y-2.5">
      {DIRECT_BOOKING_CHECKS.map((item) => (
        <li key={item} className="flex items-center gap-3 text-[14px] text-zinc-800">
          <Check className="size-4 shrink-0 text-vestry-accent" strokeWidth={2.5} />
          <span className="leading-none tracking-tight">{item}</span>
        </li>
      ))}
    </ul>
  )
}

const standaloneAskQuestionCard = (children: React.ReactNode) => (
  <div className="rounded-2xl border border-zinc-200/70 bg-white px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_12px_28px_-12px_rgba(0,0,0,0.12)]">
    {children}
  </div>
)

const MeasuredAskQuestionCard = ({
  onHeight,
  children,
}: {
  onHeight: (height: number) => void
  children: React.ReactNode
}) => {
  const ref = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const report = () => onHeight(el.offsetHeight)
    report()
    const ro = new ResizeObserver(report)
    ro.observe(el)
    return () => ro.disconnect()
  }, [onHeight])
  return <div ref={ref}>{standaloneAskQuestionCard(children)}</div>
}

const askQuestionItems = (): unknown[] => {
  const raw = DEMO_ASK_QUESTION.arguments.questions
  return Array.isArray(raw) ? raw : []
}

const askQuestionPermission = (question: unknown, index: number): ToolPermissionState => ({
  ...DEMO_ASK_QUESTION,
  callId: `${DEMO_ASK_QUESTION.callId}-${index + 1}`,
  arguments: {
    ...DEMO_ASK_QUESTION.arguments,
    questions: [question],
  },
})

const askQuestionTabLabel = (question: unknown, index: number): string => {
  if (!question || typeof question !== 'object' || Array.isArray(question)) {
    return `Clarification ${index + 1}`
  }
  const header = (question as Record<string, unknown>).header
  return typeof header === 'string' && header.trim() ? header : `Clarification ${index + 1}`
}

function AskQuestionStack() {
  const questions = askQuestionItems()
  const [activeIndex, setActiveIndex] = useState(0)
  const [heights, setHeights] = useState<Record<string, number>>({})
  const [isDragging, setIsDragging] = useState(false)
  const stageRef = useRef<HTMLDivElement | null>(null)
  const scrollLockedRef = useRef(false)
  const scrollCooldownRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const dragging = useRef(false)
  const dragX = useMotionValue(0)

  const total = questions.length
  const safeActive = total > 0 ? ((activeIndex % total) + total) % total : 0

  const goTo = useCallback(
    (next: number) => {
      if (total <= 0) return
      const normalizedNext = ((next % total) + total) % total
      if (normalizedNext === safeActive) return

      startTransition(() => {
        setActiveIndex(normalizedNext)
      })
    },
    [safeActive, total]
  )

  useEffect(
    () => () => {
      if (scrollCooldownRef.current) {
        clearTimeout(scrollCooldownRef.current)
      }
    },
    []
  )

  useEffect(() => {
    const stage = stageRef.current
    if (!stage || total <= 1) return

    const handleWheel = (event: WheelEvent) => {
      event.preventDefault()
      event.stopPropagation()

      if (scrollLockedRef.current) return

      const delta = Math.abs(event.deltaY) >= Math.abs(event.deltaX) ? event.deltaY : event.deltaX
      if (Math.abs(delta) < ASK_SCROLL_THRESHOLD) return

      scrollLockedRef.current = true
      goTo(delta > 0 ? safeActive + 1 : safeActive - 1)

      scrollCooldownRef.current = setTimeout(() => {
        scrollLockedRef.current = false
        scrollCooldownRef.current = null
      }, ASK_SCROLL_COOLDOWN_MS)
    }

    stage.addEventListener('wheel', handleWheel, { passive: false })
    return () => {
      stage.removeEventListener('wheel', handleWheel)
    }
  }, [goTo, safeActive, total])

  const reportHeight = useCallback((itemId: string, height: number) => {
    setHeights((current) =>
      current[itemId] === height ? current : { ...current, [itemId]: height }
    )
  }, [])

  const handleDragEnd = useCallback(
    (_e: unknown, info: PanInfo) => {
      dragging.current = false
      setIsDragging(false)

      if (info.offset.x > ASK_DRAG_THRESHOLD) {
        goTo(safeActive + 1)
      } else if (info.offset.x < -ASK_DRAG_THRESHOLD) {
        goTo(safeActive - 1)
      }
      animate(dragX, 0, ASK_DRAG_RESET_TRANSITION)
    },
    [goTo, safeActive, dragX]
  )

  const handleCardClick = useCallback(
    (index: number) => {
      if (index !== safeActive && !isDragging) {
        goTo(index)
      }
    },
    [goTo, isDragging, safeActive]
  )

  const getCardStyle = useCallback(
    (index: number): AskCardMotionTarget => {
      const offset = (((index - safeActive) % total) + total) % total
      const depth = Math.min(offset, ASK_MAX_VISIBLE_BEHIND)
      const hidden = offset > ASK_MAX_VISIBLE_BEHIND
      return {
        x: 0,
        y: ASK_TOP_HEADROOM - depth * ASK_CARD_SPACING,
        scale: 1 - depth * ASK_SCALE_STEP,
        opacity: hidden ? 0 : 1,
        zIndex: total - offset,
        rotateX: 0,
        rotateZ: 0,
      }
    },
    [safeActive, total]
  )

  if (total <= 0) return null

  if (total <= 1) {
    return standaloneAskQuestionCard(
      <AskQuestionCard
        permission={askQuestionPermission(questions[0], 0)}
        onSubmit={noop}
        onCancel={noop}
        className="rounded-none border-0"
      />
    )
  }

  const activeId = `ask-question-${safeActive}`
  const activeHeight = heights[activeId] ?? 0
  const stageHeight = activeHeight > 0 ? activeHeight + ASK_TOP_HEADROOM : undefined

  return (
    <div className="flex flex-col gap-5">
      <div
        ref={stageRef}
        className="relative"
        style={{ height: stageHeight, perspective: 1500, transition: 'height 300ms ease-out' }}
      >
        {questions.map((question, index) => {
          const target = getCardStyle(index)
          const isActive = index === safeActive
          const offset = (((index - safeActive) % total) + total) % total
          const hidden = offset > ASK_MAX_VISIBLE_BEHIND
          const itemId = `ask-question-${index}`

          return (
            <motion.div
              key={itemId}
              className="absolute inset-x-0 top-0"
              style={{
                zIndex: target.zIndex,
                transformOrigin: 'top center',
                x: isActive ? dragX : 0,
                pointerEvents: hidden ? 'none' : 'auto',
                cursor: isActive ? 'grab' : 'pointer',
                userSelect: 'none',
                transformStyle: 'preserve-3d',
              }}
              animate={target}
              transition={ASK_STACK_TRANSITION}
              drag={isActive ? 'x' : false}
              dragConstraints={{ left: 0, right: 0 }}
              dragElastic={0.2}
              whileDrag={{ cursor: 'grabbing' }}
              onDragStart={() => {
                dragging.current = true
                setIsDragging(true)
              }}
              onDragEnd={handleDragEnd}
              onClick={() => {
                handleCardClick(index)
              }}
              aria-hidden={!isActive}
            >
              <MeasuredAskQuestionCard onHeight={(height) => reportHeight(itemId, height)}>
                <AskQuestionCard
                  permission={askQuestionPermission(question, index)}
                  onSubmit={noop}
                  onCancel={noop}
                  className="rounded-none border-0"
                />
              </MeasuredAskQuestionCard>
            </motion.div>
          )
        })}
        <div
          className="absolute top-1/2 -right-16 z-[200] flex -translate-y-1/2 flex-col items-center gap-1.5"
          role="tablist"
          aria-label="Clarification questions"
        >
          {questions.map((question, index) => {
            const active = index === safeActive
            return (
              <button
                key={`ask-question-tab-${index}`}
                type="button"
                role="tab"
                aria-selected={active}
                aria-label={askQuestionTabLabel(question, index)}
                className={cn(
                  'w-1.5 rounded-full transition-all duration-300',
                  active ? 'h-5 bg-zinc-900' : 'h-1.5 bg-zinc-300 hover:bg-zinc-400'
                )}
                onClick={() => goTo(index)}
              />
            )
          })}
        </div>
      </div>
    </div>
  )
}

function AskQuestionToolShowcase() {
  return (
    <div className="w-full">
      <AskQuestionStack />
    </div>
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

export function BooksSection() {
  return (
    <section id="books" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Your books, written for you."
          sub="Built by an accountant’s rules, run by conversation. One sentence becomes a proper double-entry record — and nothing posts until you approve it."
        />

        <div className="mt-12 flex flex-col gap-5">
          <FeatureBlock
            title="Say it once. The entries are ready."
            body="A short note in chat becomes multiple pending HKD ledger entries — account, category, date and tags mapped in one pass. No currency special case, no forms, no spreadsheet cleanup."
            textFooterGap="loose"
            textFooter={
              <div className="flex flex-col gap-4">
                <UserBubble tone="paper">
                  Book last night: HK$128 ramen at Tsim Sha Tsui and HK$86 taxi home.
                </UserBubble>
                <AssistantBubble>Two HKD entries are ready for review.</AssistantBubble>
              </div>
            }
            bottomFooter={<DirectBookingChecklist />}
          >
            <div className="flex flex-col gap-5">
              <ToolPermissionCard
                proposalGroup={DEMO_BOOKING_GROUP}
                messageId={1}
                canAct
                hideActions
                compactTransactionTable
                onApproveProposalGroup={noop}
                onRejectProposalGroup={noop}
              />
            </div>
          </FeatureBlock>

          <FeatureBlock
            delay={0.03}
            layout="stack"
            title="It asks before it guesses."
            body="The same clarification surface covers everyday transactions, instalment schedules and recurring bills. Vestry asks the smallest question needed, then books the right thing."
          >
            <AskQuestionToolShowcase />
          </FeatureBlock>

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
                hideActions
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
            textFooterGap="loose"
            textFooter={
              <div className="flex flex-col gap-4">
                <UserBubble tone="paper">
                  track netflix, hk$78 a month on hsbc one from the 15th
                </UserBubble>
                <AssistantBubble>Please review the subscription.</AssistantBubble>
              </div>
            }
          >
            <div className="flex flex-col gap-5">
              <ToolPermissionCard
                proposalGroup={DEMO_SUBSCRIPTION_GROUP}
                messageId={3}
                canAct
                hideActions
                onApproveProposalGroup={noop}
                onRejectProposalGroup={noop}
                onEditProposalGroupItem={noop}
              />
            </div>
          </FeatureBlock>

          <FeatureBlock
            layout="stack-visual-first"
            title="It already knows where this goes."
            body="Every transaction is matched against your own history — so the account, category and tags arrive pre-filled. The more you book, the less you decide. It’s a match, not a guess: shown for review, never posted on its own."
          >
            <div className="w-full">
              <MatchVignette />
            </div>
          </FeatureBlock>
        </div>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Budget capability vignettes — the statistical engine behind every plan.
// Mirrors the real budget permission card chain (budgetPlan/index.tsx +
// LedgerBudgetRepository): a 6-month per-allocation distribution
// (mean / SD / CV / P75 / P90 / P95, active vs zero months), competing
// scenarios with before→target deltas and approval scope, and the monthly
// pace + historical run-out risk band. Figures match DEMO_BUDGET_GROUP and
// DEMO_APPROVAL_PACE_PLAN so the page stays internally consistent.
// ---------------------------------------------------------------------------

const BUDGET_STAT_ROWS: { label: string; value: string }[] = [
  { label: 'Mean', value: 'HK$7,100' },
  { label: 'SD', value: '±HK$1,400' },
  { label: 'P75 target', value: 'HK$7,900' },
  { label: 'P90 reserve', value: 'HK$9,100' },
  { label: 'P95 tail', value: 'HK$9,800' },
  { label: 'Sample', value: '6 of 6 mo' },
]

/** Per-category distribution — the stats panel hidden behind the (i) in chat. */
function BudgetStatsVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">Food &amp; Dining</span>
        <span className="text-[11px] text-zinc-500 tracking-tight">Variable · CV 20%</span>
      </div>
      <dl className="mt-3.5 grid grid-cols-2 gap-x-5 gap-y-2.5">
        {BUDGET_STAT_ROWS.map((row) => (
          <div key={row.label} className="flex items-baseline justify-between gap-2">
            <dt className="text-[11px] text-zinc-400 tracking-tight">{row.label}</dt>
            <dd className="text-[12px] text-zinc-800 tabular-nums tracking-tight">{row.value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 pt-3 border-t border-zinc-100">
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Target set at P75 — every figure defended against your own distribution
        </span>
      </div>
    </AppWindow>
  )
}

const BUDGET_SCENARIOS = [
  {
    name: 'Raise the cap',
    total: 'HK$36,500',
    delta: '+2,500',
    note: 'Food and travel get the room their P75 history asks for.',
  },
  {
    name: 'Reallocate inside',
    total: 'HK$36,500',
    delta: null,
    note: 'Same cap — dining rises, shopping compresses below its mean.',
  },
]

/** Competing plans, both statistically defensible — you choose one, with scope. */
function BudgetScenariosVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">
        2 plans proposed — you choose
      </div>
      <ul className="space-y-3">
        {BUDGET_SCENARIOS.map((scenario) => (
          <li key={scenario.name} className="flex flex-col gap-0.5">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[13px] text-zinc-900 tracking-tight">{scenario.name}</span>
              <span className="flex items-baseline gap-1.5 tabular-nums tracking-tight">
                {scenario.delta ? (
                  <span className="text-[11px] text-emerald-600">{scenario.delta}</span>
                ) : null}
                <span className="text-[12px] text-zinc-900">{scenario.total}</span>
              </span>
            </div>
            <span className="text-[11px] text-zinc-500 leading-snug tracking-tight">
              {scenario.note}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-3.5 pt-3 border-t border-zinc-100 flex flex-wrap items-center gap-x-2 gap-y-1.5">
        <span className="text-[11px] text-zinc-400 tracking-tight">Approve for</span>
        {['This month', 'From now onward'].map((scope) => (
          <span
            key={scope}
            className="text-[10px] text-zinc-600 bg-zinc-50 border border-zinc-200/70 rounded px-1.5 py-0.5 tracking-tight"
          >
            {scope}
          </span>
        ))}
      </div>
    </AppWindow>
  )
}

const BUDGET_PACE_TICKS = 40
const BUDGET_PACE_FILLED = Math.round(0.95 * BUDGET_PACE_TICKS)
const BUDGET_PACE_MARKER = Math.round(0.5 * BUDGET_PACE_TICKS) - 1

function BudgetPaceMiniStrip() {
  return (
    <div className="flex items-end gap-[2px]" aria-hidden>
      {Array.from({ length: BUDGET_PACE_TICKS }, (_, tick) => tick).map((tick) => {
        const isMarker = tick === BUDGET_PACE_MARKER
        const isCriticalOver = tick > BUDGET_PACE_MARKER && tick < BUDGET_PACE_FILLED
        const isFilled = tick < BUDGET_PACE_FILLED
        const color = isMarker
          ? '#f2b705'
          : isCriticalOver
            ? '#dc2626'
            : isFilled
              ? '#6dad95'
              : 'rgba(228,228,231,0.7)'
        return (
          <span
            key={`pace-tick-${tick}`}
            className="block w-[2px] rounded-full"
            style={{ height: 12, backgroundColor: color }}
          />
        )
      })}
    </div>
  )
}

/** Paced live against the month, with run-out risk scored from history. */
function BudgetRiskVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3 mb-3">
        <span className="text-[12px] font-medium tracking-tight text-zinc-900">
          June · paced live
        </span>
        <span className="text-[11px] text-zinc-400 tabular-nums tracking-tight">95% used</span>
      </div>
      <BudgetPaceMiniStrip />
      <div className="mt-3.5 space-y-2">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-[11px] text-zinc-500 tracking-tight">Pace</span>
          <span className="text-[12px] text-zinc-800 tabular-nums tracking-tight">45% over</span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-[11px] text-zinc-500 tracking-tight">Runs out</span>
          <span className="text-[12px] text-zinc-800 tabular-nums tracking-tight">~Jun 16</span>
        </div>
      </div>
      <div className="mt-3.5 pt-3 border-t border-zinc-100 flex items-center gap-2">
        <span className="w-1.5 h-1.5 rounded-full bg-rose-500/90" />
        <span className="text-[11px] text-zinc-500 tracking-tight">
          Critical · 92% run-out risk — matched across 6 of 6 past months
        </span>
      </div>
    </AppWindow>
  )
}

// ---------------------------------------------------------------------------
// Section B — Budgets you can actually keep.
// ---------------------------------------------------------------------------

export function BudgetSection() {
  return (
    <section id="budget" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Budgets you can actually keep."
          sub="Built from your own spending statistics, proposed as competing plans you choose between, and paced against the month so you always know what’s left before you commit."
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
              hideActions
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
        </div>

        <div className="mt-5 grid grid-cols-1 md:grid-cols-3 gap-5">
          <SmallTile
            title="Every target, defended by its own history."
            body="Each allocation carries six months of your spending — mean, percentiles and volatility — so no number is arbitrary, and the target sits where your own distribution puts it."
          >
            <BudgetStatsVignette />
          </SmallTile>
          <SmallTile
            delay={0.06}
            title="Two plans. You choose."
            body="From the same statistics Vestry proposes competing scenarios, not one verdict. Pick the plan that fits — for this month only, or from now onward."
          >
            <BudgetScenariosVignette />
          </SmallTile>
          <SmallTile
            delay={0.12}
            title="It has seen this month before."
            body="Spending is paced live against the month, and run-out risk is scored against how the same month behaved across your history — so the warning comes early, not late."
          >
            <BudgetRiskVignette />
          </SmallTile>
        </div>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Section — Trips priced before you book. (Example, not in nav.)
// ---------------------------------------------------------------------------

export function TripExampleSection() {
  return (
    <section id="trip" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Plans, tested before you commit."
          sub="Take a real question — ten days in Tokyo. Destination costs are researched from live sources, tested against your books as lean, base and comfort scenarios, and delivered with the working attached."
        />

        <div className="mt-12 flex flex-col gap-5">
          <FeatureBlock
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
// Section C — Answers you can trust, to the number.
// ---------------------------------------------------------------------------

export function CitationSection() {
  return (
    <section id="citation" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="Answers you can trust — to the number."
          sub="The model reasons about your money but never invents a figure. Every number in an answer is cited to the record it came from, and re-checked against your books before you read it."
        />

        <div className="mt-12 grid grid-cols-1 lg:grid-cols-2 gap-5">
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
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Section D — One question. A whole team.
// ---------------------------------------------------------------------------

export function TeamSection() {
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
