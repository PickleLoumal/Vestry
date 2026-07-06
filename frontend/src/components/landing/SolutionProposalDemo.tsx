import { ToolPermissionCard } from '@/components/tool-permission/ToolPermissionCard'
import { motion } from 'framer-motion'
import { ArrowUp } from 'lucide-react'
import { useEffect, useState } from 'react'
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
    <div className="pointer-events-none flex w-full select-none items-center gap-3 rounded-full border border-zinc-200/70 bg-white/72 py-2.5 pl-5 pr-2 text-left shadow-[0_8px_24px_rgba(0,0,0,0.045)] ring-1 ring-white/50 backdrop-blur-xl">
      <span className="min-w-0 flex-1 truncate text-[15px] leading-none tracking-[-0.01em] text-zinc-700 md:text-[16px]">
        {text}
        <span className="ml-0.5 inline-block h-[1em] w-px -translate-y-[0.06em] animate-pulse bg-zinc-700 align-middle" />
      </span>
      <span className="group flex size-7 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-white">
        <ArrowUp size={21} strokeWidth={1.5} className="opacity-90" aria-hidden />
      </span>
    </div>
  )
}

export function SolutionProposalDemo() {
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
    <div className="mt-16 flex min-h-[1080px] items-center justify-center md:min-h-[1180px]">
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
          className="mx-auto w-full max-w-[760px]"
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
    </div>
  )
}
