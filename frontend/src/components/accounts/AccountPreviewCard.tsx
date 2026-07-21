import { MoneyParts } from '@/components/common/MoneyParts'
import { VestrySelectionMenuSeparator } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import type { AccountPreviewResponse, AccountPreviewTransaction } from '@/shared/api'
import { TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'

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
        className="text-zinc-300"
        aria-hidden
      />
      <p className="text-[12px] font-normal text-zinc-500">No recent transactions</p>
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
          <div className="min-w-0 truncate text-zinc-400">
            {tx.description || tx.transaction_type}
          </div>
          <PreviewMoney
            amount={tx.amount}
            currency={tx.currency}
            className="shrink-0 text-[11px] font-normal text-zinc-400"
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
          <span className="block h-3 w-24 animate-pulse rounded bg-zinc-200/80" />
          <span className="block h-3 w-16 animate-pulse rounded bg-zinc-200/80" />
        </div>
        <VestrySelectionMenuSeparator className="my-1" />
        <div>
          <div className="h-8 w-full animate-pulse rounded bg-zinc-50" />
          <div className="h-8 w-full animate-pulse rounded bg-zinc-50" />
          <div className="h-8 w-full animate-pulse rounded bg-zinc-50" />
        </div>
      </div>
    )
  }

  if (unavailable || !preview) {
    return (
      <div className="space-y-1.5 py-0.5">
        <p className="truncate text-[13px] font-normal tracking-[-0.01em] text-zinc-900">
          {labelSnapshot}
        </p>
        <p className="text-[12px] font-normal leading-5 text-zinc-500">{unavailableDescription}</p>
      </div>
    )
  }

  const { account } = preview
  const transactions = preview.recent_transactions ?? []
  return (
    <div>
      <div className="flex h-7 items-center justify-between gap-3 text-[13px] font-normal tracking-[-0.01em]">
        <p className="min-w-0 truncate text-zinc-900">{account.name}</p>
        <PreviewMoney
          amount={account.current_balance}
          currency={account.currency_code}
          className={cn(
            'shrink-0 text-[11px] font-normal',
            account.current_balance < 0 ? 'text-red-600' : 'text-zinc-400'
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
