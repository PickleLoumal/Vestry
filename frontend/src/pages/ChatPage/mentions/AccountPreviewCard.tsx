import { cn } from '@/lib/utils'
import type { AccountPreviewResponse } from './types'

function formatMoney(amount: number, currency: string) {
  return `${currency} ${amount.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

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
      <div className="w-[21rem] rounded-xl border border-zinc-200 bg-white p-3.5 shadow-[0_16px_44px_-18px_rgba(24,24,27,0.28)]">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-2">
            <div className="h-4 w-2/5 rounded bg-zinc-100" />
            <div className="h-3 w-1/3 rounded bg-zinc-100" />
          </div>
          <div className="h-4 w-24 rounded bg-zinc-100 shrink-0" />
        </div>
        <div className="mt-3 border-t border-zinc-100 pt-2">
          <div className="mb-1.5 h-3 w-28 rounded bg-zinc-100" />
          <div className="space-y-2">
            <div className="h-9 w-full rounded-md bg-zinc-50" />
            <div className="h-9 w-full rounded-md bg-zinc-50" />
          </div>
        </div>
      </div>
    )
  }

  if (unavailable || !preview) {
    return (
      <div className="w-[20rem] rounded-xl border border-zinc-200 bg-white p-3.5 shadow-[0_16px_44px_-18px_rgba(24,24,27,0.28)]">
        <div className="text-[13px] font-medium text-zinc-900">{labelSnapshot}</div>
        <div className="mt-1 text-[12px] leading-5 text-zinc-500">
          This account is deleted or unavailable. The historical mention is kept for readability.
        </div>
      </div>
    )
  }

  const { account, recent_transactions: transactions } = preview
  return (
    <div className="w-[21rem] rounded-xl border border-zinc-200 bg-white p-3.5 shadow-[0_16px_44px_-18px_rgba(24,24,27,0.28)]">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-[13px] font-medium text-zinc-900">{account.name}</div>
          <div className="mt-0.5 text-[11px] text-zinc-500">
            {[account.type, account.subtype, account.currency_code].filter(Boolean).join(' · ')}
          </div>
        </div>
        <div
          className={cn(
            'shrink-0 tabular-nums text-[12px] font-medium',
            account.current_balance < 0 ? 'text-rose-700' : 'text-zinc-900'
          )}
        >
          {formatMoney(account.current_balance, account.currency_code)}
        </div>
      </div>

      <div className="mt-3 border-t border-zinc-100 pt-2">
        <div className="mb-1.5 text-[11px] text-zinc-400">Recent transactions</div>
        {transactions.length === 0 ? (
          <div className="text-[12px] text-zinc-500">No recent transactions.</div>
        ) : (
          <div className="space-y-1.5">
            {transactions.slice(0, 3).map((tx) => (
              <div key={tx.id} className="flex items-center justify-between gap-3 text-[12px]">
                <div className="min-w-0">
                  <div className="truncate text-zinc-700">
                    {tx.description || tx.transaction_type}
                  </div>
                  <div className="text-[11px] text-zinc-400">{tx.transaction_date}</div>
                </div>
                <div className="shrink-0 tabular-nums text-zinc-700">
                  {formatMoney(tx.amount, tx.currency)}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
