import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export function AccountMaskedLast4({ last4 }: { last4?: string | null }) {
  if (!last4) return null
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 font-normal text-zinc-400">
      <span aria-hidden="true" className="inline-flex items-center gap-[3px]">
        {[0, 1, 2, 3].map((dot) => (
          <span key={dot} className="size-[2px] rounded-full bg-current" />
        ))}
      </span>
      <span className="sr-only">•••• </span>
      <span className="tabular-nums">{last4}</span>
    </span>
  )
}

export function AccountLabelWithLast4({
  children,
  last4,
  className,
}: {
  children: ReactNode
  last4?: string | null
  className?: string
}) {
  return (
    <div
      className={cn(
        'inline-flex min-w-0 items-center gap-1.5 align-middle leading-none',
        className
      )}
    >
      {children}
      <AccountMaskedLast4 last4={last4} />
    </div>
  )
}
