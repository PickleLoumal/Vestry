import { InstallmentProgressRing } from '@/components/installments/InstallmentProgressRing'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import {
  BubbleChatIcon,
  CircleIcon,
  DashboardSpeed01Icon,
  Target02Icon,
  TransactionIcon,
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useState } from 'react'

type ChecklistItem = {
  title: string
  icon: IconSvgElement
}

const CHECKLIST_ITEMS: readonly ChecklistItem[] = [
  {
    title: 'Set your first budget',
    icon: DashboardSpeed01Icon,
  },
  {
    title: 'Create your first Goal',
    icon: Target02Icon,
  },
  {
    title: 'Record your first transaction',
    icon: TransactionIcon,
  },
  {
    title: 'Ask Vestry about your finances',
    icon: BubbleChatIcon,
  },
]

export function GettingStartedChecklist() {
  const [completedItems, setCompletedItems] = useState<ReadonlySet<string>>(() => new Set())
  const prefersReducedMotion = useReducedMotion()

  function toggleItem(title: string) {
    setCompletedItems((current) => {
      const next = new Set(current)
      if (next.has(title)) next.delete(title)
      else next.add(title)
      return next
    })
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#fbfbfc] px-6 py-12 font-sans text-zinc-950">
      <section
        className="w-full max-w-[400px] rounded-[18px] bg-white p-4 shadow-[0_0_0_1px_rgba(0,0,0,0.05),0_18px_50px_-28px_rgba(0,0,0,0.24)]"
        aria-labelledby="getting-started-title"
      >
        <div className="flex items-center justify-between gap-6 px-2 pb-3 pt-1">
          <h1
            id="getting-started-title"
            className="text-[17px] font-semibold tracking-[-0.025em] text-zinc-950"
          >
            Getting started
          </h1>
          <div className="flex shrink-0 items-center gap-2">
            <InstallmentProgressRing
              current={completedItems.size}
              total={CHECKLIST_ITEMS.length}
            />
            <span className="text-[12px] font-medium text-zinc-500">
              {completedItems.size} / {CHECKLIST_ITEMS.length}
            </span>
          </div>
        </div>

        <ol className="space-y-1" aria-label="Vestry setup checklist">
          {CHECKLIST_ITEMS.map((item) => {
            const complete = completedItems.has(item.title)
            return (
              <li key={item.title}>
                <button
                  type="button"
                  className="group grid h-12 w-full grid-cols-[28px_1fr_auto] items-center gap-3 rounded-xl px-3 text-left outline-none transition-colors hover:bg-zinc-50 focus-visible:ring-2 focus-visible:ring-zinc-300"
                  onClick={() => toggleItem(item.title)}
                  aria-pressed={complete}
                >
                  <HugeiconsIcon
                    icon={item.icon}
                    size={18}
                    strokeWidth={1.65}
                    className={complete ? 'text-zinc-300' : 'text-zinc-500'}
                    aria-hidden
                  />
                  <span className="min-w-0 truncate text-[13px] font-medium tracking-[-0.01em]">
                    <span className="relative inline-block max-w-full">
                      <span className={complete ? 'text-zinc-400' : 'text-zinc-900'}>
                        {item.title}
                      </span>
                      <motion.span
                        className="pointer-events-none absolute left-0 top-1/2 h-px bg-zinc-300"
                        initial={false}
                        animate={{ width: complete ? '100%' : '0%' }}
                        transition={{
                          duration: prefersReducedMotion ? 0 : 0.22,
                          ease: [0.22, 1, 0.36, 1],
                        }}
                        aria-hidden
                      />
                    </span>
                  </span>
                  <span className="relative size-[17px] shrink-0" aria-hidden>
                    <AnimatePresence initial={false} mode="popLayout">
                      <motion.span
                        key={complete ? 'complete' : 'incomplete'}
                        className="absolute inset-0"
                        initial={prefersReducedMotion ? false : { opacity: 0, scale: 0.55 }}
                        animate={{ opacity: 1, scale: 1 }}
                        exit={prefersReducedMotion ? undefined : { opacity: 0, scale: 0.72 }}
                        transition={{ duration: prefersReducedMotion ? 0 : 0.18 }}
                      >
                        {complete ? (
                          <span className="flex size-[17px] items-center justify-center rounded-full bg-zinc-800">
                            <HugeiconsIcon
                              icon={Tick02Icon}
                              size={11}
                              strokeWidth={2.4}
                              className="text-white"
                            />
                          </span>
                        ) : (
                          <span className="relative block size-[17px]">
                            <HugeiconsIcon
                              icon={CircleIcon}
                              size={17}
                              strokeWidth={1.45}
                              className="absolute inset-0 text-zinc-300 transition-all duration-150 group-hover:scale-75 group-hover:opacity-0"
                            />
                            <HugeiconsIcon
                              icon={ArrowRight01Icon}
                              size={15}
                              strokeWidth={1.8}
                              className="absolute left-px top-px translate-x-[-3px] text-zinc-700 opacity-0 transition-all duration-150 group-hover:translate-x-0 group-hover:opacity-100"
                            />
                          </span>
                        )}
                      </motion.span>
                    </AnimatePresence>
                  </span>
                </button>
              </li>
            )
          })}
        </ol>
      </section>
    </main>
  )
}
