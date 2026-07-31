import { VestryStatusPill, type VestryStatusPillTone } from '@/components/ui/VestryStatusPill'
import { cn } from '@/lib/utils'
import {
  Alert02Icon,
  CheckmarkCircle02Icon,
  CircleIcon,
  Clock01Icon,
  HourglassIcon,
  TaskDone01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'

export type StatementStatusPillStatus =
  | 'open'
  | 'paid'
  | 'closed'
  | 'overdue'
  | 'unpaid'
  | 'partially paid'

const STATUS_CONFIG: Record<
  StatementStatusPillStatus,
  { label: string; tone: VestryStatusPillTone; icon: IconSvgElement }
> = {
  open: { label: 'Open', tone: 'muted', icon: CircleIcon },
  paid: { label: 'Paid', tone: 'muted', icon: CheckmarkCircle02Icon },
  closed: { label: 'Closed', tone: 'muted', icon: TaskDone01Icon },
  overdue: { label: 'Overdue', tone: 'warning', icon: Alert02Icon },
  unpaid: { label: 'Unpaid', tone: 'muted', icon: Clock01Icon },
  'partially paid': { label: 'Partially paid', tone: 'muted', icon: HourglassIcon },
}

export function StatementStatusPill({ status }: { status: StatementStatusPillStatus }) {
  const config = STATUS_CONFIG[status]

  return (
    <VestryStatusPill
      tone={config.tone}
      icon={<HugeiconsIcon icon={config.icon} size={11} strokeWidth={1.8} aria-hidden />}
      className={cn(
        'h-5 shrink-0 gap-1 px-2 py-0 text-[12px] leading-none font-normal',
        status === 'open' && 'bg-emerald-50 text-emerald-700 hover:bg-emerald-50/90'
      )}
    >
      {config.label}
    </VestryStatusPill>
  )
}
