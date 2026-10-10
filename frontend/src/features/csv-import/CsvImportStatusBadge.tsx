import { cn } from '@/lib/utils'
import type { CsvImportStatus } from './types'

interface StatusMeta {
  label: string
  dotClassName: string
}

const STATUS_META: Record<CsvImportStatus, StatusMeta> = {
  uploaded: { label: 'Uploaded', dotClassName: 'bg-surface-strong' },
  queued: { label: 'Analyzing', dotClassName: 'bg-zinc-400 animate-pulse' },
  parsing: { label: 'Analyzing', dotClassName: 'bg-zinc-400 animate-pulse' },
  analyzing: { label: 'Analyzing', dotClassName: 'bg-zinc-400 animate-pulse' },
  // biome-ignore lint/style/useNamingConvention: status keys mirror the backend contract.
  needs_input: { label: 'Needs input', dotClassName: 'bg-amber-500' },
  ready: { label: 'Ready', dotClassName: 'bg-selection-accent' },
  committing: { label: 'Importing', dotClassName: 'bg-zinc-400 animate-pulse' },
  committed: { label: 'Imported', dotClassName: 'bg-selection-accent' },
  failed: { label: 'Failed', dotClassName: 'bg-red-500' },
}

/** Quiet dot-plus-label status indicator shared by the import header and history list. */
export function CsvImportStatusBadge({
  status,
  className,
}: {
  status: CsvImportStatus
  className?: string
}) {
  const meta = STATUS_META[status]
  return (
    <span className={cn('inline-flex items-center gap-1.5 whitespace-nowrap', className)}>
      <span className={cn('size-1.5 shrink-0 rounded-full', meta.dotClassName)} aria-hidden />
      <span className="text-[11px] font-medium leading-none text-secondary-text">{meta.label}</span>
    </span>
  )
}
