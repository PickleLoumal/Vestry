import { MoneyParts } from '@/components/common/MoneyParts'
import { MetricCard } from '@/components/ui/MetricCard'
import { VestrySelectionMenuLabel } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { AccountPreviewResponse } from './types'

const PREVIEW_MONEY_FMT = { minimumFractionDigits: 2, maximumFractionDigits: 2 } as const

function PreviewMoney({
  amount,
  currency,
  className,
}: {
  amount: number
  currency: string
  className?: string
}) {
  return (
    <MoneyParts
      amount={amount}
      currency={currency}
      options={PREVIEW_MONEY_FMT}
      className={cn('tabular-nums', className)}
    />
  )
}

/** Centered empty — no “Recent transactions” title above the copy. */
function RecentTransactionsEmpty({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        'flex min-h-[88px] flex-col items-center justify-center gap-2 px-2 py-4 text-center',
        className
      )}
    >
      <HugeiconsIcon
        icon={TransactionIcon}
        size={16}
        strokeWidth={1.7}
        className="text-zinc-300"
        aria-hidden
      />
      <p className="text-[12px] font-normal text-zinc-500">No recent transactions</p>
    </div>
  )
}

function PreviewBody({
  preview,
  labelSnapshot,
  unavailable,
  pending,
}: {
  preview?: AccountPreviewResponse
  labelSnapshot: string
  unavailable: boolean
  pending: boolean
}) {
  if (pending && !preview) {
    return (
      <div className="space-y-2.5">
        <div className="flex items-center justify-between gap-3">
          <span className="block h-3 w-24 animate-pulse rounded bg-zinc-200/80" />
          <span className="block h-3 w-20 animate-pulse rounded bg-zinc-200/80" />
        </div>
        <div className="h-3 w-28 animate-pulse rounded bg-zinc-100" />
        <div className="space-y-2">
          <div className="h-9 w-full animate-pulse rounded-lg bg-zinc-50" />
          <div className="h-9 w-full animate-pulse rounded-lg bg-zinc-50" />
        </div>
      </div>
    )
  }

  if (unavailable || !preview) {
    return (
      <div className="space-y-1.5">
        <p className="truncate text-[13px] font-medium tracking-[-0.01em] text-zinc-900">
          {labelSnapshot}
        </p>
        <p className="text-[12px] font-normal leading-5 text-zinc-500">
          This account is deleted or unavailable. The historical mention is kept for readability.
        </p>
      </div>
    )
  }

  const { account, recent_transactions: transactions } = preview
  return (
    <div className="space-y-2.5">
      <div className="flex items-start justify-between gap-3">
        <p className="min-w-0 truncate text-[13px] font-medium tracking-[-0.01em] text-zinc-900">
          {account.name}
        </p>
        <PreviewMoney
          amount={account.current_balance}
          currency={account.currency_code}
          className={cn(
            'shrink-0 text-[12px] font-normal',
            account.current_balance < 0 ? 'text-red-600' : 'text-zinc-900'
          )}
        />
      </div>
      {transactions.length === 0 ? (
        <RecentTransactionsEmpty />
      ) : (
        <>
          <VestrySelectionMenuLabel>Recent transactions</VestrySelectionMenuLabel>
          <div className="space-y-2">
            {transactions.slice(0, 3).map((tx) => (
              <div key={tx.id} className="flex items-center justify-between gap-3 text-[12px]">
                <div className="min-w-0">
                  <div className="truncate font-medium text-zinc-900">
                    {tx.description || tx.transaction_type}
                  </div>
                  <div className="text-[11px] font-normal text-zinc-400">{tx.transaction_date}</div>
                </div>
                <PreviewMoney
                  amount={tx.amount}
                  currency={tx.currency}
                  className="shrink-0 font-normal text-zinc-900"
                />
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

export function AccountPreviewCard({
  preview,
  labelSnapshot,
  unavailable = false,
  pending = false,
  surface = 'card',
}: {
  preview?: AccountPreviewResponse
  labelSnapshot: string
  unavailable?: boolean
  /** Fetch in flight — same footprint as loaded card */
  pending?: boolean
  /** `menu` = bare body for VestrySelection cascade; `card` = MetricCard (pill hover). */
  surface?: 'card' | 'menu'
}) {
  const body = (
    <PreviewBody
      preview={preview}
      labelSnapshot={labelSnapshot}
      unavailable={unavailable}
      pending={pending}
    />
  )

  if (surface === 'menu') {
    return body
  }

  if (pending && !preview) {
    return (
      <MetricCard
        className="w-[21rem]"
        label={<span className="block h-3 w-24 animate-pulse rounded bg-zinc-200/80" />}
        headerEnd={<span className="block h-3 w-20 animate-pulse rounded bg-zinc-200/80" />}
        contentClassName="space-y-2.5 pt-1"
      >
        <div className="h-3 w-28 animate-pulse rounded bg-zinc-100" />
        <div className="space-y-2">
          <div className="h-9 w-full animate-pulse rounded-lg bg-zinc-50" />
          <div className="h-9 w-full animate-pulse rounded-lg bg-zinc-50" />
        </div>
      </MetricCard>
    )
  }

  if (unavailable || !preview) {
    return (
      <MetricCard className="w-[20rem]" label={labelSnapshot} labelClassName="text-foreground">
        <p className="text-[12px] font-normal leading-5 text-muted-foreground">
          This account is deleted or unavailable. The historical mention is kept for readability.
        </p>
      </MetricCard>
    )
  }

  const { account, recent_transactions: transactions } = preview
  return (
    <MetricCard
      className="w-[21rem]"
      label={account.name}
      labelClassName="text-[13px] font-medium text-foreground"
      headerEnd={
        <PreviewMoney
          amount={account.current_balance}
          currency={account.currency_code}
          className={cn(
            'text-[12px] font-normal',
            account.current_balance < 0 ? 'text-red-600' : 'text-foreground'
          )}
        />
      }
      contentClassName="space-y-2.5 pt-1"
    >
      {transactions.length === 0 ? (
        <RecentTransactionsEmpty />
      ) : (
        <>
          <div className="text-[11px] font-normal text-muted-foreground">Recent transactions</div>
          <div className="space-y-2">
            {transactions.slice(0, 3).map((tx) => (
              <div key={tx.id} className="flex items-center justify-between gap-3 text-[12px]">
                <div className="min-w-0">
                  <div className="truncate font-medium text-foreground">
                    {tx.description || tx.transaction_type}
                  </div>
                  <div className="text-[11px] font-normal text-muted-foreground">
                    {tx.transaction_date}
                  </div>
                </div>
                <PreviewMoney
                  amount={tx.amount}
                  currency={tx.currency}
                  className="shrink-0 font-normal text-foreground"
                />
              </div>
            ))}
          </div>
        </>
      )}
    </MetricCard>
  )
}
