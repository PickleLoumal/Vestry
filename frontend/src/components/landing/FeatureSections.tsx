import appleVisionProCaseUrl from '@/assets/apple-vision-pro-case-new.png'
import cathayPacificLogoUrl from '@/assets/cathay-pacific-logo.svg'
import citationBackgroundUrl from '@/assets/landing/citation-background.png'
import shinjukuHotelRoomUrl from '@/assets/shinjuku-hotel-room.png'
import tokyoMapUrl from '@/assets/tokyo-map.png'
import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import type { CardNetwork } from '@/components/accounts/cardNetwork'
import { BudgetPaceTickStrip, MonthlyPaceCard } from '@/components/budgeting/MonthlyPaceCard'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { cn } from '@/lib/utils'
import { AskQuestionCard } from '@/pages/ChatPage/AskQuestionCard'
import { ToolPermissionCard } from '@/pages/ChatPage/ToolPermissionCard'
import type { ToolPermissionState } from '@/pages/ChatPage/types'
import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import type { AnalysisPart, FactRow, VerifiedClaim } from '@/shared/api/streaming'
import {
  Add01Icon,
  ArrowDown01Icon,
  ArrowLeft01Icon,
  ArrowRight01Icon,
  Globe02Icon,
  InformationCircleIcon,
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import {
  type PanInfo,
  animate,
  motion,
  useMotionValue,
  useScroll,
  useTransform,
} from 'framer-motion'
import { ArrowUp } from 'lucide-react'
import { type ReactNode, startTransition, useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { StructuredDocumentRenderer } from '../widgets'
import { FactHoverCard, FactSpan } from '../widgets/FactSpan'
import { DecisionModelingCarousel } from './DecisionModelingCarousel'
import {
  EDUCATION_90_CONFIDENCE_ROLLFORWARD,
  EDUCATION_BASE_LIABILITY,
  EDUCATION_FEASIBILITY,
  EDUCATION_HONEST,
  splitEducationLiabilityByCurrency,
} from './educationCapitalModel'
import {
  DEMO_ASK_QUESTION,
  DEMO_BOOKING_GROUP,
  DEMO_BUDGET_FACTS,
  DEMO_BUDGET_GROUP,
  DEMO_BUDGET_VERIFICATIONS,
  DEMO_CHECKUP_FACTS,
  DEMO_CHECKUP_MARKDOWN,
  DEMO_CHECKUP_VERIFICATIONS,
  DEMO_INSTALLMENT_GROUP,
  DEMO_MEMORY,
  DEMO_SKILL_WALL,
  DEMO_SUBSCRIPTION_GROUP,
} from './mockData'
import { ScrollReveal } from './motion'
import {
  AppWindow,
  AssistantBubble,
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
  'Ledger entries mapped',
] as const

const DIRECT_BOOKING_CHECKS = [
  'Exact merchant identification',
  'Historical category matched',
  'Payment cards auto-identified',
  'Personal ledger mapping',
  'Real-time buffer adjusted',
] as const

const ASK_CARD_SPACING = 16
const ASK_MAX_VISIBLE_BEHIND = 2
const ASK_SCALE_STEP = 0.04
const ASK_DRAG_THRESHOLD = 50
const ASK_SCROLL_THRESHOLD = 12
const ASK_SCROLL_COOLDOWN_MS = 260
const ASK_AUTOPLAY_MS = 4200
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

/**
 * The bookkeeping-defaults matcher (BookkeepingDefaultsService). Every new
 * transaction is scored against your own history with fuzzy text + amount
 * similarity, and the account, category and tags are resolved *each with their
 * own confidence* — high / medium / low — derived from how strongly the top
 * candidate leads the field. The shape below mirrors the real
 * output (top_account / top_category / suggested_tags, per-field confidence,
 * matched_terms, match_count, match_basis, per-candidate score).
 */

const MATCH_FIELDS: {
  label: string
  value: string
  confidence: MatchConfidence
  percent: number
}[] = [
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
            <HugeiconsIcon icon={Tick02Icon} size={10} strokeWidth={3} aria-hidden />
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
                <AccountCardPill
                  value={field.value}
                  network="mastercard"
                  size="sm"
                  className="gap-1 px-1.5 py-px text-[11px]"
                  logoClassName="h-3"
                />
              ) : (
                <span className="block truncate">{field.value}</span>
              )}
            </dd>
            <ConfidenceMeter level={field.confidence} percent={field.percent} />
          </div>
        ))}
      </dl>
    </AppWindow>
  )
}

function MatchEvidenceVignette() {
  return (
    <AppWindow>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">Evidence</span>
        <span className="shrink-0 text-[11px] tracking-tight text-zinc-400">
          3 of 14 matched entries
        </span>
      </div>

      <ul className="mt-4 divide-y divide-zinc-100">
        {MATCH_EVIDENCE.map((row) => (
          <li key={row.desc} className="grid grid-cols-[1fr_auto_34px] items-baseline gap-3 py-2.5">
            <span className="min-w-0 truncate text-[12px] tracking-tight text-zinc-700">
              {row.desc}
            </span>
            <span className="shrink-0 text-[11px] tabular-nums tracking-tight text-zinc-400">
              {row.meta}
            </span>
            <span className="shrink-0 text-right text-[11px] tabular-nums tracking-tight text-zinc-500">
              {row.score}
            </span>
          </li>
        ))}
      </ul>

      <div className="mt-3 border-t border-zinc-100 pt-3">
        <span className="text-[11px] tracking-tight text-zinc-500">
          Prior entries stay visible, so every mapping can be checked instead of trusted blindly.
        </span>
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

function InstallmentSetupChecklist() {
  return (
    <ul className="space-y-2.5">
      {INSTALLMENT_SETUP_CHECKS.map((item) => (
        <li key={item} className="flex items-center gap-3 text-[14px] text-zinc-800">
          <HugeiconsIcon
            icon={Tick02Icon}
            size={16}
            strokeWidth={2.5}
            className="shrink-0 text-vestry-accent"
            aria-hidden
          />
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
          <HugeiconsIcon
            icon={Tick02Icon}
            size={16}
            strokeWidth={2.5}
            className="shrink-0 text-vestry-accent"
            aria-hidden
          />
          <span className="leading-none tracking-tight">{item}</span>
        </li>
      ))}
    </ul>
  )
}

/** Bare receipt/screenshot thumbnail — used as a composer attachment chip. */
function AttachmentThumb({ variant }: { variant: 'receipt' | 'screenshot' }) {
  return (
    <div className="relative shrink-0 w-[108px] h-[108px]">
      <div className="absolute top-0 left-0 origin-top-left scale-[0.6] w-[180px] h-[180px] rounded-[24px] bg-zinc-200/40 flex items-center justify-center shadow-xs border border-zinc-200/30">
        {variant === 'receipt' ? (
          /* Tall "Item Receipt" Mockup (matching reference CleanShot) */
          <div className="w-[72px] h-[160px] overflow-hidden rounded-lg bg-white shadow-[0_3px_12px_rgba(0,0,0,0.06),0_1px_3px_rgba(0,0,0,0.04)] ring-1 ring-zinc-950/5 flex flex-col p-2.5 select-none shrink-0 text-zinc-900 justify-between">
            <div>
              {/* Header */}
              <div className="text-center font-semibold text-[6px] tracking-tight leading-none mt-1">
                Item Receipt
              </div>
              <div className="text-center font-medium text-[5px] text-[#5ebb7a] leading-none mt-1">
                RSVPay
              </div>

              {/* Item List Rows */}
              <div className="mt-5 flex flex-col gap-2.5 shrink-0">
                {/* Row 1 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[26px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[10px] rounded-full bg-zinc-100" />
                </div>
                {/* Row 2 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[30px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[12px] rounded-full bg-zinc-100" />
                </div>
                {/* Row 3 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[14px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[10px] rounded-full bg-zinc-100" />
                </div>
                {/* Row 4 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[28px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[11px] rounded-full bg-zinc-100" />
                </div>
                {/* Row 5 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[26px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[12px] rounded-full bg-zinc-100" />
                </div>
                {/* Row 6 */}
                <div className="flex justify-between items-center w-full">
                  <span className="h-[2.5px] w-[24px] rounded-full bg-zinc-100" />
                  <span className="h-[2.5px] w-[8px] rounded-full bg-zinc-100" />
                </div>
              </div>
            </div>

            <div>
              {/* Horizontal Divider */}
              <div className="h-[0.5px] bg-zinc-100 my-2 w-full shrink-0" />

              {/* Subtotal Row */}
              <div className="flex justify-between items-center w-full shrink-0">
                <span className="h-[2.5px] w-[16px] rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-[10px] rounded-full bg-zinc-100" />
              </div>

              {/* Footer centered skeletons */}
              <div className="mt-4 flex flex-col items-center gap-1 w-full shrink-0">
                <span className="h-[2px] w-[12px] rounded-full bg-zinc-100" />
                <span className="h-[1.5px] w-[20px] rounded-full bg-zinc-100/70" />
              </div>
            </div>
          </div>
        ) : (
          /* Wide "Invoice" Mockup (matching reference CleanShot) */
          <div className="w-[120px] h-[160px] overflow-hidden rounded-lg bg-white shadow-[0_3px_12px_rgba(0,0,0,0.06),0_1px_3px_rgba(0,0,0,0.04)] ring-1 ring-zinc-950/5 flex flex-col p-3.5 select-none shrink-0 text-zinc-900 justify-between">
            <div>
              {/* Top Header Left-aligned */}
              <div className="font-semibold text-[7px] tracking-tight leading-none">Invoice</div>
              <div className="font-medium text-[6px] text-[#5ebb7a] leading-none mt-1">RSVPay</div>

              {/* Horizontal Divider */}
              <div className="h-[0.5px] bg-zinc-100 mt-3 mb-2.5 w-full shrink-0" />

              {/* Upper detail skeletons */}
              <div className="flex justify-between items-center w-full shrink-0 mb-3">
                <div className="flex flex-col gap-[3px]">
                  <span className="h-[2px] w-[16px] rounded-full bg-zinc-100" />
                  <span className="h-[2px] w-[20px] rounded-full bg-zinc-100/70" />
                </div>
                <div className="flex flex-col gap-[3px] items-end">
                  <span className="h-[2px] w-[18px] rounded-full bg-zinc-100" />
                  <span className="h-[2px] w-[22px] rounded-full bg-zinc-100/70" />
                </div>
              </div>

              {/* Invoice total skeleton */}
              <div className="flex justify-between items-center w-full shrink-0 mb-3">
                <span className="h-[3px] w-[38px] rounded-full bg-zinc-100" />
                <span className="h-[3px] w-[22px] rounded-full bg-zinc-100" />
              </div>
            </div>

            <div>
              {/* Upper skeleton detail circles/blocks */}
              <div className="flex justify-between items-center w-full shrink-0 gap-3 mb-3">
                <span className="h-[2.5px] w-[24px] rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-[30px] rounded-full bg-zinc-100" />
              </div>

              {/* Left-aligned description block skeleton */}
              <div className="flex flex-col gap-1.5 w-full shrink-0">
                <span className="h-[2px] w-[36px] rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-full rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-full rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-full rounded-full bg-zinc-100" />
                <span className="h-[2.5px] w-[80%] rounded-full bg-zinc-100" />
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

/** Composer mock — attachment thumbnails over an input field and tool row. */
function ChatComposer() {
  return (
    <div className="flex flex-col items-end gap-2 w-full">
      {/* Detached floating attachment row */}
      <div className="flex flex-wrap gap-2 justify-end mr-2">
        <AttachmentThumb variant="screenshot" />
        <AttachmentThumb variant="receipt" />
      </div>

      {/* Separate user text bubble */}
      <div className="max-w-[85%] rounded-2xl rounded-br-md border border-transparent bg-card text-card-foreground shadow-[0_0_0_1px_rgba(0,0,0,0.02),0_6px_16px_rgba(0,0,0,0.025)] px-4 py-2.5 text-[14px] leading-[1.6] tracking-tight">
        Book the attached receipt and screenshot, plus last night's HK$128 ramen and HK$86 Uber.
      </div>
    </div>
  )
}

const DECISION_MODELING_CHECKS = [
  'Real-time pricing fetched',
  'Historical standards matched',
  'Cash flow runway simulated',
  'Asset allocation integrated',
  'Balance sheet impact projected',
] as const

function DecisionModelingChecklist() {
  return (
    <ul className="space-y-2.5">
      {DECISION_MODELING_CHECKS.map((item) => (
        <li key={item} className="flex items-center gap-3 text-[14px] text-zinc-800">
          <HugeiconsIcon
            icon={Tick02Icon}
            size={16}
            strokeWidth={2.5}
            className="shrink-0 text-vestry-accent"
            aria-hidden
          />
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

  useEffect(() => {
    if (total <= 1 || isDragging) return
    const id = setInterval(() => {
      goTo(safeActive + 1)
    }, ASK_AUTOPLAY_MS)
    return () => clearInterval(id)
  }, [goTo, safeActive, total, isDragging])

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
      </div>
    </div>
  )
}

function ChatInputMock({
  dark = false,
  placeholder = 'Reply to confirm the billing day, or ask a follow-up…',
}: {
  dark?: boolean
  placeholder?: string
}) {
  return (
    <div
      className={cn(
        'w-full rounded-[20px]',
        dark
          ? 'bg-zinc-900 shadow-[0_2px_8px_rgba(0,0,0,0.5),0_18px_48px_-16px_rgba(0,0,0,0.7),inset_0_0_0_1px_rgba(255,255,255,0.04),inset_0_1px_0_rgba(255,255,255,0.07)]'
          : 'border border-zinc-200/85 bg-white shadow-[0_8px_18px_-18px_rgba(0,0,0,0.18)]'
      )}
    >
      <div className="px-4 pb-1 pt-3">
        <p
          className={cn(
            'min-h-[38px] py-1 pl-1.5 text-[15px] leading-[1.5] tracking-[-0.01em]',
            dark ? 'text-zinc-500' : 'text-zinc-400'
          )}
        >
          {placeholder}
        </p>
      </div>
      <div className="flex items-center justify-between px-4 pb-3 pt-0">
        <div className="flex items-center gap-0.5">
          <span
            className={cn(
              'flex size-8 items-center justify-center rounded-full',
              dark ? 'text-zinc-500' : 'text-zinc-400'
            )}
          >
            <HugeiconsIcon icon={Add01Icon} size={20} strokeWidth={1.5} aria-hidden />
          </span>
          <span
            className={cn(
              'flex size-8 items-center justify-center rounded-full',
              dark ? 'text-zinc-500' : 'text-zinc-400'
            )}
          >
            <HugeiconsIcon icon={Globe02Icon} size={18} strokeWidth={1.5} aria-hidden />
          </span>
        </div>
        <div className="ml-1 flex items-center gap-1">
          <span
            className={cn(
              'group flex size-7 items-center justify-center rounded-full transition-colors duration-150',
              dark
                ? 'bg-zinc-100 text-zinc-900 hover:bg-white'
                : 'bg-zinc-900 text-white hover:bg-zinc-800'
            )}
          >
            <ArrowUp size={21} strokeWidth={1.5} className="opacity-90" aria-hidden />
          </span>
        </div>
      </div>
    </div>
  )
}

function AskQuestionToolShowcase() {
  return (
    <div className="flex w-full flex-col gap-5">
      <AskQuestionStack />
      <ChatInputMock />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Mention showcase — typing @ surfaces a live account picker inline.
// ---------------------------------------------------------------------------

const MENTION_ACCOUNTS: { name: string; last4: string; network: CardNetwork }[] = [
  { name: 'HSBC Premier Mastercard', last4: '4821', network: 'mastercard' },
  { name: 'Standard Chartered Visa Signature', last4: '1638', network: 'visa' },
  { name: 'Citibank PremierMiles', last4: '9920', network: 'mastercard' },
  { name: 'DBS UnionPay Platinum', last4: '7705', network: 'unionpay' },
  { name: 'BOC Great Wall Visa', last4: '5512', network: 'visa' },
]

function MentionShowcase() {
  return (
    <div className="mx-auto w-full max-w-[500px]">
      <div className="rounded-[16px] border border-zinc-200/85 bg-white px-4 py-3.5 shadow-[0_8px_18px_-18px_rgba(0,0,0,0.18)]">
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[15px] leading-[1.5] tracking-[-0.01em] text-zinc-700">
          <span>Book ramen 128</span>
          <span className="inline-flex align-middle">
            <AccountCardPill
              variant="account"
              value="Citibank PremierMiles"
              accountName="Citibank PremierMiles"
              cardLast4="9920"
              network="mastercard"
              size="sm"
              fallbackToText={false}
              className="border-0 bg-zinc-100 py-[5px] pl-1.5 pr-2 text-[0.92em] leading-none"
            />
          </span>
          <span>and uber 278 using</span>
          <span className="inline-flex items-center">
            <span className="rounded-[5px] bg-amber-400/20 px-1 py-px font-medium leading-none text-amber-700">
              @
            </span>
            <span className="ml-0.5 inline-block h-[1.05em] w-px bg-zinc-400" aria-hidden />
          </span>
        </p>
      </div>

      <div className="relative z-10 mt-2 rounded-[16px] border border-zinc-200/70 bg-white px-1.5 py-1 shadow-[0_24px_48px_-24px_rgba(0,0,0,0.18)]">
        <p className="px-3 pb-0.5 pt-1.5 text-[13px] text-zinc-400">Mention account</p>
        <ul className="flex flex-col">
          {MENTION_ACCOUNTS.map((account, index) => (
            <li key={account.name}>
              <div
                className={cn(
                  'flex items-center gap-3 rounded-[11px] px-3 py-2',
                  index === 0 && 'bg-zinc-100/80'
                )}
              >
                <span className="flex size-8 shrink-0 items-center justify-center">
                  <CardNetworkLogo
                    network={account.network}
                    surface="light"
                    tone="brand"
                    className={cn(
                      'w-auto',
                      account.network === 'mastercard'
                        ? 'h-5'
                        : account.network === 'visa'
                          ? 'h-2'
                          : 'h-4'
                    )}
                  />
                </span>
                <span className="min-w-0 flex-1 truncate text-[15px] text-zinc-800">
                  {account.name}
                </span>
                <span className="shrink-0 text-[12px] tabular-nums text-zinc-400">
                  •••• {account.last4}
                </span>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </div>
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

// Trip cost = business flights x4 (80,000) + Aman 14 nights (210,000) + 14 days
// of dining and local transport (60,000), scaled per tier. Drag = months the
// outlay delays the user's portfolio deployment / compounding pace.
const SCENARIOS = [
  {
    name: 'Comfort',
    total: '490,000',
    pick: false,
    runway: { before: '36.0 mo', after: '32.6 mo' },
    drag: '-2.4 mo',
  },
  {
    name: 'Base',
    total: '350,000',
    pick: true,
    runway: { before: '36.0 mo', after: '34.4 mo' },
    drag: '-1.2 mo',
  },
  {
    name: 'Ultra',
    total: '650,000',
    pick: false,
    runway: { before: '36.0 mo', after: '30.0 mo' },
    drag: '-4.1 mo',
  },
] as const

function ScenarioMetricDelta({
  before,
  after,
}: {
  before: string
  after: string
}) {
  return (
    <div className="flex items-baseline gap-1.5 shrink-0">
      <span className="text-[11px] text-zinc-400 tabular-nums line-through">{before}</span>
      <span className="text-[11px] text-zinc-300">→</span>
      <span className="text-[12px] font-semibold tabular-nums text-zinc-900">{after}</span>
    </div>
  )
}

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
                    Budget pace impact
                  </p>
                </div>
                <p className="shrink-0 text-[17px] font-normal tracking-tight text-zinc-500 tabular-nums">
                  HK$25,000
                </p>
              </div>
              <p className="mt-5 text-[24px] font-medium leading-[1.08] tracking-[-0.025em] text-zinc-950">
                This bill takes committed spend to 95%.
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
            See the budget impact in context.
          </h3>
          <p className="mt-4 max-w-[48ch] text-[18px] md:text-[21px] leading-[1.45] tracking-[-0.015em] text-zinc-500">
            Each recurring bill is measured against remaining room, committed spend, and month-end
            risk.
          </p>
        </div>
      </div>
    </ScrollReveal>
  )
}

function ScenarioVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>
        Model a 14-day family trip to Tokyo this June (2 adults, 2 kids) with business class flights
        and luxury suites matching our standards.
      </UserBubble>
      <TravelResearchFooter />
      <AppWindow>
        <div className="pb-3">
          <div className="text-[13px] font-semibold tracking-tight text-zinc-900">
            Optimal choice is the Base plan.
          </div>
          <p className="mt-1.5 text-[11px] leading-[1.6] text-zinc-500 tracking-tight">
            I’ve cross-referenced live Tokyo rates against your travel history. The Ultra plan (Aman
            Suite, First Class) is liquid-supported, but funding its HK$650,000 outlay by trimming
            equity would trigger an estimated HK$42,000 in capital gains tax and push your portfolio
            deployment back by 4.1 months. The Base plan at HK$350,000, funded from your accumulated
            Q2 dividends, leaves your compounding untouched—investment delay stays at 1.2 months
            while matching your Aman and Cathay business-class standards.
          </p>
        </div>
        <div
          className="relative mt-2"
          style={{
            WebkitMaskImage:
              'linear-gradient(to bottom, transparent, white 55px, white calc(100% - 55px), transparent)',
            maskImage:
              'linear-gradient(to bottom, transparent, white 55px, white calc(100% - 55px), transparent)',
          }}
        >
          <div className="divide-y divide-zinc-100">
            {SCENARIOS.map((s) => (
              <div
                key={s.name}
                className={`py-3 flex items-baseline gap-2.5 ${s.pick ? '' : 'opacity-80'}`}
              >
                <span className="inline-flex w-4 shrink-0 justify-center">
                  {s.pick ? (
                    <span className="inline-flex size-3.5 items-center justify-center rounded-full bg-emerald-600 text-white">
                      <HugeiconsIcon icon={Tick02Icon} size={8} strokeWidth={3} aria-hidden />
                    </span>
                  ) : null}
                </span>
                <span className="w-[52px] shrink-0 text-[13px] font-medium tracking-tight text-zinc-900">
                  {s.name}
                </span>
                <span className="w-[92px] shrink-0 text-[14px] text-zinc-900 tabular-nums tracking-tight">
                  <HkdAmount amount={s.total} />
                </span>
                <div className="ml-auto flex items-center gap-4 shrink-0">
                  <ScenarioMetricDelta before={s.runway.before} after={s.runway.after} />
                  <div className="flex items-center gap-1 shrink-0 text-zinc-900">
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      size={12}
                      strokeWidth={2}
                      className="text-zinc-400"
                      aria-hidden
                    />
                    <span className="text-[12px] font-semibold tabular-nums">{s.drag}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </AppWindow>
      <TravelSourcesStack />
    </div>
  )
}

/**
 * Shared match signal — the green check that shows the system pulled this
 * result from the user's own history. Placed in the same top-left position on
 * every research card so the match reads consistently across them.
 */
function MatchBadge({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] font-medium leading-none text-emerald-700">
      <span className="inline-flex size-3 items-center justify-center rounded-full bg-emerald-600 text-white">
        <HugeiconsIcon icon={Tick02Icon} size={8} strokeWidth={3} aria-hidden />
      </span>
      <span>{children}</span>
    </span>
  )
}

/** Hotel rate, price-checked live against the researched ADR. */
function HotelCheckCard() {
  return (
    <div className="flex items-start gap-4 rounded-2xl bg-white p-3 ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      <img
        src={shinjukuHotelRoomUrl}
        alt="Aman Tokyo Deluxe Suite"
        className="size-[4.75rem] shrink-0 rounded object-cover outline outline-1 outline-black/10"
        loading="lazy"
      />
      <div className="min-w-0 flex-1">
        <div className="mb-2">
          <MatchBadge>You have stayed at Aman properties 4 times</MatchBadge>
        </div>
        <div className="flex items-end justify-between gap-3">
          <div className="min-w-0">
            <div className="truncate text-[14px] font-medium tracking-tight text-zinc-900">
              Aman Tokyo
            </div>
            <div className="mt-0.5 text-[11px] tracking-tight text-zinc-400">Tokyo, Japan</div>
          </div>
          <span className="flex shrink-0 items-baseline gap-1.5">
            <span className="text-[15px] font-medium tracking-tight text-zinc-900">
              <HkdAmount amount="210,000" />
            </span>
            <span className="text-[11px] proportional-nums tracking-tight text-zinc-400">
              / 14 nights
            </span>
          </span>
        </div>
      </div>
    </div>
  )
}

/** Flight leg, boarding-pass style — the researched fare behind the trip budget. */
function FlightCheckCard() {
  // Distance (px) from the card's bottom edge up to the perforation line.
  // Static demo content, so the notch position is pinned rather than measured.
  const notchY = 54
  const notchRadius = 8
  const notchMask =
    `radial-gradient(circle ${notchRadius}px at 0 calc(100% - ${notchY}px), transparent ${notchRadius}px, #000 ${notchRadius + 0.5}px),` +
    `radial-gradient(circle ${notchRadius}px at 100% calc(100% - ${notchY}px), transparent ${notchRadius}px, #000 ${notchRadius + 0.5}px)`

  return (
    <div className="[filter:drop-shadow(0_1px_2px_rgba(0,0,0,0.04))_drop-shadow(0_8px_28px_rgba(0,0,0,0.06))]">
      <div
        className="relative rounded-[18px] border border-zinc-900/[0.06] bg-white px-4 pt-4"
        style={{
          WebkitMaskImage: notchMask,
          maskImage: notchMask,
          WebkitMaskComposite: 'source-in',
          maskComposite: 'intersect',
          paddingBottom: `${notchY + 16}px`,
        }}
      >
        <div className="flex items-start justify-between gap-5">
          <div className="min-w-0">
            <div className="text-[10px] tracking-tight text-zinc-400">Airlines</div>
            <img
              src={cathayPacificLogoUrl}
              alt="Cathay Pacific"
              className="mt-1 h-4 w-[118px] object-contain object-left"
              loading="lazy"
            />
          </div>
          <div className="shrink-0 text-right">
            <div className="text-[10px] tracking-tight text-zinc-400">Fare Type</div>
            <div className="mt-1 text-[13px] font-medium leading-none tracking-tight text-zinc-900">
              Business (x4)
            </div>
          </div>
        </div>

        {/* Leg 1: Outbound (HKG -> NRT) */}
        <div className="mt-4 flex items-end justify-between gap-3">
          <div className="min-w-[64px]">
            <div className="text-[10px] tracking-tight text-zinc-400">Wed, Jun 18</div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-zinc-950">
              08:15
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-zinc-400">HKG T1</div>
          </div>
          <div className="flex min-w-0 flex-1 items-center self-center px-1">
            <span className="h-px flex-1 border-t border-dashed border-zinc-300" aria-hidden />
            <span className="mx-2 shrink-0 text-[10px] tabular-nums tracking-tight text-zinc-500">
              5h 25m
            </span>
            <span className="h-px flex-1 border-t border-dashed border-zinc-300" aria-hidden />
          </div>
          <div className="min-w-[64px] text-right">
            <div className="text-[10px] tracking-tight text-zinc-400">Wed, Jun 18</div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-zinc-950">
              13:40
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-zinc-400">NRT T2</div>
          </div>
        </div>

        {/* Minimal leg connector */}
        <div className="my-3.5 border-t border-dashed border-zinc-100" />

        {/* Leg 2: Inbound Return (NRT -> HKG) */}
        <div className="flex items-end justify-between gap-3">
          <div className="min-w-[64px]">
            <div className="text-[10px] tracking-tight text-zinc-400">Sat, Jun 28</div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-zinc-950">
              16:25
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-zinc-400">NRT T2</div>
          </div>
          <div className="flex min-w-0 flex-1 items-center self-center px-1">
            <span className="h-px flex-1 border-t border-dashed border-zinc-300" aria-hidden />
            <span className="mx-2 shrink-0 text-[10px] tabular-nums tracking-tight text-zinc-500">
              5h 35m
            </span>
            <span className="h-px flex-1 border-t border-dashed border-zinc-300" aria-hidden />
          </div>
          <div className="min-w-[64px] text-right">
            <div className="text-[10px] tracking-tight text-zinc-400">Sat, Jun 28</div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-zinc-950">
              21:00
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-zinc-400">HKG T1</div>
          </div>
        </div>

        <div
          className="pointer-events-none absolute inset-x-4 border-t border-dashed border-zinc-200"
          style={{ bottom: `${notchY}px` }}
          aria-hidden
        />
        <div
          className="absolute inset-x-4 flex items-center gap-2 pt-3.5"
          style={{ bottom: '16px', height: `${notchY - 16}px` }}
        >
          <MatchBadge>You have flown this airline 12 times</MatchBadge>
          <span className="ml-auto flex items-baseline gap-1">
            <span className="text-[15px] font-medium tracking-tight text-zinc-900">
              <HkdAmount amount="80,000" className="proportional-nums" />
            </span>
            <span className="text-[10px] tracking-tight text-zinc-400">/ 4 pax</span>
          </span>
        </div>
      </div>
    </div>
  )
}

/** Favicon stack preview — total source count shown separately. */
const TRAVEL_SOURCE_STACK = ['booking.com', 'cathaypacific.com', 'japan-guide.com'] as const

const TRAVEL_SOURCE_COUNT = 8

/** Destination research — live price-checked cards. */
function TravelResearchFooter() {
  return (
    <div className="flex flex-col gap-3">
      <HotelCheckCard />
      <FlightCheckCard />
      <DiningTransportCard />
    </div>
  )
}

function TravelSourcesStack() {
  return (
    <div className="flex items-center gap-2 text-[11px] tracking-tight text-zinc-400">
      <div className="flex items-center">
        {TRAVEL_SOURCE_STACK.map((domain, i) => (
          <span
            key={domain}
            title={domain}
            className={`inline-flex size-4 items-center justify-center overflow-hidden rounded-full bg-white ring-1 ring-zinc-900/10 ${
              i > 0 ? '-ml-1' : ''
            }`}
            style={{ zIndex: TRAVEL_SOURCE_STACK.length - i }}
          >
            <img
              src={`https://www.google.com/s2/favicons?sz=64&domain=${domain}`}
              alt=""
              className="size-full object-cover"
              loading="lazy"
              aria-hidden
            />
          </span>
        ))}
      </div>
      {TRAVEL_SOURCE_COUNT} sources
    </div>
  )
}

/** Faint route-map backdrop — dotted itinerary lines + waypoints, decorative. */
/** Dining + local transport — itemized over a faint route-map backdrop. */
function DiningTransportCard() {
  return (
    <div className="relative flex min-h-[180px] flex-col justify-end overflow-hidden rounded-2xl bg-white ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      {/* Real Tokyo map surface — Imperial Palace + Ritz-Carlton district. */}
      <div className="pointer-events-none absolute inset-0" aria-hidden>
        <img
          src={tokyoMapUrl}
          alt=""
          className="size-full object-cover object-[center_58%] opacity-60"
          loading="lazy"
        />
      </div>
      {/* Frosted fade so the header reads cleanly over the map. */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-full bg-gradient-to-t from-white via-white/95 to-transparent" />
      <div className="relative p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[13px] font-medium tracking-tight text-zinc-900">
              Dining &amp; local transport
            </div>
            <div className="mt-1">
              <MatchBadge>Estimated from your Tokyo spend history</MatchBadge>
            </div>
          </div>
          <span className="shrink-0 flex items-baseline gap-1 text-right">
            <span className="text-[15px] font-medium tracking-tight text-zinc-900">
              <HkdAmount amount="60,000" className="proportional-nums" />
            </span>
            <span className="text-[10px] tracking-tight text-zinc-400">/ 14 days</span>
          </span>
        </div>
      </div>
    </div>
  )
}

/**
 * Hatched fill for committed / drag segments — muted zinc strokes, not semantic red.
 * Pair with a solid zinc fill for surplus / kept portions.
 */
const TICK_FILL_DRAG =
  'repeating-linear-gradient(90deg, #a1a1aa 0, #a1a1aa 1px, transparent 1px, transparent 4px)'

/** Shared track for segmented cash-flow composition bars — slight corner soften only. */
const COMPOSITION_TRACK = 'flex w-full overflow-hidden rounded-[1.5px] bg-zinc-100'

function HkdAmount({
  amount,
  className = '',
}: {
  amount: string
  className?: string
}) {
  return (
    <span
      className={cn('inline-flex items-baseline gap-1 whitespace-nowrap tabular-nums', className)}
    >
      <span>{amount}</span>
      <span className="text-[0.72em] font-normal leading-none tracking-normal opacity-70">HKD</span>
    </span>
  )
}

const hkdMAmount = (value: number) => `${(value / 1_000_000).toFixed(2)}M`
const hkdKAmount = (value: number) => `${Math.round(value / 1_000)}k`
const compactHkdM = (value: number) => <HkdAmount amount={hkdMAmount(value)} />
const compactHkdK = (value: number) => <HkdAmount amount={hkdKAmount(value)} />
const formatTableMillions = (value: number, sign = '') => `${sign}${hkdMAmount(value)}`
const formatTablePct = (value: number) => `${(value * 100).toFixed(1)}%`

const AFFORDABILITY_FACT_TIMESTAMP = '2026-06-08T09:30:00Z'

const affordabilityFact = (fact: Omit<FactRow, 'query_timestamp'>): FactRow => ({
  query_timestamp: AFFORDABILITY_FACT_TIMESTAMP,
  ...fact,
})

const AFFORDABILITY_FACTS = {
  appleReserveIntact: affordabilityFact({
    id: 'demo-afford-apple-reserve-intact',
    source: 'calc',
    kind: 'simulation',
    label: 'Liquid reserve after Apple Vision Pro purchase',
    display_value: '89.4%',
    numeric_value: 89.4,
    unit: '%',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.liquid_reserve_after_purchase_pct',
    calculation_method: 'post_spend_liquid_assets / starting_liquid_assets',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Liquid assets after purchase',
    },
  }),
  appleEmergencyCoverage: affordabilityFact({
    id: 'demo-afford-apple-emergency-coverage',
    source: 'calc',
    kind: 'simulation',
    label: 'Emergency coverage after Apple Vision Pro purchase',
    display_value: '15.1 months',
    numeric_value: 15.1,
    unit: 'months',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.post_spend_emergency_coverage_months',
    calculation_method: 'post_spend_liquid_assets / average_monthly_burn',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Emergency runway after cash drain',
    },
  }),
  appleRecoveryTime: affordabilityFact({
    id: 'demo-afford-apple-recovery-time',
    source: 'calc',
    kind: 'simulation',
    label: 'Recovery time after Apple Vision Pro purchase',
    display_value: '4.2 months',
    numeric_value: 4.2,
    unit: 'months',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.recovery_months',
    calculation_method: 'purchase_amount / monthly_savings_capacity',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Savings needed to rebuild cash',
    },
  }),
  appleConcentrationRatio: affordabilityFact({
    id: 'demo-afford-apple-concentration-ratio',
    source: 'calc',
    kind: 'ratio',
    label: 'Apple Vision Pro concentration ratio',
    display_value: '10.6%',
    numeric_value: 10.6,
    unit: '%',
    tool_name: 'quant_simulate_spending',
    field_path: 'simulation.concentration_ratio',
    calculation_method: 'expense_amount / current_net_worth',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Apple Vision Pro one-time purchase',
      basis: 'Purchase size relative to net worth',
    },
  }),
  homeSavingsRateAfter: affordabilityFact({
    id: 'demo-afford-home-savings-rate-after',
    source: 'calc',
    kind: 'ratio',
    label: 'Savings rate after home move',
    display_value: '31%',
    numeric_value: 31,
    unit: '%',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.savings_rate_pct',
    calculation_method: 'monthly_surplus_after_move / monthly_income',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Monthly cash-flow simulation',
    },
  }),
  homeFixedCostDrag: affordabilityFact({
    id: 'demo-afford-home-fixed-cost-drag',
    source: 'calc',
    kind: 'ratio',
    label: 'Fixed-cost drag after home move',
    display_value: '69%',
    numeric_value: 69,
    unit: '%',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.fixed_cost_share_pct',
    calculation_method: 'fixed_monthly_obligations / monthly_income',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Rent replaced by larger mortgage payment',
    },
  }),
  homeEmergencyRunway: affordabilityFact({
    id: 'demo-afford-home-emergency-runway',
    source: 'calc',
    kind: 'simulation',
    label: 'Emergency runway after home move',
    display_value: '3.4 months',
    numeric_value: 3.4,
    unit: 'months',
    tool_name: 'housing_affordability_simulation',
    field_path: 'simulation.after_move.emergency_runway_months',
    calculation_method: 'post_down_payment_liquid_assets / after_move_monthly_burn',
    fact_scope: 'derived',
    metadata: {
      scenario: 'Larger flat with new mortgage',
      basis: 'Reserve coverage after down payment',
    },
  }),
}

const affordabilityVerification = (fact: FactRow): VerifiedClaim => ({
  fact_id: fact.id,
  label: fact.label,
  source: fact.source as 'quant' | 'calc' | 'scout',
  display_value: fact.display_value,
  numeric_value: fact.numeric_value ?? null,
  unit: fact.unit ?? null,
  match_type: 'exact',
  confidence: 1,
  tooltip: `Matches ${fact.tool_name ?? 'calculation'} output exactly`,
})

const AFFORDABILITY_VERIFICATIONS: Record<keyof typeof AFFORDABILITY_FACTS, VerifiedClaim> = {
  appleReserveIntact: affordabilityVerification(AFFORDABILITY_FACTS.appleReserveIntact),
  appleEmergencyCoverage: affordabilityVerification(AFFORDABILITY_FACTS.appleEmergencyCoverage),
  appleRecoveryTime: affordabilityVerification(AFFORDABILITY_FACTS.appleRecoveryTime),
  appleConcentrationRatio: affordabilityVerification(AFFORDABILITY_FACTS.appleConcentrationRatio),
  homeSavingsRateAfter: affordabilityVerification(AFFORDABILITY_FACTS.homeSavingsRateAfter),
  homeFixedCostDrag: affordabilityVerification(AFFORDABILITY_FACTS.homeFixedCostDrag),
  homeEmergencyRunway: affordabilityVerification(AFFORDABILITY_FACTS.homeEmergencyRunway),
}

function AffordabilityFactSpan({ name }: { name: keyof typeof AFFORDABILITY_FACTS }) {
  return (
    <FactSpan fact={AFFORDABILITY_FACTS[name]} verification={AFFORDABILITY_VERIFICATIONS[name]} />
  )
}

function AffordabilityAnswerCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="rounded-2xl bg-white px-4 py-3.5 text-[13px] leading-[1.75] tracking-tight text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_10px_24px_rgba(0,0,0,0.055)] ring-1 ring-zinc-900/5">
      {children}
    </div>
  )
}

function AppleVisionProCheckCard() {
  return (
    <div className="rounded-2xl bg-white p-3.5 ring-1 ring-zinc-900/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      <div className="flex items-center gap-4">
        <div className="flex size-[92px] shrink-0 items-center justify-center rounded-xl bg-zinc-50">
          <img
            src={appleVisionProCaseUrl}
            alt="Apple Vision Pro"
            className="size-[78px] object-contain"
            loading="lazy"
          />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold leading-tight tracking-tight text-zinc-900">
            Apple Vision Pro
          </div>
          <div className="mt-0.5 text-[12px] tracking-tight text-zinc-400">Storage : 256GB</div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount amount="28,999" className="proportional-nums" />
            <span className="text-[11px] font-normal text-zinc-400">x2</span>
          </div>
        </div>
      </div>

      <div className="my-3 border-t border-zinc-100" />

      <div className="flex items-center justify-end gap-3">
        <div className="text-right">
          <div className="text-[10px] tracking-tight text-zinc-400">Estimate Total</div>
          <div className="mt-0.5 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount amount="57,998" className="proportional-nums" />
          </div>
        </div>
      </div>
    </div>
  )
}

const APPLE_VISION_SOURCE_STACK = ['apple.com', 'fortress.com.hk', 'price.com.hk'] as const

const APPLE_VISION_SOURCE_COUNT = 4

function SourceIconStack({
  domains,
  count,
}: {
  domains: readonly string[]
  count: number
}) {
  return (
    <div className="flex items-center gap-2 text-[11px] tracking-tight text-zinc-400">
      <div className="flex items-center">
        {domains.map((domain, i) => (
          <span
            key={domain}
            title={domain}
            className={`inline-flex size-4 items-center justify-center overflow-hidden rounded-full bg-white ring-1 ring-zinc-900/10 ${
              i > 0 ? '-ml-1' : ''
            }`}
            style={{ zIndex: domains.length - i }}
          >
            <img
              src={`https://www.google.com/s2/favicons?sz=64&domain=${domain}`}
              alt=""
              className="size-full object-cover"
              loading="lazy"
              aria-hidden
            />
          </span>
        ))}
      </div>
      {count} sources
    </div>
  )
}

function AppleVisionProSourcesStack() {
  return <SourceIconStack domains={APPLE_VISION_SOURCE_STACK} count={APPLE_VISION_SOURCE_COUNT} />
}

function RowInfoHover({ note }: { note: React.ReactNode }) {
  return (
    <button
      type="button"
      className="group/info relative inline-flex size-4 shrink-0 cursor-help items-center justify-center rounded-full text-zinc-300 transition-colors hover:text-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/10"
    >
      <HugeiconsIcon icon={InformationCircleIcon} size={12} strokeWidth={1.7} aria-hidden />
      <span
        role="tooltip"
        className="pointer-events-none absolute left-1/2 top-full z-30 mt-1.5 w-max max-w-[220px] -translate-x-1/2 rounded-md border border-zinc-200/80 bg-white px-2.5 py-1.5 text-[11px] font-normal leading-snug text-zinc-500 opacity-0 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_rgba(0,0,0,0.08)] transition-opacity duration-150 group-hover/info:opacity-100 group-focus/info:opacity-100"
      >
        {note}
      </span>
    </button>
  )
}

function AppleVisionProVignette() {
  const rows: {
    label: string
    before?: string
    after: string
    note: React.ReactNode
    money?: boolean
  }[] = [
    {
      label: 'Liquid assets',
      before: '548,000',
      after: '490,002',
      note: (
        <>
          Immediate <HkdAmount amount="57,998" /> cash drain
        </>
      ),
      money: true,
    },
    {
      label: 'Emergency coverage',
      before: '16.9 months',
      after: '15.1 months',
      note: 'Runway based on current burn rate',
    },
    {
      label: 'Net-burn runway',
      before: 'stable',
      after: 'stable',
      note: 'No monthly recurring expense added',
    },
    { label: 'Recovery time', after: '4.2 mo', note: 'Months of savings needed to restore cash' },
    {
      label: 'Concentration ratio',
      after: '10.6%',
      note: 'Two purchases as a share of current net worth',
    },
  ]

  return (
    <div className="flex flex-col gap-5">
      <UserBubble>
        I want to buy two Apple Vision Pros, one for me and one for my wife. Can we afford it?
      </UserBubble>
      <AppleVisionProCheckCard />
      <AppWindow>
        <div className="flex items-start justify-between gap-4 border-b border-zinc-100 pb-3">
          <div>
            <div className="text-[13px] font-medium tracking-tight text-zinc-900">Spend-shock</div>
          </div>
          <div className="text-right">
            <div className="text-[20px] font-medium tabular-nums tracking-tight text-zinc-950">
              <HkdAmount amount="57,998" />
            </div>
          </div>
        </div>

        {/* Reserve impact — BudgetPaceTickStrip */}
        <div className="mt-5">
          <div className="mb-2 flex items-baseline justify-between text-[11px] tracking-tight">
            <span className="font-medium text-zinc-500">Liquid reserve after purchase</span>
            <span className="tabular-nums text-zinc-400">89.4% intact</span>
          </div>
          <div className="py-1">
            <BudgetPaceTickStrip ratio={0.894} />
          </div>
          <div className="mt-2 flex items-baseline justify-between text-[10px] tracking-tight">
            <span className="text-zinc-600 tabular-nums">
              <HkdAmount amount="490,002" /> kept
            </span>
            <span className="text-zinc-400 tabular-nums">
              <HkdAmount amount="57,998" /> spent
            </span>
          </div>
        </div>

        <dl className="mt-6 divide-y divide-zinc-100 border-t border-zinc-100">
          {rows.map((row) => (
            <div key={row.label} className="flex items-baseline justify-between py-3">
              <div className="min-w-0 flex-1 pr-2">
                <dt className="flex min-w-0 items-center gap-1.5 text-[12px] font-medium text-zinc-800 tracking-tight">
                  <span className="truncate">{row.label}</span>
                  <RowInfoHover note={row.note} />
                </dt>
              </div>
              <div className="flex items-baseline gap-2 shrink-0">
                {row.before ? (
                  <>
                    <span className="text-[12px] text-zinc-400 tabular-nums line-through">
                      {row.money ? <HkdAmount amount={row.before} /> : row.before}
                    </span>
                    <span className="text-[12px] text-zinc-400">→</span>
                  </>
                ) : null}
                <span className="text-[13px] font-semibold text-zinc-900 tabular-nums">
                  {row.money ? <HkdAmount amount={row.after} /> : row.after}
                </span>
              </div>
            </div>
          ))}
        </dl>
      </AppWindow>
      <AppleVisionProSourcesStack />
    </div>
  )
}

function HomeMoveVignette() {
  const stats: {
    label: string
    before: string
    after: string
    note?: string
    meta?: { label: string; before: string; after: string }
    money?: boolean
  }[] = [
    {
      label: 'Monthly surplus',
      before: '43,500',
      after: '23,500',
      meta: { label: 'Savings rate', before: '58%', after: '31%' },
      money: true,
    },
    {
      label: 'Fixed-cost drag',
      before: '42%',
      after: '69%',
      note: 'rent replaced by a larger mortgage',
    },
    {
      label: 'Emergency runway',
      before: '12.0 mo',
      after: '3.4 mo',
      note: 'after the down-payment outlay',
    },
  ]

  return (
    <div className="flex flex-col gap-5">
      <UserBubble>Can I move to a larger flat with a new mortgage?</UserBubble>
      <AppWindow>
        <div className="flex items-start justify-between gap-4 border-b border-zinc-100 pb-4">
          <div>
            <div className="text-[13px] font-medium tracking-tight text-zinc-900">
              Monthly cash flow
            </div>
          </div>
        </div>

        {/* Where the month goes — three-segment composition, current vs post-move.
            Living (light) + Mortgage (ticked drag) + Surplus (solid dark zinc). */}
        <div className="mt-6 space-y-5">
          <div>
            <div className="mb-2 text-[11px] tracking-tight">
              <span className="text-zinc-400">Today</span>
            </div>
            <div className={`${COMPOSITION_TRACK} h-2.5`}>
              <div className="h-full bg-zinc-200" style={{ width: '42%' }} />
              <div className="h-full bg-zinc-500" style={{ width: '58%' }} />
            </div>
            <div className="mt-1.5 flex w-full text-[10px] tracking-tight text-zinc-400">
              <span className="truncate" style={{ width: '42%' }}>
                Living 42%
              </span>
              <span className="truncate text-zinc-600" style={{ width: '58%' }}>
                Surplus 58%
              </span>
            </div>
          </div>

          <div>
            <div className="mb-2 text-[11px] tracking-tight">
              <span className="font-medium text-zinc-900">After the move</span>
            </div>
            <div className={`${COMPOSITION_TRACK} h-2.5`}>
              <div className="h-full bg-zinc-200" style={{ width: '42%' }} />
              <div className="h-full" style={{ width: '27%', backgroundImage: TICK_FILL_DRAG }} />
              <div className="h-full bg-zinc-500" style={{ width: '31%' }} />
            </div>
            <div className="mt-1.5 flex w-full text-[10px] tracking-tight text-zinc-400">
              <span className="truncate" style={{ width: '42%' }}>
                Living 42%
              </span>
              <span className="truncate text-zinc-500" style={{ width: '27%' }}>
                + Mortgage 27%
              </span>
              <span className="truncate text-zinc-600" style={{ width: '31%' }}>
                Surplus 31%
              </span>
            </div>
          </div>
        </div>

        {/* The squeeze — what the move does to the future, before → after */}
        <div className="mt-7 divide-y divide-zinc-100 border-t border-zinc-100">
          {stats.map((row) => (
            <div key={row.label} className="py-3">
              <div className="flex items-baseline justify-between">
                <div className="min-w-0 flex-1 pr-2">
                  <span className="block text-[12px] font-medium tracking-tight text-zinc-800">
                    {row.label}
                  </span>
                  {row.note ? (
                    <span className="mt-0.5 block text-[11px] tracking-tight text-zinc-400">
                      {row.note}
                    </span>
                  ) : null}
                </div>
                <div className="flex shrink-0 items-baseline gap-2">
                  <span className="text-[12px] tabular-nums text-zinc-400 line-through">
                    {row.money ? <HkdAmount amount={row.before} /> : row.before}
                  </span>
                  <span className="text-[12px] text-zinc-300" aria-hidden>
                    →
                  </span>
                  <span className="text-[13px] font-semibold tabular-nums tracking-tight text-zinc-900">
                    {row.money ? <HkdAmount amount={row.after} /> : row.after}
                  </span>
                </div>
              </div>
              {row.meta ? (
                <div className="mt-1.5 flex items-baseline justify-between gap-3 text-[11px] tracking-tight">
                  <span className="text-zinc-400">{row.meta.label}</span>
                  <span className="flex shrink-0 items-baseline gap-1.5 tabular-nums">
                    <span className="text-zinc-400 line-through">{row.meta.before}</span>
                    <span className="text-zinc-300" aria-hidden>
                      →
                    </span>
                    <span className="font-semibold text-zinc-700">{row.meta.after}</span>
                  </span>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </AppWindow>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Section A — Your books, written for you.
// ---------------------------------------------------------------------------

export function BooksSection() {
  const scrollerRef = useRef<HTMLDivElement | null>(null)
  const carouselGutter = 'max(24px, calc(50% - 600px))'
  const bookCardWidth = 'min(1200px, calc(100vw - 48px))'
  // Stack-layout cards (centered, narrower content) hug their content so the
  // inner→outer padding stays consistent with the wide split-layout cards.
  const bookCardWidthNarrow = 'min(680px, calc(100vw - 48px))'
  const scrollBooks = useCallback((direction: -1 | 1) => {
    const scroller = scrollerRef.current
    if (!scroller) return
    const firstCard = scroller.querySelector<HTMLLIElement>('[data-books-card]')
    const cardStep = firstCard ? firstCard.getBoundingClientRect().width + 20 : scroller.clientWidth
    scroller.scrollBy({ left: direction * cardStep, behavior: 'smooth' })
  }, [])

  return (
    <section id="books" className="bg-white px-6 md:px-12 py-20 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle
          title="No manual bookkeeping"
          sub="No manual entries, no raw logs. Vestry translates natural language directly into structured, verified ledger entries."
        />
      </div>

      <div className="relative left-1/2 mt-12 w-screen -translate-x-1/2 overflow-hidden">
        <div
          ref={scrollerRef}
          className="overflow-x-auto scroll-smooth snap-x snap-mandatory overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
          style={{ scrollPaddingInline: carouselGutter }}
          aria-label="Bookkeeping feature cards"
        >
          <ul className="grid grid-flow-col gap-5 pb-12" style={{ paddingInline: carouselGutter }}>
            <li data-books-card className="snap-start h-full" style={{ width: bookCardWidth }}>
              <FeatureBlock
                title="Smart pattern mapping."
                body="Natural inputs are instantly mapped to your multi-account ledger structure. Vestry automatically identifies merchant patterns, category rules, and payment accounts based on your history."
                textFooterGap="loose"
                textFooter={
                  <div className="flex flex-col gap-3">
                    <ChatComposer />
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
            </li>

            <li
              data-books-card
              className="snap-start h-full"
              style={{ width: bookCardWidthNarrow }}
            >
              <FeatureBlock
                delay={0.03}
                layout="stack"
                title="Interactive validation, zero guesswork."
                body="To maintain absolute ledger integrity, Vestry never guesses or assumes when details are missing. It prompts you with targeted micro-questions to clarify splits, cards, or terms before any entry is committed."
              >
                <AskQuestionToolShowcase />
              </FeatureBlock>
            </li>

            <li data-books-card className="snap-start h-full" style={{ width: bookCardWidth }}>
              <FeatureBlock
                title="Debt and amortization schedules."
                body="Complex structures like interest-free installment loans are handled automatically. Vestry maps outstanding liabilities on your balance sheet and sets up the 12-month payment schedule from a single sentence."
                textFooterGap="loose"
                textFooter={
                  <div className="flex flex-col gap-4">
                    <UserBubble tone="paper">
                      I bought an iPhone 17 Pro for HK$10,999 on my usual instalment card, split
                      into 12 interest-free monthly payments starting today.
                    </UserBubble>
                    <AssistantBubble>
                      Split across 12 monthly payments on the instalment card.
                    </AssistantBubble>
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
            </li>

            <li data-books-card className="snap-start h-full" style={{ width: bookCardWidth }}>
              <FeatureBlock
                reverse
                delay={0.04}
                title="Subscription and commitment planning."
                body="Recurring expenses are automatically mapped to their billing cycles, card statement dates, and posting rules, locking future cash commitments onto your balance sheet."
                textFooterGap="loose"
                textFooter={
                  <div className="flex flex-col gap-4">
                    <UserBubble tone="paper">
                      I subscribed to Netflix today for HK$78 per month.
                    </UserBubble>
                    <AssistantBubble>
                      Netflix matched to HSBC Premier Mastercard and a monthly billing cycle.
                    </AssistantBubble>
                  </div>
                }
              >
                <ToolPermissionCard
                  proposalGroup={DEMO_SUBSCRIPTION_GROUP}
                  messageId={3}
                  canAct
                  hideActions
                  onApproveProposalGroup={noop}
                  onRejectProposalGroup={noop}
                />
              </FeatureBlock>
            </li>

            <li
              data-books-card
              className="snap-start h-full"
              style={{ width: bookCardWidthNarrow }}
            >
              <FeatureBlock
                layout="stack-visual-first"
                title="Continuous improvement, built into your books."
                body="Vestry learns from your spending patterns, flags mismatches, and sharpens account, category, and tag mappings over time."
              >
                <div className="w-full">
                  <MatchVignette />
                </div>
              </FeatureBlock>
            </li>

            <li
              data-books-card
              className="snap-start h-full"
              style={{ width: bookCardWidthNarrow }}
            >
              <FeatureBlock
                layout="stack-visual-first"
                delay={0.04}
                title="Evidence trails for every match."
                body="The historical entries behind each suggestion stay separate and inspectable, so you can see exactly why Vestry chose an account, category, or tag."
              >
                <div className="w-full">
                  <MatchEvidenceVignette />
                </div>
              </FeatureBlock>
            </li>

            <li
              data-books-card
              className="snap-start h-full"
              style={{ width: bookCardWidthNarrow }}
            >
              <FeatureBlock
                layout="stack"
                delay={0.05}
                title="Mention any account, mid-sentence."
                body="Type @ to pull up a live picker of your cards and accounts. Vestry resolves the exact ledger target inline, so every entry posts to the right place — no menus, no ambiguity."
              >
                <MentionShowcase />
              </FeatureBlock>
            </li>
          </ul>
        </div>

        <div
          className="mx-auto flex max-w-[1200px] justify-end gap-3 px-0"
          style={{ paddingInline: carouselGutter }}
        >
          <button
            type="button"
            onClick={() => scrollBooks(-1)}
            className="inline-flex size-11 items-center justify-center rounded-full bg-zinc-100 text-zinc-500 transition hover:bg-zinc-200 hover:text-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15"
            aria-label="Previous bookkeeping card"
          >
            <HugeiconsIcon icon={ArrowLeft01Icon} size={20} strokeWidth={2.25} aria-hidden />
          </button>
          <button
            type="button"
            onClick={() => scrollBooks(1)}
            className="inline-flex size-11 items-center justify-center rounded-full bg-zinc-100 text-zinc-500 transition hover:bg-zinc-200 hover:text-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/15"
            aria-label="Next bookkeeping card"
          >
            <HugeiconsIcon icon={ArrowRight01Icon} size={20} strokeWidth={2.25} aria-hidden />
          </button>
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
// scenarios with before→target deltas and scope, and the monthly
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
        <span className="text-[13px] font-medium tracking-tight text-zinc-900">
          Food &amp; Dining
        </span>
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

/** Competing plans, both statistically defensible, with scope. */
function BudgetScenariosVignette() {
  return (
    <AppWindow>
      <div className="text-[11px] text-zinc-400 tracking-tight mb-3">Two statistical scenarios</div>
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
        <span className="text-[11px] text-zinc-400 tracking-tight">Scope</span>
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

type EducationFundingColumn = {
  year: number
  tag?: string
  highlight?: boolean
  hkdK12: number
  usdUniversity: number
  totalOutflow: number
  openingBalance: number
  topUp: number
  capitalAfterOutflow: number
  stageReturn: number
  growth: number
  closingBalance: number
}

const EDUCATION_FUNDING_COLUMNS: EducationFundingColumn[] = [
  { year: 2026, tag: 'Start' },
  { year: 2029, tag: 'Two in HKIS' },
  { year: 2038, tag: 'Transition' },
  { year: 2042, tag: 'Peak outflow', highlight: true },
  { year: 2045, tag: 'B final' },
].map((column) => {
  const totalOutflow = EDUCATION_BASE_LIABILITY[column.year]
  const rollForward = EDUCATION_90_CONFIDENCE_ROLLFORWARD.find((row) => row.year === column.year)
  const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(column.year, totalOutflow)
  const openingBalance = rollForward?.opening ?? 0
  const topUp = rollForward?.contribution ?? 0
  const capitalAfterOutflow = Math.max(0, openingBalance + topUp - totalOutflow)
  const growth = rollForward?.growth ?? 0

  return {
    ...column,
    hkdK12: hkdVal,
    usdUniversity: usdVal,
    totalOutflow,
    openingBalance,
    topUp,
    capitalAfterOutflow,
    stageReturn: capitalAfterOutflow > 0 ? growth / capitalAfterOutflow : 0,
    growth,
    closingBalance: rollForward?.closing ?? 0,
  }
})

const EDUCATION_EXPENSE_DETAIL = Object.keys(EDUCATION_BASE_LIABILITY)
  .map(Number)
  .reduce(
    (acc, year) => {
      const totalOutflow = EDUCATION_BASE_LIABILITY[year]
      const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalOutflow)
      return {
        hkdK12: acc.hkdK12 + hkdVal,
        usdUniversity: acc.usdUniversity + usdVal,
        nominalTotal: acc.nominalTotal + totalOutflow,
      }
    },
    { hkdK12: 0, usdUniversity: 0, nominalTotal: 0 }
  )

const EDUCATION_SOURCE_STACK = [
  'hkis.edu.hk',
  'collegeboard.org',
  'jpmorgan.com',
  'vanguard.com',
] as const

const EDUCATION_SOURCE_COUNT = 8

function EducationSourcesStack() {
  return <SourceIconStack domains={EDUCATION_SOURCE_STACK} count={EDUCATION_SOURCE_COUNT} />
}

const EDUCATION_FUNDING_LINES: {
  label: string
  focus?: boolean
  strong?: boolean
  cell: (column: EducationFundingColumn) => ReactNode
}[] = [
  {
    label: 'Total outflow',
    focus: true,
    cell: (column) => formatTableMillions(column.totalOutflow),
  },
  { label: 'HKD K-12', cell: (column) => formatTableMillions(column.hkdK12) },
  {
    label: 'USD university',
    cell: (column) => (column.usdUniversity ? formatTableMillions(column.usdUniversity) : '—'),
  },
  {
    label: 'Opening capital',
    cell: (column) => formatTableMillions(column.openingBalance),
  },
  {
    label: 'Top-up',
    cell: (column) => (column.topUp ? formatTableMillions(column.topUp, '+') : '—'),
  },
  {
    label: 'Capital after outflow',
    cell: (column) => formatTableMillions(column.capitalAfterOutflow),
  },
  {
    label: 'Stage return μ',
    cell: (column) => formatTablePct(column.stageReturn),
  },
  {
    label: 'Investment growth',
    cell: (column) => (column.growth ? formatTableMillions(column.growth, '+') : '—'),
  },
  {
    label: 'Closing balance',
    strong: true,
    cell: (column) => formatTableMillions(column.closingBalance),
  },
]

function EducationExpenseDetailCard() {
  return (
    <div className="rounded-2xl bg-white p-3.5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)] ring-1 ring-zinc-900/5">
      <div className="flex items-center gap-4">
        <div className="flex size-[92px] shrink-0 items-center justify-center rounded-xl bg-zinc-50">
          <div className="flex h-[58px] w-[64px] items-end gap-1.5" aria-hidden>
            <span className="h-[18px] flex-1 rounded-sm bg-zinc-300" />
            <span className="h-[28px] flex-1 rounded-sm bg-zinc-300" />
            <span className="h-[38px] flex-1 rounded-sm bg-zinc-500" />
            <span className="h-[54px] flex-1 rounded-sm bg-zinc-900" />
          </div>
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold leading-tight tracking-tight text-zinc-900">
            Education ladder
          </div>
          <div className="mt-0.5 text-[12px] tracking-tight text-zinc-400">
            HKIS K-12 + US university
          </div>
          <div className="mt-1.5 flex items-baseline justify-between gap-2 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount
              amount={hkdMAmount(EDUCATION_HONEST.realPresentValue)}
              className="proportional-nums"
            />
            <span className="text-[11px] font-normal text-zinc-400">
              {EDUCATION_HONEST.horizonStart}–{EDUCATION_HONEST.horizonEnd}
            </span>
          </div>
        </div>
      </div>

      <div className="my-3 border-t border-zinc-100" />

      <div className="space-y-2 text-[11px] tracking-tight">
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-zinc-500">HKIS K-12 nominal bills</span>
          <span className="font-medium tabular-nums text-zinc-900">
            <HkdAmount amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.hkdK12)} />
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-zinc-500">US university nominal bills</span>
          <span className="font-medium tabular-nums text-zinc-900">
            <HkdAmount amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.usdUniversity)} />
          </span>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-end gap-3 border-t border-zinc-100 pt-3">
        <div className="text-right">
          <div className="text-[10px] tracking-tight text-zinc-400">Nominal outflow total</div>
          <div className="mt-0.5 text-[15px] font-medium proportional-nums tracking-tight text-zinc-900">
            <HkdAmount
              amount={hkdMAmount(EDUCATION_EXPENSE_DETAIL.nominalTotal)}
              className="proportional-nums"
            />
          </div>
        </div>
      </div>
    </div>
  )
}

function EducationLiabilityMiniFigure() {
  const years = Object.keys(EDUCATION_BASE_LIABILITY)
    .map(Number)
    .sort((a, b) => a - b)
  const max = Math.max(...years.map((year) => EDUCATION_BASE_LIABILITY[year]))
  const width = 360
  const height = 118
  const padTop = 10
  const padBottom = 20
  const gap = 3
  const barWidth = (width - (years.length - 1) * gap) / years.length
  const plotHeight = height - padTop - padBottom
  const labelYears = new Set([2026, 2038, 2042, 2045])

  return (
    <div className="mt-5">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full"
        role="img"
        aria-label="Multi-currency education outflow from 2026 to 2045"
      >
        {years.map((year, index) => {
          const totalValue = EDUCATION_BASE_LIABILITY[year]
          const x = index * (barWidth + gap)
          const isPeak = year === EDUCATION_HONEST.peakYear
          const { hkdVal, usdVal } = splitEducationLiabilityByCurrency(year, totalValue)
          const hkdHeight = (hkdVal / max) * plotHeight
          const usdHeight = (usdVal / max) * plotHeight

          return (
            <g key={year}>
              {hkdVal > 0 ? (
                <rect
                  x={x}
                  y={padTop + plotHeight - hkdHeight}
                  width={barWidth}
                  height={hkdHeight}
                  rx={1}
                  className="fill-zinc-300"
                />
              ) : null}
              {usdVal > 0 ? (
                <rect
                  x={x}
                  y={padTop + plotHeight - hkdHeight - usdHeight}
                  width={barWidth}
                  height={usdHeight}
                  rx={1}
                  className={isPeak ? 'fill-zinc-800' : 'fill-zinc-500'}
                />
              ) : null}
              {labelYears.has(year) ? (
                <text
                  x={x + barWidth / 2}
                  y={height - 7}
                  textAnchor="middle"
                  className={cn('fill-zinc-400 text-[8px]', isPeak && 'fill-zinc-700')}
                >
                  {`'${String(year).slice(2)}`}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[9px] tracking-tight text-zinc-400">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-300" aria-hidden />
          HKD K-12
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-500" aria-hidden />
          USD university
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-[2px] bg-zinc-800" aria-hidden />
          Peak 2042
        </span>
      </div>
    </div>
  )
}

function EducationFundingTable() {
  return (
    <div className="mt-5">
      <div className="-mx-1 overflow-x-auto">
        <table className="w-full min-w-[360px] border-collapse text-right text-[11px] tabular-nums">
          <thead>
            <tr className="border-b border-zinc-200">
              <th className="py-1.5 pl-3 pr-2 text-left" aria-hidden />
              {EDUCATION_FUNDING_COLUMNS.map((column) => (
                <th
                  key={column.year}
                  className={cn('px-1.5 py-1.5 font-medium', column.highlight && 'bg-zinc-50')}
                >
                  {column.tag ? (
                    <span className="block text-[9px] font-normal tracking-tight text-zinc-400">
                      {column.tag}
                    </span>
                  ) : null}
                  <span className="text-zinc-600">{`'${String(column.year).slice(2)}`}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {EDUCATION_FUNDING_LINES.map((line) => (
              <tr
                key={line.label}
                className={cn(
                  line.focus
                    ? 'bg-zinc-50 font-semibold text-zinc-950'
                    : line.strong
                      ? 'font-semibold text-zinc-900'
                      : 'text-zinc-600'
                )}
              >
                <td
                  className={cn(
                    'whitespace-nowrap py-1.5 pl-3 pr-2 text-left font-normal',
                    line.focus ? 'text-zinc-900' : 'text-zinc-500'
                  )}
                >
                  {line.label}
                </td>
                {EDUCATION_FUNDING_COLUMNS.map((column) => (
                  <td
                    key={column.year}
                    className={cn(
                      'px-1.5 py-1.5',
                      column.highlight && !line.focus && 'bg-zinc-50/60'
                    )}
                  >
                    {line.cell(column)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function EducationGoalVignette() {
  return (
    <div className="flex flex-col gap-5">
      <UserBubble>
        I have 9.6M set aside today. If I need to cover HKIS K-12 and US university, how should I
        plan it?
      </UserBubble>

      <EducationExpenseDetailCard />

      <AppWindow>
        <EducationLiabilityMiniFigure />
        <EducationFundingTable />
      </AppWindow>
      <EducationSourcesStack />
    </div>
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
          sub="Built from your own spending statistics, modeled as competing monthly caps, and paced against the month so the risk shows up early."
        />

        <div className="mt-12 flex flex-col gap-5">
          <FeatureBlock
            title="Budgets built with professional statistics."
            body="Vestry builds budget options from your own spending statistics — more than a simple average."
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
            title="Competing statistical scenarios."
            body="From the same spending distribution, Vestry models alternate caps with a concrete basis for each scenario."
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
// Section — Affordability scenarios. (Example, not in nav.)
// ---------------------------------------------------------------------------

export function TripExampleSection() {
  return (
    <section id="trip" className="bg-white px-6 py-20 md:px-12 md:py-28">
      <div className="max-w-[1200px] mx-auto">
        <SectionTitle title="Guided by numbers, not your emotion." />
      </div>

      <DecisionModelingCarousel>
        <FeatureBlock
          title="Stress-test discretionary decisions against your capital momentum."
          body="Discretionary outlays are rarely isolated events. A major commitment, like a family vacation, is a direct pull on your portfolio's compounding momentum. Vestry maps these outlays against your actual capital call schedules and tax liabilities. Instead of guessing, you see the true opportunity cost on your net worth before making the commitment."
          bottomFooter={<DecisionModelingChecklist />}
        >
          <ScenarioVignette />
        </FeatureBlock>

        <FeatureBlock
          title="Model long-term plans as dated liabilities."
          body="A long-term plan is not a single savings number. Vestry turns multi-decade goals—from education ladders to retirement and family trusts—into dated cash flow schedules, checks what is funded today, prices the required annual top-up, and shows how much confidence each contribution level buys across the entire horizon."
          afterTitle={
            <Link
              to="/research#education-funding-methodology"
              className="group inline-flex w-fit items-center gap-2 rounded-md text-[13px] font-medium tracking-tight text-vestry-accent underline decoration-vestry-accent/40 underline-offset-4 transition-colors hover:decoration-vestry-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-vestry-accent/40"
            >
              See how we came up with this result
              <span aria-hidden className="transition-transform group-hover:translate-x-0.5">
                →
              </span>
            </Link>
          }
          textFooter={
            <AffordabilityAnswerCard>
              This long-term plan is workable, but not automatic. The family has{' '}
              {compactHkdM(EDUCATION_HONEST.earmarked)} set aside against a{' '}
              {compactHkdM(EDUCATION_HONEST.realPresentValue)} present-value liability ladder. The
              required yearly top-up is about {compactHkdK(EDUCATION_FEASIBILITY.requiredLevel)},
              while affordable capacity is about {compactHkdK(EDUCATION_FEASIBILITY.affordable)}.
              That is why φ ≈ 1.30 means roughly 30% room above the line.
            </AffordabilityAnswerCard>
          }
          reverse
          delay={0.03}
        >
          <EducationGoalVignette />
        </FeatureBlock>

        <FeatureBlock
          title="One-time purchases face a spend-shock test."
          body="A major one-time purchase is not judged like groceries. Vestry tests post-spend emergency coverage, net-burn runway, recovery months, and concentration ratio before calling it affordable, to protect your long-term wealth trajectory."
          textFooter={
            <AffordabilityAnswerCard>
              Yes, you can afford it, but only as a contained one-time shock. After the purchase,
              liquid reserves still show <AffordabilityFactSpan name="appleReserveIntact" /> intact
              and emergency coverage remains at{' '}
              <AffordabilityFactSpan name="appleEmergencyCoverage" />. The main tradeoff is
              recovery: the purchase is <AffordabilityFactSpan name="appleConcentrationRatio" /> of
              current net worth and takes <AffordabilityFactSpan name="appleRecoveryTime" /> to
              rebuild. Buy them only if the next two months do not already need that cash.
            </AffordabilityAnswerCard>
          }
          reverse
          delay={0.04}
        >
          <AppleVisionProVignette />
        </FeatureBlock>

        <FeatureBlock
          title="Moving home gets the balance-sheet version."
          body="A home move includes the down payment, closing costs, mortgage payment, fixed-cost share, debt-service load, net cash flow, and reserve coverage. The judgment is about monthly drag, not just cash on hand."
          textFooter={
            <AffordabilityAnswerCard>
              Not yet. The move still leaves monthly surplus, but the quality of that surplus gets
              weaker: savings rate falls to <AffordabilityFactSpan name="homeSavingsRateAfter" />,
              fixed costs take <AffordabilityFactSpan name="homeFixedCostDrag" /> of income, and
              emergency runway compresses to <AffordabilityFactSpan name="homeEmergencyRunway" />.
              The decision is not blocked forever; it needs either a lower mortgage payment, a
              larger cash reserve, or a higher income floor before the move is comfortable.
            </AffordabilityAnswerCard>
          }
          delay={0.08}
        >
          <HomeMoveVignette />
        </FeatureBlock>
      </DecisionModelingCarousel>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Citation spotlight — a dimmed wall of verified answer behind one bright,
// pinned citation source card. Mirrors the production chat surface: the
// background is the real StructuredDocumentRenderer answer; the foreground
// is a static blow-up of a single FactSpan source popover.
// ---------------------------------------------------------------------------

const SPOTLIGHT_ANSWER_PARTS: AnalysisPart[] = [{ type: 'text', text: DEMO_CHECKUP_MARKDOWN }]

// Local typographic scale-down so the chat surface reads as a dense background
// document rather than the 16px production size. Colours are inverted to light
// because the spotlight wall is a dark surface (the renderer ships dark text).
const SPOTLIGHT_ANSWER_TYPOGRAPHY = [
  '[&>div]:!text-[13px] [&>div]:!leading-[1.55]',
  '[&_p]:!text-[13px] [&_p]:!leading-[1.55] [&_p]:!mb-2.5 [&_p]:!text-zinc-300',
  '[&_li]:!text-[13px] [&_li]:!leading-[1.55] [&_li]:!text-zinc-300',
  '[&_ul]:!my-2.5 [&_ol]:!my-2.5 [&_ul]:!space-y-1.5 [&_ol]:!space-y-1.5',
  '[&_h1]:!text-[18px] [&_h1]:!mb-3 [&_h1]:!text-white',
  '[&_h2]:!text-[14px] [&_h2]:!mt-5 [&_h2]:!mb-2 [&_h2]:!text-zinc-100',
  '[&_h3]:!text-[13px] [&_h3]:!mt-4 [&_h3]:!mb-2 [&_h3]:!text-zinc-200',
  '[&_strong]:!text-white',
  '[&_table]:!my-3 [&_td]:!py-1.5 [&_td]:!text-[12.5px] [&_td]:!text-zinc-300 [&_th]:!py-1.5 [&_th]:!text-zinc-400',
  '[&_thead]:!border-white/10 [&_tr]:!border-white/10',
  '[&_button]:!text-zinc-200',
].join(' ')

const SPOTLIGHT_STATIC_CARDS = [
  {
    factId: 'liquid',
    className: 'left-[-210px] top-[48px] scale-100',
  },
  {
    factId: 'invested',
    className: 'right-[-178px] top-[156px] scale-100',
  },
  {
    factId: 'fitness_3m',
    className: 'left-[96px] top-[486px] scale-100',
  },
] as const

const spotlightVerificationByFactId = new Map(
  DEMO_CHECKUP_VERIFICATIONS.map((verification) => [verification.fact_id, verification])
)

const LEDGER_ADVANTAGE_POINTS = [
  {
    title: 'Complete context',
    body: 'Vestry consolidates financial facts, goals, account roles, and tax rules into a single ledger state, giving the model clear and complete boundaries.',
  },
  {
    title: 'Efficient prompts',
    body: 'The ledger isolates only the facts relevant to the current task. This minimizes prompt clutter and hallucination risks, while avoiding the cost of sending years of raw transaction history to the model.',
  },
  {
    title: 'Deterministic validation',
    body: 'Model outputs must compile directly into ledger operations. These operations then pass through deterministic validation checks to enforce permissions, resolve conflicts, and maintain audit integrity.',
  },
  {
    title: 'Persistent context',
    body: 'Vestry logs the context of every financial decision, capturing the underlying assumptions, why you accepted or ignored recommendations, and how multi-step plans should run.',
  },
  {
    title: 'Scale without runaway costs',
    body: 'As the ledger and decision history grow, the platform optimizes task routing, context reuse, and model selection. This structure makes the system more reliable over time, without causing token usage and compute costs to spike.',
  },
] as const

function SpotlightStaticHoverCards() {
  return (
    <div className="pointer-events-none absolute inset-0 z-20 hidden lg:block" aria-hidden>
      {SPOTLIGHT_STATIC_CARDS.map((card) => {
        const fact = DEMO_CHECKUP_FACTS.find((item) => item.id === card.factId)
        if (!fact) return null

        return (
          <div key={card.factId} className={cn('absolute origin-top-left', card.className)}>
            <FactHoverCard
              fact={fact}
              verification={spotlightVerificationByFactId.get(card.factId)}
              tone="glass"
              className="w-[252px]"
            />
          </div>
        )
      })}
    </div>
  )
}

export function CitationSpotlightSection() {
  const revealRef = useRef<HTMLElement>(null)
  const { scrollYProgress } = useScroll({
    target: revealRef,
    offset: ['start end', 'start start'],
  })
  const revealY = useTransform(scrollYProgress, [0, 0.99], ['-34%', '0%'])

  return (
    <section
      ref={revealRef}
      id="citation"
      data-landing-nav-theme="dark"
      className="landing-icomat-reveal-section relative overflow-hidden bg-zinc-950 px-6 pb-32 pt-52 md:px-12 md:pb-44 md:pt-72 lg:pt-80"
    >
      <div className="pointer-events-none absolute inset-0 z-0" aria-hidden>
        <img
          src={citationBackgroundUrl}
          alt=""
          className="h-full w-full object-cover object-top opacity-70 saturate-[0.9]"
        />
        <div className="absolute inset-0 bg-zinc-950/32" />
        <div className="absolute inset-0 bg-gradient-to-b from-zinc-950/5 via-zinc-950/42 to-zinc-950/92" />
        <div className="absolute inset-0 bg-gradient-to-r from-zinc-950/38 via-transparent to-zinc-950/45" />
      </div>
      <motion.div
        className="landing-icomat-reveal-content relative z-10 w-full"
        style={{ y: revealY }}
      >
        <ScrollReveal y={32} delay={0.1} className="relative mx-auto max-w-[760px]">
          {/* The real answer surface in full — no chrome, sitting directly on the
              black section. Its FactSpan numbers carry their own source popovers,
              so hovering any figure reveals its citation. */}
          <div className="relative">
            <div
              className="relative max-h-[760px] overflow-hidden"
              style={{
                WebkitMaskImage:
                  'linear-gradient(to bottom, transparent 0, black 56px, black calc(100% - 56px), transparent 100%)',
                maskImage:
                  'linear-gradient(to bottom, transparent 0, black 56px, black calc(100% - 56px), transparent 100%)',
              }}
            >
              <div className={SPOTLIGHT_ANSWER_TYPOGRAPHY}>
                <StructuredDocumentRenderer
                  parts={SPOTLIGHT_ANSWER_PARTS}
                  facts={DEMO_CHECKUP_FACTS}
                  verifiedClaims={DEMO_CHECKUP_VERIFICATIONS}
                  factHoverTone="dark"
                />
              </div>
            </div>
            <SpotlightStaticHoverCards />
          </div>
        </ScrollReveal>

        <ScrollReveal y={34} delay={0.06} className="mx-auto mt-24 max-w-[760px] md:mt-32">
          <p className="mb-3 text-[14px] font-medium leading-none text-zinc-500">
            The difference
          </p>
          <p className="text-[20px] font-semibold leading-[1.18] text-zinc-500 md:text-[24px]">
            <span className="text-zinc-300">Ledger-native design.</span> Because Vestry is built on
            the ledger, numbers are never just floating figures. They move through your workflow as
            active facts with their source attached, not as unlinked values.
          </p>
        </ScrollReveal>

        <ScrollReveal
          y={36}
          delay={0.08}
          className="mx-auto mt-32 grid w-full gap-14 md:mt-44 md:max-w-[calc(100%_-_288px)] md:grid-cols-[0.9fr_1fr] md:gap-24 lg:gap-36"
        >
          <div className="max-w-[500px]">
            <p className="text-[18px] font-semibold leading-tight text-zinc-300 md:text-[20px]">
              Our advantage
            </p>
            <h2 className="mt-6 text-[40px] font-semibold leading-[0.95] text-zinc-200 text-balance md:text-[60px] lg:text-[72px]">
              Ledger-native Intelligence
            </h2>
            <p className="mt-8 text-[20px] font-semibold leading-[1.1] text-zinc-400 md:text-[24px]">
              By treating accounts, assets, tax identities, and decision histories as structured
              objects, the platform creates a bounded financial state space for AI models. This
              setup ensures that while the model works within a safe, structured arena, all
              simulation and execution remain strictly deterministic.
            </p>
          </div>

          <div className="max-w-[660px] md:justify-self-end md:pt-1">
            <div className="space-y-9">
              {LEDGER_ADVANTAGE_POINTS.map((point) => (
                <div key={point.title}>
                  <h3 className="text-[20px] font-semibold leading-none text-zinc-200 md:text-[22px]">
                    {point.title}
                  </h3>
                  <p className="mt-2 text-[19px] font-semibold leading-[1.06] text-zinc-500 md:text-[21px]">
                    {point.body}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </ScrollReveal>
      </motion.div>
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
