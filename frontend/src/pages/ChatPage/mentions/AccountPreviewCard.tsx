import { MoneyParts } from '@/components/common/MoneyParts'
import { VestrySelectionMenuSeparator } from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { TransactionIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { AccountPreviewResponse, AccountPreviewTransaction } from './types'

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

/** Centered empty — no section title above the copy. */
function RecentTransactionsEmpty({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        'flex min-h-[72px] flex-col items-center justify-center gap-2 px-2 py-3 text-center',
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

/**
 * Description · amount only. Same weight/tracking/row height as L1 account
 * Options (`h-8` icon rows, `font-normal` / `text-[13px]`); muted `text-zinc-400`
 * so the header stays primary.
 */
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

/**
 * Account preview body shared by `@` cascade (L2) and pill hover.
 * Consumers wrap with `VestrySelectionMenuShell` / `VestrySelectionMenuCascade`
 * — never MetricCard.
 */
export function AccountPreviewCard({
  preview,
  labelSnapshot,
  unavailable = false,
  pending = false,
}: {
  preview?: AccountPreviewResponse
  labelSnapshot: string
  unavailable?: boolean
  /** Fetch in flight — same footprint as loaded card */
  pending?: boolean
}) {
  if (pending && !preview) {
    return (
      <div>
        <div className="flex h-8 items-center justify-between gap-3">
          <span className="block h-3 w-24 animate-pulse rounded bg-zinc-200/80" />
          <span className="block h-3 w-16 animate-pulse rounded bg-zinc-200/80" />
        </div>
        <VestrySelectionMenuSeparator />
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
        <p className="text-[12px] font-normal leading-5 text-zinc-500">
          This account is deleted or unavailable. The historical mention is kept for readability.
        </p>
      </div>
    )
  }

  const { account, recent_transactions: transactions } = preview
  return (
    <div>
      <div className="flex h-8 items-center justify-between gap-3 text-[13px] font-normal tracking-[-0.01em]">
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
      <VestrySelectionMenuSeparator />
      {transactions.length === 0 ? (
        <RecentTransactionsEmpty />
      ) : (
        <RecentTransactionRows transactions={transactions} />
      )}
    </div>
  )
}
