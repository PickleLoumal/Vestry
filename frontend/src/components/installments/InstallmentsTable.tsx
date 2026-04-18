import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { InstallmentBrandMark } from './InstallmentBrandMark'
import {
  FREQUENCY_SHORT,
  classifyDue,
  daysUntil,
  formatDateLabel,
  getCurrencySymbol,
  getDueText,
  getFrequency,
  getProgressPercent,
  remainingPeriods,
} from './utils'

interface InstallmentsTableProps {
  installments: InstallmentResponse[]
  /** Map of `account_id` → display name. Missing entries render `—`. */
  accountNameById: Map<string, string>
}

const DUE_CLASSES: Record<string, string> = {
  overdue: 'text-rose-600 font-medium',
  today: 'text-foreground font-medium',
  soon: 'text-foreground',
  normal: 'text-muted-foreground',
  unknown: 'text-muted-foreground/60',
}

const DUE_DOT: Record<string, string> = {
  overdue: 'bg-rose-500',
  today: 'bg-rose-500',
  soon: 'bg-amber-500',
  normal: 'bg-zinc-300',
  unknown: 'bg-zinc-200',
}

/**
 * Compact, dense view of all plans in a frequency group.
 * Each row exposes plan identity, account, cadence, progress mini-bar,
 * next-due chip, and per-period amount.
 */
export function InstallmentsTable({ installments, accountNameById }: InstallmentsTableProps) {
  return (
    <Table className="text-[13px]">
      <TableHeader>
        <TableRow className="border-zinc-200/70 hover:bg-transparent">
          <TableHead className="h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Plan
          </TableHead>
          <TableHead className="hidden h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70 md:table-cell">
            Account
          </TableHead>
          <TableHead className="h-8 w-[64px] px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Cadence
          </TableHead>
          <TableHead className="hidden h-8 w-[160px] px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70 lg:table-cell">
            Progress
          </TableHead>
          <TableHead className="h-8 px-2 text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Next due
          </TableHead>
          <TableHead className="h-8 px-2 pr-2 text-right text-[9px] font-normal uppercase tracking-[0.15em] text-muted-foreground/70">
            Per period
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {installments.map((plan) => {
          const status = plan.status ?? 'active'
          const isActive = status === 'active'
          const days = daysUntil(plan.next_due_date)
          const dueState = isActive ? classifyDue(days) : 'unknown'
          const dueText = isActive ? getDueText(days, formatDateLabel(plan.next_due_date)) : '—'
          const cadence =
            FREQUENCY_SHORT[getFrequency(plan)] ?? getFrequency(plan).slice(0, 2).toUpperCase()
          const symbol = getCurrencySymbol(plan.currency)
          const accountName = accountNameById.get(plan.account_id) ?? '—'

          const progress = getProgressPercent(plan)
          const remaining = remainingPeriods(plan)

          return (
            <TableRow
              key={plan.id}
              className={cn(
                'group border-zinc-200/60 hover:bg-zinc-50/70',
                !isActive && 'opacity-55'
              )}
            >
              {/* Plan */}
              <TableCell className="px-2 py-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="relative shrink-0">
                    <InstallmentBrandMark name={plan.name} size="sm" dimmed={!isActive} />
                    {isActive && (
                      <span
                        aria-hidden="true"
                        className={cn(
                          'absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full ring-2 ring-white',
                          DUE_DOT[dueState]
                        )}
                      />
                    )}
                  </span>
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="truncate font-medium text-foreground">{plan.name}</span>
                    {plan.auto_post && (
                      <span className="hidden shrink-0 rounded-[3px] border border-zinc-200/50 px-1 py-px text-[9px] font-normal uppercase tracking-wider text-muted-foreground/70 sm:inline-block">
                        Auto
                      </span>
                    )}
                    {(plan.exclude_from_budget || plan.exclude_from_ei) && (
                      <span
                        className="hidden shrink-0 rounded-[3px] border border-zinc-200/50 px-1 py-px text-[9px] font-normal uppercase tracking-wider text-muted-foreground/70 lg:inline-block"
                        title="Excluded from budget / expense intelligence"
                      >
                        EX
                      </span>
                    )}
                    {!isActive && (
                      <span className="shrink-0 rounded-[3px] bg-zinc-100 px-1 py-px text-[9px] font-normal uppercase tracking-wider text-muted-foreground">
                        {status}
                      </span>
                    )}
                  </div>
                </div>
              </TableCell>

              {/* Account */}
              <TableCell className="hidden px-2 py-2.5 text-muted-foreground md:table-cell">
                <span className="truncate">{accountName}</span>
              </TableCell>

              {/* Cadence */}
              <TableCell className="px-2 py-2.5">
                <span className="rounded-[3px] border border-zinc-200/50 px-1.5 py-0.5 text-[9px] uppercase tracking-[0.15em] text-muted-foreground/70">
                  {cadence}
                </span>
              </TableCell>

              {/* Progress */}
              <TableCell className="hidden w-[160px] px-2 py-2.5 lg:table-cell">
                <div className="flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-2 text-[11px] tabular-nums text-muted-foreground/80">
                    <span>
                      {plan.installments_paid} / {plan.installments_total}
                    </span>
                    <span className="text-muted-foreground/60">
                      {remaining > 0 ? `${remaining} left` : 'cleared'}
                    </span>
                  </div>
                  <div className="h-[3px] w-full overflow-hidden rounded-full bg-zinc-100">
                    <div
                      className={cn(
                        'h-full rounded-full transition-[width]',
                        progress >= 100 ? 'bg-emerald-500/80' : 'bg-zinc-900'
                      )}
                      style={{ width: `${progress}%` }}
                    />
                  </div>
                </div>
              </TableCell>

              {/* Next due */}
              <TableCell className="px-2 py-2.5">
                <span className={cn('tabular-nums', DUE_CLASSES[dueState])}>{dueText}</span>
              </TableCell>

              {/* Per period */}
              <TableCell className="px-2 py-2.5 pr-2 text-right">
                <span className="tabular-nums text-foreground">
                  <span className="text-muted-foreground/70">{symbol} </span>
                  {plan.installment_amount.toLocaleString()}
                </span>
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
