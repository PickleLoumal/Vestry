import { MoneyParts } from '@/components/common/MoneyParts'
import { VestrySelectionMenuSeparator } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import type { AccountPreviewResponse, AccountPreviewTransaction } from '@/shared/api'
import { currencyMoneyOptions } from '@/shared/currencyMoney'
import { TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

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
      options={currencyMoneyOptions(currency)}
      className={cn('tabular-nums', className)}
    />
  )
}

function RecentTransactionsEmpty({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        'flex min-h-14 flex-col items-center justify-center gap-1.5 px-2 py-1.5 text-center',
        className
      )}
    >
      <HugeiconsIcon
        icon={TransactionIcon}
        size={16}
        strokeWidth={1.7}
        className="text-disabled"
        aria-hidden
      />
      <p className="text-[12px] font-normal text-muted-foreground">No recent transactions</p>
    </div>
  )
}

function RecentTransactionRows({ transactions }: { transactions: AccountPreviewTransaction[] }) {
  return (
    <div>
      {transactions.slice(0, 3).map((tx) => (
        <div
          key={tx.id}
          className="flex h-8 items-center justify-between gap-3 text-[13px] font-normal tracking-[-0.01em]"
        >
          <div className="min-w-0 truncate text-subtle">
            {tx.description || tx.transaction_type}
          </div>
          <PreviewMoney
            amount={tx.amount}
            currency={tx.currency}
            className="shrink-0 text-[11px] font-normal text-subtle"
          />
        </div>
      ))}
    </div>
  )
}

/** Shared L2 body for account selection and committed-account hover previews. */
export function AccountPreviewCard({
  preview,
  labelSnapshot,
  unavailable = false,
  unavailableDescription = 'This account is deleted or unavailable. The historical mention is kept for readability.',
  pending = false,
}: {
  preview?: AccountPreviewResponse
  labelSnapshot: string
  unavailable?: boolean
  unavailableDescription?: string
  pending?: boolean
}) {
  if (pending && !preview) {
    return (
      <div>
        <div className="flex h-7 items-center justify-between gap-3">
          <span className="block h-3 w-24 animate-pulse rounded bg-surface-pressed/80" />
          <span className="block h-3 w-16 animate-pulse rounded bg-surface-pressed/80" />
        </div>
        <VestrySelectionMenuSeparator className="my-1" />
        <div>
          <div className="h-8 w-full animate-pulse rounded bg-surface-soft" />
          <div className="h-8 w-full animate-pulse rounded bg-surface-soft" />
          <div className="h-8 w-full animate-pulse rounded bg-surface-soft" />
        </div>
      </div>
    )
  }

  if (unavailable || !preview) {
    return (
      <div className="space-y-1.5 py-0.5">
        <p className="truncate text-[13px] font-normal tracking-[-0.01em] text-foreground">
          {labelSnapshot}
        </p>
        <p className="text-[12px] font-normal leading-5 text-muted-foreground">{unavailableDescription}</p>
      </div>
    )
  }

  const { account } = preview
  const transactions = preview.recent_transactions ?? []
  return (
    <div>
      <div className="flex h-7 items-center justify-between gap-3 text-[13px] font-normal tracking-[-0.01em]">
        <p className="min-w-0 truncate text-foreground">{account.name}</p>
        <PreviewMoney
          amount={account.current_balance}
          currency={account.currency_code}
          className={cn(
            'shrink-0 text-[11px] font-normal',
            account.current_balance < 0 ? 'text-red-ink' : 'text-subtle'
          )}
        />
      </div>
      <VestrySelectionMenuSeparator className="my-1" />
      {transactions.length === 0 ? (
        <RecentTransactionsEmpty />
      ) : (
        <RecentTransactionRows transactions={transactions} />
      )}
    </div>
  )
}
