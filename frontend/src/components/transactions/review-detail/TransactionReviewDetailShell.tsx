import { cn } from '@/lib/utils'
import { CheckmarkCircle02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion } from 'framer-motion'
import type { ReactNode } from 'react'

/** Persistent right detail panel shell shared by CSV review and Account detail. */
export function TransactionReviewDetailShell({
  itemKey,
  reduceMotion = false,
  summaryTestId,
  headerStart,
  headerEnd,
  children,
  className,
}: {
  /** Remount / animate key when the selected item changes. */
  itemKey: string
  reduceMotion?: boolean
  summaryTestId?: string
  headerStart: ReactNode
  headerEnd?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <motion.div
      key={itemKey}
      initial={false}
      animate={{ opacity: 1 }}
      transition={{ duration: reduceMotion ? 0 : 0.16, ease: [0.2, 0, 0, 1] }}
      className={cn('flex min-h-0 flex-1 flex-col', className)}
    >
      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto px-6 pb-24 pt-6 lg:px-8">
        <div
          data-testid={summaryTestId}
          className="flex items-start justify-between gap-4 pb-7"
        >
          <div className="flex min-w-0 items-center gap-2">{headerStart}</div>
          {headerEnd ? <div className="mt-0.5 shrink-0">{headerEnd}</div> : null}
        </div>
        {children}
      </div>
    </motion.div>
  )
}

export function TransactionReviewDetailEmpty({
  title = 'No row selected',
  description,
}: {
  title?: string
  description?: string
}) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center px-6 text-center">
      <div>
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={22}
          strokeWidth={1.5}
          className="mx-auto text-subtle"
          aria-hidden
        />
        <p className="mt-3 text-sm font-medium text-strong">{title}</p>
        {description ? <p className="mt-1 text-xs text-muted-foreground">{description}</p> : null}
      </div>
    </div>
  )
}

export function ReviewDetailSection({
  id,
  title,
  children,
  className,
}: {
  id: string
  title: string
  children: ReactNode
  className?: string
}) {
  return (
    <section className={className} aria-labelledby={id}>
      <h3 id={id} className="mb-2 text-[12px] font-medium text-muted-foreground">
        {title}
      </h3>
      {children}
    </section>
  )
}
