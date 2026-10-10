import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export const TRANSACTION_DESCRIPTION_CLASS =
  'w-full min-h-16 flex-1 resize-none rounded-[16px] border-0 bg-gradient-to-b from-surface-soft/80 to-background px-3.5 py-3 text-[15px] font-normal leading-[1.5] tracking-[-0.01em] text-foreground outline-none [font-family:var(--font-family-sans)] placeholder:text-subtle'

/** Shared composition for the transaction editor and its read-only approval preview. */
export function TransactionFormLayout({
  header,
  children,
  footer,
  panel = false,
}: {
  header: ReactNode
  children: ReactNode
  footer: ReactNode
  panel?: boolean
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col text-[16px] font-normal tracking-[-0.01em] [font-family:var(--font-family-sans)]">
      <header
        className={cn(
          'flex h-14 shrink-0 items-center px-5',
          panel ? 'justify-start border-b border-border-soft' : 'justify-between'
        )}
      >
        {header}
      </header>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-5 pb-3 sm:pb-4">
        <div className="flex min-h-0 flex-1 flex-col pt-3">{children}</div>
        <div className="shrink-0 pt-4">{footer}</div>
      </div>
    </div>
  )
}
