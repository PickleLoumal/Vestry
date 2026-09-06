import { MoneyParts } from '@/components/common/MoneyParts'
import { type Goal, useGoalFundingHistory } from '@/components/goals/api'
import { roundGoalDecimal } from '@/components/goals/goalDecimal'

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
    <div className="mt-5 border-t border-black/[0.06] pt-4">
      <div>
        <h3 className="text-xs font-medium text-zinc-500">Deposit history</h3>
        {history.isLoading ? (
          <p className="py-2 text-xs text-zinc-400">Loading…</p>
        ) : deposits?.length ? (
          <ul className="mt-2 divide-y divide-black/[0.04]">
            {deposits.map((movement) => (
              <li
                key={movement.transaction_id}
                className="grid min-h-9 grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-4 py-2 text-xs"
              >
                <time
                  dateTime={movement.date}
                  className="whitespace-nowrap tabular-nums text-zinc-500"
                >
                  {movement.date}
                </time>
                <span className="truncate text-zinc-900">{movement.source_account_name}</span>
                <MoneyParts
                  amount={roundGoalDecimal(movement.settled_amount, 2) ?? movement.settled_amount}
                  currency={movement.settled_currency}
                  options={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  className="shrink-0 text-right tabular-nums text-zinc-900"
                />
              </li>
            ))}
          </ul>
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
