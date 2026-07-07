import proposalDemoBackgroundUrl from '@/assets/landing/solution-proposal-background.png'
import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import { motion, useScroll, useTransform } from 'framer-motion'
import { ArrowUp } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { DEMO_BOOKING_GROUP, DEMO_INSTALLMENT_GROUP, DEMO_SUBSCRIPTION_GROUP } from './mockData'

const noop = () => undefined

const SOLUTION_PROPOSAL_DEMOS = [
  {
    query: 'Book ramen 128, Uber 86, izakaya 264, convenience store 58, and coffee 36.',
    proposalGroup: DEMO_BOOKING_GROUP,
    messageId: 1,
    compactTransactionTable: true,
  },
  {
    query: 'Set up my iPhone 17 Pro as a 12-month instalment on my usual card.',
    proposalGroup: DEMO_INSTALLMENT_GROUP,
    messageId: 2,
    compactTransactionTable: false,
  },
  {
    query: 'Add Netflix at HK$78 monthly on HSBC Premier Mastercard.',
    proposalGroup: DEMO_SUBSCRIPTION_GROUP,
    messageId: 3,
    compactTransactionTable: false,
  },
] as const

function SolutionTypingPrompt({ text }: { text: string }) {
  return (
    <div className="pointer-events-none flex w-full select-none items-center gap-3 rounded-full border border-white/10 bg-zinc-950/48 py-2.5 pl-5 pr-2 text-left text-zinc-100 shadow-[0_18px_54px_-18px_rgba(0,0,0,0.75),inset_0_1px_0_rgba(255,255,255,0.12)] backdrop-blur-2xl backdrop-saturate-150">
      <span className="min-w-0 flex-1 truncate text-[15px] leading-none tracking-[-0.01em] text-zinc-100/90 md:text-[16px]">
        {text}
        <span className="ml-0.5 inline-block h-[1em] w-px -translate-y-[0.06em] animate-pulse bg-zinc-100/80 align-middle" />
      </span>
      <span className="group flex size-7 shrink-0 items-center justify-center rounded-full bg-zinc-100/90 text-zinc-800 ring-1 ring-white/50 shadow-[0_1px_3px_rgba(0,0,0,0.18)]">
        <ArrowUp size={21} strokeWidth={1.5} className="opacity-85" aria-hidden />
      </span>
    </div>
  )
}

export function SolutionProposalDemo() {
  const revealRef = useRef<HTMLElement>(null)
  const { scrollYProgress } = useScroll({
    target: revealRef,
    offset: ['start end', 'start start'],
  })
  const revealY = useTransform(scrollYProgress, [0, 0.99], ['-34%', '0%'])
  const [view, setView] = useState<
    { mode: 'input'; text: string } | { mode: 'proposal'; index: number }
  >({ mode: 'input', text: '' })

  useEffect(() => {
    let timeout: ReturnType<typeof setTimeout>
    let cancelled = false
    let index = 0
    let len = 0
    let phase: 'typing' | 'committing' | 'proposal' = 'typing'

    const schedule = (ms: number) => {
      if (cancelled) return
      timeout = setTimeout(tick, ms)
    }

    const tick = () => {
      if (cancelled) return
      const full = SOLUTION_PROPOSAL_DEMOS[index].query

      if (phase === 'typing') {
        len += 1
        setView({ mode: 'input', text: full.slice(0, len) })
        if (len >= full.length) {
          phase = 'committing'
          schedule(360)
          return
        }
        schedule(24 + Math.random() * 30)
        return
      }

      if (phase === 'committing') {
        setView({ mode: 'proposal', index })
        phase = 'proposal'
        schedule(2300)
        return
      }

      index = (index + 1) % SOLUTION_PROPOSAL_DEMOS.length
      len = 0
      setView({ mode: 'input', text: '' })
      phase = 'typing'
      schedule(520)
    }

    schedule(350)
    return () => {
      cancelled = true
      clearTimeout(timeout)
    }
  }, [])

  const completedDemo = view.mode === 'proposal' ? SOLUTION_PROPOSAL_DEMOS[view.index] : null

  return (
    <section
      ref={revealRef}
      className="landing-icomat-reveal-section relative min-h-[1080px] overflow-hidden bg-zinc-950 md:min-h-[1180px]"
    >
      <div className="pointer-events-none absolute inset-0 z-0" aria-hidden>
        <img
          src={proposalDemoBackgroundUrl}
          alt=""
          className="h-full w-full object-cover object-center opacity-70 saturate-[0.9]"
        />
        <div className="absolute inset-0 bg-zinc-950/32" />
        <div className="absolute inset-0 bg-gradient-to-b from-zinc-950/5 via-zinc-950/42 to-zinc-950/92" />
        <div className="absolute inset-0 bg-gradient-to-r from-zinc-950/38 via-transparent to-zinc-950/45" />
      </div>

      <motion.div
        className="landing-icomat-reveal-content relative z-10 flex min-h-[1080px] items-center justify-center px-6 py-20 md:min-h-[1180px]"
        style={{ y: revealY }}
      >
        {view.mode === 'input' ? (
          <motion.div
            key="solution-input"
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.24, ease: 'easeOut' }}
            className="mx-auto w-full max-w-[760px]"
          >
            <SolutionTypingPrompt text={view.text} />
          </motion.div>
        ) : completedDemo ? (
          <motion.div
            key={completedDemo.proposalGroup.group_id}
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.28, ease: 'easeOut' }}
            className="landing-proposal-glass mx-auto w-full max-w-[760px]"
          >
            <ToolPermissionCard
              proposalGroup={completedDemo.proposalGroup}
              messageId={completedDemo.messageId}
              canAct
              hideActions
              compactTransactionTable={completedDemo.compactTransactionTable}
              onApproveProposalGroup={noop}
              onRejectProposalGroup={noop}
              onEditProposalGroupItem={noop}
            />
          </motion.div>
        ) : null}
      </motion.div>
    </section>
  )
}
