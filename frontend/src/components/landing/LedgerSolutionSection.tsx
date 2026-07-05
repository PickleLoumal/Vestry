import solutionCardBackgroundUrl from '@/assets/landing/solution-card-background.png'
import { AccountCardPill } from '@/components/accounts/AccountCardPill'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import type { CardNetwork } from '@/components/accounts/cardNetwork'
import { ConfidenceMeter, type MatchConfidence } from '@/components/common'
import { cn } from '@/lib/utils'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type PanInfo, animate, motion, useMotionValue } from 'framer-motion'
import { type ReactNode, startTransition, useCallback, useEffect, useRef, useState } from 'react'
import { SolutionProposalDemo } from './SolutionProposalDemo'
import { DEMO_ASK_QUESTION } from './mockData'
import { ScrollReveal } from './motion'
import { AppWindow } from './primitives'

const ASK_CARD_SPACING = 16
const ASK_MAX_VISIBLE_BEHIND = 2
const ASK_SCALE_STEP = 0.04
const ASK_DRAG_THRESHOLD = 50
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
  {
    date: 'Jun 2',
    desc: 'Starbucks · Causeway Bay',
    tag: '#Everyday',
    account: '•••• 1638',
    amount: 'HK$42',
  },
  {
    date: 'May 27',
    desc: 'Starbucks · Central',
    tag: '#Everyday',
    account: '•••• 1638',
    amount: 'HK$38',
  },
  {
    date: 'May 19',
    desc: 'Starbucks · Tsim Sha Tsui',
    tag: '#Everyday',
    account: '•••• 1638',
    amount: 'HK$45',
  },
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
            className="rounded bg-zinc-50 px-1.5 py-px font-mono text-[10px] tracking-tight text-zinc-500"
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
          <li
            key={row.desc}
            className="grid grid-cols-[42px_1fr_auto_auto] items-baseline gap-2 py-2.5"
          >
            <span className="shrink-0 text-[11px] tabular-nums tracking-tight text-zinc-400">
              {row.date}
            </span>
            <span className="flex min-w-0 items-baseline gap-1.5">
              <span className="min-w-0 truncate text-[12px] tracking-tight text-zinc-900">
                {row.desc}
              </span>
              <span className="shrink-0 rounded bg-zinc-50 px-1.5 py-px font-mono text-[10px] tracking-tight text-zinc-500">
                {row.tag}
              </span>
            </span>
            <AccountCardPill
              value={row.account}
              network="mastercard"
              size="xs"
              className="border-0 bg-zinc-50 text-zinc-500"
              logoClassName="h-2"
            />
            <span className="shrink-0 text-[11px] tabular-nums tracking-tight text-zinc-400">
              {row.amount}
            </span>
          </li>
        ))}
      </ul>
    </AppWindow>
  )
}

function MatchContainerShowcase() {
  return (
    <div className="mx-auto flex w-full max-w-[500px] flex-col gap-3">
      <MatchVignette />
      <MatchEvidenceVignette />
    </div>
  )
}

const standaloneAskQuestionCard = (children: ReactNode) => (
  <div className="rounded-2xl border border-zinc-200/70 bg-white px-5 py-5 shadow-[0_1px_2px_rgba(0,0,0,0.03),0_12px_28px_-12px_rgba(0,0,0,0.12)]">
    {children}
  </div>
)

const MeasuredAskQuestionCard = ({
  onHeight,
  children,
}: {
  onHeight: (height: number) => void
  children: ReactNode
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

type LandingAskQuestionItem = (typeof DEMO_ASK_QUESTION.arguments.questions)[number]

const askQuestionItems = (): LandingAskQuestionItem[] => DEMO_ASK_QUESTION.arguments.questions

function StaticAskQuestionCard({
  question,
  className,
}: {
  question: LandingAskQuestionItem
  className?: string
}) {
  return (
    <div className={cn('rounded-none border-0 bg-white', className)}>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-[12px] font-medium leading-none tracking-normal text-zinc-500">
            {question.header}
          </p>
          <h3 className="mt-2 text-[17px] font-medium leading-tight tracking-tight text-zinc-950">
            {question.question}
          </h3>
        </div>
        <span className="shrink-0 rounded-full bg-zinc-100 px-2 py-1 text-[10px] font-medium leading-none tracking-normal text-zinc-500">
          Clarify
        </span>
      </div>
      <ol className="mt-4 space-y-2">
        {question.options.map((option, index) => (
          <li
            key={option.label}
            className="flex gap-3 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-3"
          >
            <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-white text-[10px] font-medium text-zinc-500 ring-1 ring-zinc-200">
              {String.fromCharCode(65 + index)}
            </span>
            <span className="min-w-0">
              <span className="block text-[13px] font-medium leading-snug tracking-tight text-zinc-900">
                {option.label}
              </span>
              <span className="mt-1 block text-[12px] leading-snug tracking-tight text-zinc-500">
                {option.description}
              </span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  )
}

function AskQuestionStack() {
  const questions = askQuestionItems()
  const [activeIndex, setActiveIndex] = useState(0)
  const [heights, setHeights] = useState<Record<string, number>>({})
  const [isDragging, setIsDragging] = useState(false)
  const stageRef = useRef<HTMLDivElement | null>(null)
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
      <StaticAskQuestionCard question={questions[0]} className="rounded-none border-0" />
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
                <StaticAskQuestionCard question={question} className="rounded-none border-0" />
              </MeasuredAskQuestionCard>
            </motion.div>
          )
        })}
      </div>
    </div>
  )
}

function AskQuestionToolShowcase() {
  return (
    <div className="mx-auto w-full max-w-[500px]">
      <AskQuestionStack />
    </div>
  )
}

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

function SolutionItem({
  title,
  children,
}: {
  title: string
  children: ReactNode
}) {
  return (
    <div className="flex flex-col">
      <div
        className="flex h-[580px] items-center justify-center overflow-hidden rounded-[24px] bg-zinc-100 bg-cover bg-center p-5 shadow-[0_20px_60px_rgba(24,24,27,0.06)] md:p-6"
        style={{ backgroundImage: `url(${solutionCardBackgroundUrl})` }}
      >
        <div className="w-full min-w-0">{children}</div>
      </div>
      <div className="mt-5">
        <h3 className="text-[18px] font-semibold leading-[1.08] tracking-[-0.01em] text-zinc-400 md:text-[20px]">
          {title}
        </h3>
      </div>
    </div>
  )
}

export function LedgerSolutionSection() {
  return (
    <section id="vestry-solution" className="bg-white px-6 py-24 md:px-10 md:py-32">
      <ScrollReveal>
        <h2 className="max-w-[18ch] text-[38px] font-semibold leading-[0.98] tracking-[-0.02em] text-zinc-950 text-balance md:text-[52px] lg:text-[clamp(52px,3.8vw,68px)]">
          <span className="block">The Vestry</span>
          <span className="block">solution</span>
        </h2>

        <div className="mt-14 grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          <SolutionItem title="Learn and match from your history.">
            <MatchContainerShowcase />
          </SolutionItem>

          <SolutionItem title="Ask to clarify vague commands.">
            <AskQuestionToolShowcase />
          </SolutionItem>

          <SolutionItem title="Mention any account inline.">
            <MentionShowcase />
          </SolutionItem>
        </div>

        <SolutionProposalDemo />
      </ScrollReveal>
    </section>
  )
}
