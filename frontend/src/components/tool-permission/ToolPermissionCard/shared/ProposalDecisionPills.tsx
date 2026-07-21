import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { Children, type ComponentProps, type ReactNode } from 'react'

import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'

const PILL_LAYOUT_EASE = [0.23, 1, 0.32, 1] as const

export function ProposalDecisionPills({
  children,
  outcome = null,
  animateOutcome = true,
  approvedContent,
  rejectedContent,
}: {
  children: ReactNode
  outcome?: 'approved' | 'rejected' | null
  animateOutcome?: boolean
  approvedContent?: ReactNode
  rejectedContent?: ReactNode
}) {
  const prefersReducedMotion = useReducedMotion()
  const [rejectAction, approveAction] = Children.toArray(children)
  const layoutDuration = prefersReducedMotion ? 0.18 : 0.38
  const approved = outcome === 'approved'
  const rejected = outcome === 'rejected'
  const shouldAnimateOutcome = outcome !== null && animateOutcome
  const outcomeDelay = shouldAnimateOutcome ? (prefersReducedMotion ? 0.04 : 0.1) : 0

  return (
    <motion.div
      data-slot="proposal-decision-pills"
      className="mt-2 grid h-8 w-full"
      initial={false}
      animate={{
        gridTemplateColumns: approved ? '0fr 1fr' : rejected ? '1fr 0fr' : '1fr 1fr',
        columnGap: outcome ? 0 : 8,
      }}
      transition={{ duration: shouldAnimateOutcome ? layoutDuration : 0, ease: PILL_LAYOUT_EASE }}
    >
      <motion.div
        className="min-w-0 overflow-hidden rounded-full"
        initial={false}
        animate={{
          opacity: approved ? 0 : 1,
          x: approved && !prefersReducedMotion ? -6 : 0,
          scale: approved ? 0.98 : 1,
        }}
        transition={{
          duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.12 : 0.18) : 0,
          ease: PILL_LAYOUT_EASE,
        }}
        aria-hidden={approved}
      >
        <AnimatePresence initial={false} mode="popLayout">
          {rejected ? (
            <motion.output
              key="rejected"
              aria-label="Rejected"
              data-slot="proposal-rejected-bar"
              className="flex h-8 w-full items-center justify-center gap-1.5 rounded-full bg-zinc-100 text-[12px] font-medium text-zinc-600 shadow-[0_1px_2px_rgba(24,24,27,0.04),0_4px_12px_rgba(24,24,27,0.04)]"
              initial={
                shouldAnimateOutcome
                  ? { opacity: 0, scale: prefersReducedMotion ? 1 : 0.995 }
                  : false
              }
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.995 }}
              transition={{
                duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.12 : 0.2) : 0,
                delay: outcomeDelay,
                ease: PILL_LAYOUT_EASE,
              }}
            >
              {rejectedContent}
            </motion.output>
          ) : (
            <motion.div
              key="reject"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{
                duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.1 : 0.16) : 0,
                ease: PILL_LAYOUT_EASE,
              }}
            >
              {rejectAction}
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>

      <motion.div
        className="relative h-8 min-w-0 overflow-hidden rounded-full"
        initial={false}
        animate={{
          opacity: rejected ? 0 : 1,
          x: rejected && !prefersReducedMotion ? 6 : 0,
          scale: rejected ? 0.98 : 1,
        }}
        transition={{
          duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.12 : 0.18) : 0,
          ease: PILL_LAYOUT_EASE,
        }}
        aria-hidden={rejected}
      >
        <AnimatePresence initial={false} mode="popLayout">
          {approved ? (
            <motion.output
              key="approved"
              aria-label="Approved"
              data-slot="proposal-approved-bar"
              className="absolute inset-0 flex h-8 w-full items-center justify-center gap-1.5 rounded-full bg-emerald-50 text-[12px] font-medium text-emerald-700 shadow-[0_1px_2px_rgba(16,185,129,0.06),0_4px_12px_rgba(16,185,129,0.05)]"
              initial={
                shouldAnimateOutcome
                  ? { opacity: 0, scale: prefersReducedMotion ? 1 : 0.995 }
                  : false
              }
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: prefersReducedMotion ? 1 : 0.995 }}
              transition={{
                duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.12 : 0.2) : 0,
                delay: outcomeDelay,
                ease: PILL_LAYOUT_EASE,
              }}
            >
              {approvedContent}
            </motion.output>
          ) : (
            <motion.div
              key="approve"
              className="absolute inset-0"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{
                duration: shouldAnimateOutcome ? (prefersReducedMotion ? 0.1 : 0.16) : 0,
                ease: PILL_LAYOUT_EASE,
              }}
            >
              {approveAction}
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>
    </motion.div>
  )
}

type ProposalDecisionButtonProps = ComponentProps<typeof Button> & {
  intent: 'reject' | 'approve'
}

export function ProposalDecisionButton({
  intent,
  className,
  ...props
}: ProposalDecisionButtonProps) {
  return (
    <Button
      size="sm"
      variant={intent === 'reject' ? 'ghost' : 'default'}
      className={cn(
        'h-8 w-full rounded-full px-4 text-[12px] font-normal transition-[background-color,color,box-shadow,scale] duration-150 ease-out active:scale-[0.96]',
        intent === 'reject'
          ? 'bg-white text-zinc-600 shadow-[0_2px_8px_rgba(0,0,0,0.07)] hover:bg-zinc-50 hover:text-zinc-900 hover:shadow-[0_3px_10px_rgba(0,0,0,0.09)]'
          : 'bg-zinc-900 text-white shadow-[0_2px_8px_rgba(24,24,27,0.16)] hover:bg-zinc-800 hover:shadow-[0_3px_10px_rgba(24,24,27,0.2)]',
        className
      )}
      {...props}
    />
  )
}
