import { MoneyParts } from '@/components/common/MoneyParts'
import {
  type Goal,
  useGoalFundingHistory,
  useSetGoalFundingBalanceInclusion,
} from '@/components/goals/api'
import { createGoalCommandIdempotencyKey, goalExpectedState } from '@/components/goals/goalCommand'
import { Switch } from '@/components/ui/switch'
import { useState } from 'react'

function fundingErrorMessage(error: unknown): string | null {
  if (!error) return null
  return error instanceof Error ? error.message : String(error)
}

export function GoalFundingLedger({ goal }: { goal: Goal }) {
  const history = useGoalFundingHistory(goal.id)
  const balanceInclusion = useSetGoalFundingBalanceInclusion(goal.id)
  const [localError, setLocalError] = useState<string | null>(null)
  const funding = goal.funding
  const deposits = history.data?.movements.filter(
    (movement) => movement.movement_kind === 'contribution'
  )

  if (!funding) return null

  const changeBalanceInclusion = async (checked: boolean) => {
    setLocalError(null)
    try {
      await balanceInclusion.mutateAsync({
        include_account_balance: checked,
        expected_state: goalExpectedState(goal),
        idempotency_key: createGoalCommandIdempotencyKey('balance-inclusion', goal.id),
      })
    } catch (error) {
      setLocalError(fundingErrorMessage(error))
    }
  }

  return (
    <div className="mt-4 border-t border-zinc-100 pt-3">
      {funding.funding_mode === 'existing' ? (
        <div className="flex min-h-9 items-center justify-between gap-4">
          <label className="text-xs text-zinc-700" htmlFor={`goal-balance-${goal.id}`}>
            Include account balance
          </label>
          <Switch
            id={`goal-balance-${goal.id}`}
            checked={funding.include_account_balance}
            onCheckedChange={(checked) => void changeBalanceInclusion(checked)}
            disabled={balanceInclusion.isPending}
          />
        </div>
      ) : null}

      <div className={funding.funding_mode === 'existing' ? 'mt-3' : undefined}>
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

      {(localError ?? fundingErrorMessage(history.error)) ? (
        <p className="mt-2 text-xs text-red-600" role="alert">
          {localError ?? fundingErrorMessage(history.error)}
        </p>
      ) : null}
    </div>
  )
}
