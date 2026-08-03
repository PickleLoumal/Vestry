import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { Calendar02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import type { LinkedCharge, SubscriptionChargeStats } from './ledger'
import { FREQUENCY_LABEL, formatMoney } from './utils'

interface SubscriptionPreviewDialogProps {
  open: boolean
  subscription: SubscriptionResponse | null
  stats: SubscriptionChargeStats | null
  isLoadingCharges: boolean
  accountName?: string | null
  onOpenChange: (open: boolean) => void
  onOpenDetail?: () => void
}

function formatPreviewDate(iso: string): string {
  return new Intl.DateTimeFormat('en-HK', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(`${iso.slice(0, 10)}T00:00:00`))
}

function formatDateChip(iso: string): { month: string; day: string; weekday: string } {
  const date = new Date(`${iso.slice(0, 10)}T00:00:00`)
  return {
    month: new Intl.DateTimeFormat('en-US', { month: 'short' }).format(date).toUpperCase(),
    day: new Intl.DateTimeFormat('en-US', { day: '2-digit' }).format(date),
    weekday: new Intl.DateTimeFormat('en-US', { weekday: 'short' }).format(date),
  }
}

function formatDrift(charge: LinkedCharge): string | null {
  if (Math.abs(charge.driftPct) < 0.005) return null
  const sign = charge.drift > 0 ? '+' : ''
  return `${sign}${formatMoney(charge.drift, charge.currency)}`
}

function SubscriptionDetailButton({
  subscriptionName,
  onOpenDetail,
}: {
  subscriptionName: string
  onOpenDetail?: () => void
}) {
  if (!onOpenDetail) return null

  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      aria-label={`Open ${subscriptionName} details`}
      className="mt-4 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
      onClick={onOpenDetail}
    >
      <HugeiconsIcon icon={ArrowRight01Icon} size={14} strokeWidth={1.8} />
    </Button>
  )
}

function RecentSubscriptionCharges({
  subscription,
  stats,
  isLoadingCharges,
}: {
  subscription: SubscriptionResponse
  stats: SubscriptionChargeStats | null
  isLoadingCharges: boolean
}) {
  const recentCharges = stats?.charges.slice(0, 5) ?? []

  return (
    <div className="flex min-h-0 flex-col px-6 py-6">
      <div className="mb-3 flex items-center justify-between gap-3">
        <h4 className="text-[13px] font-medium text-zinc-700">Recent transactions</h4>
        {stats ? (
          <span className="text-[11px] tabular-nums text-zinc-400">
            {stats.charges.length} matched
          </span>
        ) : null}
      </div>

      {isLoadingCharges ? (
        <div className="rounded-xl border border-dashed border-zinc-200 bg-zinc-50 px-4 py-6 text-center text-[12px] text-zinc-500">
          Loading ledger matches...
        </div>
      ) : recentCharges.length === 0 ? (
        <div className="rounded-xl border border-dashed border-zinc-200 bg-zinc-50 px-4 py-6 text-center">
          <HugeiconsIcon
            icon={Calendar02Icon}
            size={16}
            strokeWidth={1.8}
            className="mx-auto text-zinc-400"
            aria-hidden
          />
          <p className="mt-2 text-[13px] font-medium text-zinc-700">No recent charges</p>
          <p className="mt-1 text-[12px] text-zinc-400">
            Auto-posted ledger entries will appear here after they match this subscription.
          </p>
        </div>
      ) : (
        <ul className="min-h-0 flex-1 divide-y divide-zinc-100 overflow-y-auto">
          {recentCharges.map((charge) => {
            const drift = formatDrift(charge)
            return (
              <li
                key={charge.transaction.id}
                className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 py-2.5"
              >
                <div className="min-w-0">
                  <p className="truncate text-[13px] font-medium text-zinc-800">
                    {charge.transaction.description || subscription.name}
                  </p>
                  <p className="mt-0.5 truncate text-[11px] text-zinc-400">
                    {formatPreviewDate(charge.date)}
                    {charge.transaction.source_account
                      ? ` · ${charge.transaction.source_account}`
                      : ''}
                  </p>
                </div>
                <div className="text-right">
                  <p className="whitespace-nowrap text-[13px] font-medium tabular-nums text-zinc-900">
                    {formatMoney(charge.amount, charge.currency)}
                  </p>
                  {drift ? (
                    <p
                      className={cn(
                        'mt-0.5 text-[10px] tabular-nums',
                        charge.drift > 0 ? 'text-rose-500' : 'text-emerald-600'
                      )}
                    >
                      {drift} drift
                    </p>
                  ) : null}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export function SubscriptionPreviewDialog({
  open,
  subscription,
  stats,
  isLoadingCharges,
  accountName,
  onOpenChange,
  onOpenDetail,
}: SubscriptionPreviewDialogProps) {
  if (!subscription) {
    return <Dialog open={open} onOpenChange={onOpenChange} />
  }

  const dueChip = subscription.next_due_date
    ? formatDateChip(subscription.next_due_date)
    : { month: '—', day: '—', weekday: 'Paused' }
  const cadence =
    FREQUENCY_LABEL[subscription.schedule.frequency] ?? subscription.schedule.frequency
  const metaRows = [
    {
      label: 'Next charge',
      value: subscription.next_due_date
        ? formatPreviewDate(subscription.next_due_date)
        : 'No upcoming charge',
    },
    { label: 'Account', value: accountName || 'Unassigned' },
    {
      label: 'Tags',
      value: subscription.tags.length > 0 ? subscription.tags.join(', ') : '—',
    },
    {
      label: 'Paid this year',
      value: stats ? formatMoney(stats.paidYearToDate, subscription.currency) : '—',
    },
    {
      label: 'Lifetime matched',
      value: stats ? formatMoney(stats.paidLifetime, subscription.currency) : '—',
    },
  ]

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-h-[min(760px,calc(100vh-48px))] max-w-[min(880px,calc(100vw-48px))] overflow-hidden rounded-[18px] border-0 bg-white p-0 shadow-[0_24px_80px_rgba(15,23,42,0.2)] sm:rounded-[18px]"
        motion="none"
        showClose={false}
      >
        <div className="flex max-h-[inherit] flex-col overflow-hidden">
          <DialogTitle className="sr-only">{subscription.name} preview</DialogTitle>
          <DialogDescription className="sr-only">
            Subscription preview with recent ledger transactions.
          </DialogDescription>

          <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[minmax(0,0.98fr)_minmax(0,1.02fr)]">
            <div className="min-h-0 border-b border-zinc-100 px-6 pb-30 pt-5 md:border-b-0 md:border-r">
              <div className="flex flex-col gap-[1.5cm] pt-1">
                <div className="flex items-start justify-between gap-4">
                  <SubscriptionBrandMark
                    name={subscription.name}
                    sourceUrl={subscription.source_url}
                    iconKey={subscription.icon_key}
                    iconUrl={subscription.icon_url}
                    size="lg"
                    dimmed={!subscription.active}
                    className="size-12 rounded-2xl text-[13px]"
                  />

                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <div className="flex items-start gap-1.5">
                      <span className="flex h-12 flex-col items-center justify-center text-center">
                        <span className="rounded-md bg-zinc-900 px-1.5 py-0.5 text-[9px] font-medium leading-none tracking-wide text-white shadow-sm">
                          {dueChip.month}
                        </span>
                        <span className="mt-1 text-sm font-semibold leading-none tabular-nums text-zinc-900">
                          {dueChip.day}
                        </span>
                        <span className="mt-1.5 text-[8px] leading-none text-zinc-400">
                          {dueChip.weekday}
                        </span>
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-col">
                  <div className="flex flex-col gap-3">
                    <div className="flex items-start justify-between gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-col gap-1.5">
                          <h3
                            className={cn(
                              'truncate text-[13px] font-medium leading-snug text-zinc-500',
                              !subscription.active && 'text-zinc-400'
                            )}
                          >
                            {subscription.name}
                          </h3>
                          <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
                            <span className="text-[28px] font-semibold leading-none tracking-tight tabular-nums text-zinc-900">
                              {formatMoney(subscription.amount, subscription.currency)}
                            </span>
                            <span className="text-sm text-zinc-400">
                              {subscription.schedule.frequency === 'monthly' ? '/mo' : cadence}
                            </span>
                          </div>
                        </div>
                      </div>
                      <SubscriptionDetailButton
                        subscriptionName={subscription.name}
                        onOpenDetail={onOpenDetail}
                      />
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="rounded-md bg-zinc-100 px-2 py-0.5 text-[11px] font-normal text-zinc-600">
                        {cadence}
                      </span>
                      <span
                        className={cn(
                          'rounded-md px-2 py-0.5 text-[11px] font-normal',
                          subscription.auto_post
                            ? 'bg-emerald-50 text-emerald-700'
                            : 'bg-zinc-100 text-zinc-600'
                        )}
                      >
                        {subscription.auto_post ? 'Auto-post' : 'Manual'}
                      </span>
                      <span
                        className={cn(
                          'rounded-md px-2 py-0.5 text-[11px] font-normal',
                          subscription.active
                            ? 'bg-zinc-100 text-zinc-600'
                            : 'bg-amber-50 text-amber-700'
                        )}
                      >
                        {subscription.active ? 'Active' : 'Paused'}
                      </span>
                    </div>
                  </div>

                  <div className="mt-[1.5cm] flex flex-col gap-2.5">
                    {metaRows.map((row) => (
                      <div
                        key={row.label}
                        className="flex items-center gap-3 border-b border-zinc-100 pb-2.5"
                      >
                        <span className="w-28 shrink-0 whitespace-nowrap text-[12px] font-medium text-zinc-400">
                          {row.label}
                        </span>
                        <div className="flex min-w-0 flex-1 items-center justify-end gap-2 text-right">
                          <span className="truncate text-[13px] font-medium text-zinc-700">
                            {row.value}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            <RecentSubscriptionCharges
              subscription={subscription}
              stats={stats}
              isLoadingCharges={isLoadingCharges}
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
