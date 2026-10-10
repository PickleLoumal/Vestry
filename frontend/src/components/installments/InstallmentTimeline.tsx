import { cn } from '@/lib/utils'
import type { ReactNode } from 'react'

export interface InstallmentTimelineEntry {
  key: string
  label: string
  amount: ReactNode
  fee?: ReactNode
  date?: ReactNode
  dateFirst?: boolean
  description?: ReactNode
  tone: 'complete' | 'current' | 'future'
  connector?: 'solid' | 'mixed' | 'dashed'
}

/** The proposal card's lifecycle visual, shared with persisted installment details. */
export function InstallmentTimeline({
  account,
  entries,
}: {
  account?: ReactNode
  entries: InstallmentTimelineEntry[]
}) {
  return (
    <section aria-label="Installment schedule" className="flex flex-col py-4">
      <h4 className="text-[13px] font-medium text-foreground">Installment schedule</h4>
      {account ? <div className="mt-3">{account}</div> : null}
      <ol className="relative mt-8 flex flex-col gap-8">
        {entries.map((entry, index) => (
          <li key={entry.key} className="relative z-10 flex items-stretch gap-4">
            <div aria-hidden className="relative flex w-5 shrink-0 flex-col items-center">
              <div className="h-[6px] shrink-0" />
              <div
                className={cn(
                  'relative z-10 flex size-[10px] shrink-0 items-center justify-center rounded-full ring-4 ring-white',
                  entry.tone === 'complete'
                    ? 'border border-foreground bg-inverse'
                    : entry.tone === 'current'
                      ? 'border border-foreground bg-background'
                      : 'border border-dashed border-border-strong bg-background'
                )}
              />
              {index < entries.length - 1 ? (
                <div className="absolute top-[16px] -bottom-[38px] flex w-px flex-col">
                  {entry.connector !== 'dashed' ? (
                    <div className="min-h-0 flex-[4] bg-inverse" />
                  ) : null}
                  {entry.connector !== 'solid' ? (
                    <div className="min-h-0 flex-1 border-l border-dashed border-border-strong" />
                  ) : null}
                </div>
              ) : null}
            </div>
            <div className="flex min-w-0 flex-1 flex-col gap-1 pb-1">
              <span className="text-[13px] font-medium text-foreground">{entry.label}</span>
              {entry.dateFirst && entry.date ? (
                <span className="mb-0.5 text-[11px] text-muted-foreground">{entry.date}</span>
              ) : null}
              <span className="text-[15px] font-medium tabular-nums text-foreground">
                {entry.amount}
              </span>
              {entry.fee ? (
                <span className="mt-0.5 text-[11px] tabular-nums text-muted-foreground">{entry.fee}</span>
              ) : null}
              {!entry.dateFirst && entry.date ? (
                <span className="mt-0.5 text-xs text-muted-foreground">{entry.date}</span>
              ) : null}
              {entry.description ? (
                <span className="mt-0.5 text-xs text-muted-foreground">{entry.description}</span>
              ) : null}
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
