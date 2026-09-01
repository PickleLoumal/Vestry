import { MoneyParts } from '@/components/common/MoneyParts'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { RepeatIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'
import { SubscriptionBrandMark } from './SubscriptionBrandMark'
import type { SubscriptionChargeStats } from './ledger'
import { FREQUENCY_LABEL } from './utils'

interface SubscriptionPreviewDialogProps {
  open: boolean
  subscription: SubscriptionResponse | null
  stats: SubscriptionChargeStats | null
  accountName?: string | null
  onOpenChange: (open: boolean) => void
  onOpenDetail?: () => void
}

const MONEY_OPTIONS = { minimumFractionDigits: 0, maximumFractionDigits: 2 } as const

function formatPreviewDate(iso: string): string {
  return new Intl.DateTimeFormat('en-HK', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(`${iso.slice(0, 10)}T00:00:00`))
}

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[7rem_minmax(0,1fr)] items-center gap-3 border-b border-zinc-100 py-2">
      <dt className="vestry-type-small text-zinc-500">{label}</dt>
      <dd className="vestry-type-normal min-w-0 truncate text-right text-zinc-900">{children}</dd>
    </div>
  )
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
      variant="outline"
      size="sm"
      aria-label={`Open ${subscriptionName} details`}
      onClick={onOpenDetail}
    >
      Open details
      <HugeiconsIcon icon={ArrowRight01Icon} size={12} strokeWidth={1.8} aria-hidden />
    </Button>
  )
}

export function SubscriptionPreviewDialog({
  open,
  subscription,
  stats,
  accountName,
  onOpenChange,
  onOpenDetail,
}: SubscriptionPreviewDialogProps) {
  if (!subscription) {
    return <Dialog open={open} onOpenChange={onOpenChange} />
  }

  const cadence =
    FREQUENCY_LABEL[subscription.schedule.frequency] ?? subscription.schedule.frequency
  const cadenceUnit = subscription.schedule.frequency === 'monthly' ? '/ month' : cadence

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent className="scrollbar-hide max-h-[min(680px,calc(100vh-48px))] w-[min(92vw,26rem)] overflow-y-auto font-sans">
        <DialogDescription className="sr-only">
          Subscription summary and billing details.
        </DialogDescription>

        <div className="px-5 pb-5 pt-5">
          <SubscriptionBrandMark
            name={subscription.name}
            sourceUrl={subscription.source_url}
            iconSource={subscription.icon_source}
            iconUrl={subscription.icon_url}
            size="lg"
            dimmed={!subscription.active}
            className="size-12 rounded-2xl"
          />

          <div className="mt-14">
            <DialogTitle
              className={cn(
                'vestry-type-detail truncate tracking-normal text-zinc-500',
                !subscription.active && 'text-zinc-400'
              )}
            >
              {subscription.name}
            </DialogTitle>

            <div className="mt-1 flex items-baseline gap-1.5">
              <span className="vestry-type-money text-zinc-950 [--vestry-type-money-line-height:24px] [--vestry-type-money-size:22px] [--vestry-type-money-weight:400]">
                <MoneyParts
                  amount={subscription.amount}
                  currency={subscription.currency}
                  options={MONEY_OPTIONS}
                  className="normal-nums"
                />
              </span>
              <span className="vestry-type-small text-zinc-400">{cadenceUnit}</span>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <span className="vestry-type-small rounded-md bg-zinc-100 px-2 py-0.5 text-zinc-600">
                {cadence}
              </span>
              <span
                className={cn(
                  'vestry-type-small rounded-md px-2 py-0.5',
                  subscription.auto_post
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'bg-zinc-100 text-zinc-600'
                )}
              >
                {subscription.auto_post ? 'Automatic posting' : 'Manual posting'}
              </span>
              <span
                className={cn(
                  'vestry-type-small rounded-md px-2 py-0.5',
                  subscription.active ? 'bg-zinc-100 text-zinc-600' : 'bg-amber-50 text-amber-700'
                )}
              >
                {subscription.active ? 'Active' : 'Paused'}
              </span>
            </div>
          </div>

          <dl className="mt-10">
            <DetailRow label="Next charge">
              {subscription.next_due_date
                ? formatPreviewDate(subscription.next_due_date)
                : 'No upcoming charge'}
            </DetailRow>
            <DetailRow label="Account">{accountName || 'Unassigned'}</DetailRow>
            <DetailRow label="Tags">
              {subscription.tags.length > 0 ? subscription.tags.join(', ') : '—'}
            </DetailRow>
            <DetailRow label="Paid this year">
              {stats ? (
                <span className="inline-flex items-center justify-end gap-2.5">
                  <span
                    className="vestry-type-small inline-flex items-center gap-1 rounded-md bg-emerald-50 px-2 py-0.5 font-normal text-emerald-700"
                    aria-label={`${stats.paidYearCount} recurring ${stats.paidYearCount === 1 ? 'charge' : 'charges'} this year`}
                  >
                    <HugeiconsIcon icon={RepeatIcon} size={12} strokeWidth={1.8} aria-hidden />
                    <span className="normal-nums">{stats.paidYearCount}</span>
                  </span>
                  <MoneyParts
                    amount={stats.paidYearToDate}
                    currency={subscription.currency}
                    options={MONEY_OPTIONS}
                    className="normal-nums"
                  />
                </span>
              ) : (
                '—'
              )}
            </DetailRow>
            <DetailRow label="Lifetime matched">
              {stats ? (
                <MoneyParts
                  amount={stats.paidLifetime}
                  currency={subscription.currency}
                  options={MONEY_OPTIONS}
                  className="normal-nums"
                />
              ) : (
                '—'
              )}
            </DetailRow>
          </dl>

          <div className="mt-5 flex justify-end">
            <SubscriptionDetailButton
              subscriptionName={subscription.name}
              onOpenDetail={onOpenDetail}
            />
          </div>
        </div>
      </VestryLightDialogContent>
    </Dialog>
  )
}
