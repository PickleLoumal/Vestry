import { VestryAccountPill } from '@/components/accounts/VestryAccountPill'
import { MoneyParts } from '@/components/common/MoneyParts'
import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { InstallmentResponse } from '@/shared/api/generated/model'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { Clock03Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { InstallmentTimeline, type InstallmentTimelineEntry } from './InstallmentTimeline'
import { FREQUENCY_LABEL, getFrequency, getProgressPercent } from './utils'

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-3">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-right text-foreground">{children}</dd>
    </div>
  )
}

export function InstallmentDetailDialog({
  installment: plan,
  accountName,
  accountNetwork,
  cardLast4,
  categoryName,
  open,
  editing = false,
  onOpenChange,
  onEdit,
  onDelete,
}: {
  installment: InstallmentResponse | null
  accountName?: string
  accountNetwork?: string | null
  cardLast4?: string | null
  categoryName?: string
  open: boolean
  editing?: boolean
  onOpenChange: (open: boolean) => void
  onEdit?: (plan: InstallmentResponse) => void
  onDelete?: (plan: InstallmentResponse) => void
}) {
  if (!plan) return null
  const money = (value: number | null | undefined) =>
    value == null ? (
      <span className="opacity-50">–</span>
    ) : (
      <MoneyParts
        amount={value}
        currency={plan.currency}
        options={currencyMoneyOptions(plan.currency)}
      />
    )
  const date = (value: string | null | undefined) =>
    value ? <time dateTime={value}>{value}</time> : <span className="opacity-50">–</span>
  const status = plan.status ?? 'active'
  const frequency = FREQUENCY_LABEL[getFrequency(plan)] ?? getFrequency(plan)
  const total = plan.installments_total
  const ranges =
    total > 0
      ? [[1, 1], ...(total > 2 ? [[2, total - 1]] : []), ...(total > 1 ? [[total, total]] : [])]
      : []
  if (plan.schedule?.length) {
    ranges.length = 0
    for (const period of plan.schedule) {
      const previous = plan.schedule[period.sequence - 2]
      const group = ranges[ranges.length - 1]
      if (
        group &&
        previous &&
        period.sequence !== plan.installments_paid + 1 &&
        previous.total === period.total &&
        previous.fee === period.fee
      ) {
        group[1] = period.sequence
      } else {
        ranges.push([period.sequence, period.sequence])
      }
    }
  }
  const entries: InstallmentTimelineEntry[] = ranges.map(([first, last]) => {
    const count = last - first + 1
    const billed = Math.max(0, Math.min(count, plan.installments_paid - first + 1))
    const next = plan.installments_paid + 1
    const containsNext = status === 'active' && next >= first && next <= last
    const complete = billed === count
    const isFinal = first === total
    const scheduled = plan.schedule?.[first - 1]
    const description = complete
      ? 'Billed'
      : [
          billed > 0 ? `${billed} of ${count} periods billed` : null,
          status === 'cancelled'
            ? 'Cancelled'
            : status === 'needs_repair'
              ? 'Needs review'
              : containsNext
                ? `Next: period #${next}`
                : 'Upcoming',
        ]
          .filter(Boolean)
          .join(' · ')
    return {
      key: String(first),
      label: count === 1 ? `Period #${first}` : `Period #${first} to #${last}`,
      tone: complete ? 'complete' : containsNext ? 'current' : 'future',
      connector: complete ? 'solid' : containsNext ? 'mixed' : 'dashed',
      // Persisted final cash amount includes the contract's rounding remainder.
      amount: money(
        scheduled?.total ?? (isFinal ? plan.final_payment_amount : plan.regular_payment_amount)
      ),
      fee:
        (scheduled?.fee ?? (!isFinal ? plan.fee_per_period : 0)) > 0 ? (
          <>Includes {money(scheduled?.fee ?? plan.fee_per_period)} fee</>
        ) : undefined,
      date: scheduled
        ? date(scheduled.due_date)
        : first === 1
          ? date(plan.start_date)
          : containsNext && plan.next_due_date
            ? date(plan.next_due_date)
            : undefined,
      description,
    }
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        className="flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden"
        onCloseAutoFocus={(event) => {
          if (editing) event.preventDefault()
        }}
      >
        <DialogHeader className="shrink-0 px-6 pb-4 pt-6 pr-14 text-left">
          <DialogTitle className="text-xl font-medium tracking-tight text-foreground">
            {plan.name}
          </DialogTitle>
          <DialogDescription className="sr-only">Installment details</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 space-y-6 overflow-y-auto px-6 pb-5 text-[13px]">
          <section aria-label="Installment progress" className="space-y-4">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="space-y-2">
                <p className="font-medium text-muted-foreground">Total repayment</p>
                <p className="text-[30px] font-medium leading-none tracking-tight text-foreground">
                  {money(plan.repayment_total)}
                </p>
              </div>
              <VestryStatusPill className="capitalize">
                {status.replaceAll('_', ' ')}
              </VestryStatusPill>
            </div>
            <div className="flex flex-wrap gap-2">
              {plan.auto_post ? (
                <Badge variant="muted" size="sm" className="gap-1.5">
                  <HugeiconsIcon icon={Clock03Icon} size={12} aria-hidden />
                  Automatic posting
                </Badge>
              ) : null}
              {plan.exclude_from_budget ? (
                <Badge variant="muted" size="sm">
                  Excluded from budget
                </Badge>
              ) : null}
              {plan.exclude_from_ei ? (
                <Badge variant="muted" size="sm">
                  Excluded from EI
                </Badge>
              ) : null}
            </div>
            <dl className="grid grid-cols-2 gap-6 pt-2">
              <div>
                <dt className="text-muted-foreground">Booked amount</dt>
                <dd className="mt-1.5 text-[18px] font-medium tracking-tight">
                  {money(plan.paid_amount)}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Remaining amount</dt>
                <dd className="mt-1.5 text-[18px] font-medium tracking-tight">
                  {money(plan.remaining_amount)}
                </dd>
              </div>
            </dl>
            <progress
              aria-label="Billed installments"
              max={100}
              value={getProgressPercent(plan)}
              className="sr-only"
            />
          </section>

          {plan.repair_reason ? (
            <div role="alert">
              <VestryStatusPill tone="warning">{plan.repair_reason}</VestryStatusPill>
            </div>
          ) : null}

          <div className="grid items-start gap-x-8 gap-y-3 sm:grid-cols-2">
            <section aria-label="Payment terms" className="pt-4">
              <h3 className="mb-2 font-medium">Plan details</h3>
              <dl className="divide-y divide-border-soft">
                <DetailRow label="Frequency">{frequency}</DetailRow>
                <DetailRow label="Progress">
                  {plan.installments_paid} / {total} billed
                </DetailRow>
                <DetailRow label="Principal">{money(plan.principal_total)}</DetailRow>
                <DetailRow label="Total fees">{money(plan.fee_total)}</DetailRow>
                <DetailRow label="Next due date">
                  {status === 'active' ? (
                    date(plan.next_due_date)
                  ) : (
                    <span className="opacity-50">–</span>
                  )}
                </DetailRow>
                <DetailRow label="Category">
                  {categoryName ?? (plan.category_id ? 'Category unavailable' : 'Uncategorized')}
                </DetailRow>
                <DetailRow label="Automatic posting">
                  {plan.auto_post ? 'Enabled' : 'Disabled'}
                </DetailRow>
              </dl>
            </section>
            <InstallmentTimeline
              account={
                <VestryAccountPill
                  value={accountName ?? 'Account unavailable'}
                  accountName={accountName ?? 'Account unavailable'}
                  network={accountNetwork}
                  cardLast4={cardLast4}
                  variant="account"
                  size="sm"
                />
              }
              entries={entries}
            />
          </div>
          {plan.notes ? (
            <section aria-label="Notes">
              <h3 className="mb-2 font-medium">Notes</h3>
              <p className="whitespace-pre-wrap break-words leading-5 text-secondary-text">
                {plan.notes}
              </p>
            </section>
          ) : null}
        </div>
        {onDelete || onEdit ? (
          <div className="flex shrink-0 justify-end gap-2 px-6 py-3">
            {onDelete ? (
              <Button variant="destructive" size="sm" onClick={() => onDelete(plan)}>
                Delete installment
              </Button>
            ) : null}
            {onEdit ? (
              <Button variant="outline" size="sm" onClick={() => onEdit(plan)}>
                Edit installment
              </Button>
            ) : null}
          </div>
        ) : null}
      </VestryLightDialogContent>
    </Dialog>
  )
}
