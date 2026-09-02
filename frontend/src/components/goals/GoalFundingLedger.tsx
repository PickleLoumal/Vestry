import { MoneyParts } from '@/components/common/MoneyParts'
import { type Goal, useGoalFundingHistory } from '@/components/goals/api'

function fundingErrorMessage(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

export function GoalFundingLedger({ goal }: { goal: Goal }) {
  const history = useGoalFundingHistory(goal.id)
  const funding = goal.funding
  const deposits = history.data?.movements.filter(
    (movement) => movement.movement_kind === 'contribution'
  )

  if (!funding) return null

  return (
    <div className="mt-4 border-t border-zinc-100 pt-3">
      <div>
        <p className="text-xs font-medium text-zinc-900">Deposit history</p>
        {history.isLoading ? (
          <p className="py-2 text-xs text-zinc-400">Loading…</p>
        ) : deposits?.length ? (
          <div className="mt-1">
            {deposits.map((movement) => (
              <div
                key={movement.transaction_id}
                className="grid min-h-9 grid-cols-[88px_minmax(0,1fr)_auto] items-center gap-3 border-t border-zinc-100 text-xs first:border-t-0"
              >
                <span className="tabular-nums text-zinc-400">{movement.date}</span>
                <span className="truncate text-zinc-700">{movement.source_account_name}</span>
                <MoneyParts
                  amount={movement.settled_amount}
                  currency={movement.settled_currency}
                  className="tabular-nums text-zinc-900"
                />
              </div>
            ))}
          </div>
        ) : (
          <p className="py-2 text-xs text-zinc-400">No deposits yet.</p>
        )}
      </div>

      {fundingErrorMessage(history.error) ? (
        <p className="mt-2 text-xs text-red-600" role="alert">
          {fundingErrorMessage(history.error)}
        </p>
      ) : null}
    </div>
  )
}
