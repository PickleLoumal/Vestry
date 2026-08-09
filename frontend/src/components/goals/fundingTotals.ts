import type { Goal } from './api'
import { addGoalDecimals } from './goalDecimal'

export type GoalFundingKpiUnavailableReason = 'mixed-currencies' | 'reporting-conversion-required'

export type GoalFundingKpi = {
  fundingTotal: string | null
  fundingTargetTotal: string | null
  unavailableReason: GoalFundingKpiUnavailableReason | null
}

type ActiveFundedGoal = Goal & {
  funding: NonNullable<Goal['funding']>
  definition: Goal['definition'] & {
    funding_plan: NonNullable<Goal['definition']['funding_plan']>
  }
}

function isActiveFundedGoal(goal: Goal): goal is ActiveFundedGoal {
  return (
    goal.lifecycle_state === 'active' &&
    goal.funding !== null &&
    goal.definition.funding_plan !== null
  )
}

export function goalFundingKpiUnavailableText(
  reason: GoalFundingKpiUnavailableReason | null
): string | null {
  if (reason === 'mixed-currencies') return 'Mixed currencies · reporting total unavailable'
  if (reason === 'reporting-conversion-required') return 'FX conversion unavailable'
  return null
}

/**
 * Goal funding amounts are native-currency values. Until the Goal API exposes a
 * reporting-currency amount, only aggregate rows already denominated in the
 * requested reporting currency. Returning null is intentional: a partial or
 * cross-currency native sum would be a fabricated reporting total.
 */
export function aggregateGoalFundingKpi(
  goals: Goal[] | undefined,
  reportingCurrency: string | null | undefined
): GoalFundingKpi {
  const fundedGoals = (goals ?? []).filter(isActiveFundedGoal)
  const normalizedReportingCurrency = reportingCurrency?.trim().toUpperCase() ?? ''
  const nativeCurrencies = new Set(
    fundedGoals.map((goal) => goal.definition.funding_plan.currency.trim().toUpperCase())
  )
  const unavailableReason =
    nativeCurrencies.size > 1
      ? 'mixed-currencies'
      : nativeCurrencies.size === 1 && !nativeCurrencies.has(normalizedReportingCurrency)
        ? 'reporting-conversion-required'
        : null
  if (unavailableReason) {
    return { fundingTotal: null, fundingTargetTotal: null, unavailableReason }
  }
  const sumExact = (values: string[]) =>
    values.reduce((sum, value) => {
      const next = addGoalDecimals(sum, value)
      if (next === null) throw new TypeError('Goal funding amount is not a canonical Decimal')
      return next
    }, '0')
  const fundingTotal = sumExact(fundedGoals.map((goal) => goal.funding.current_amount))
  const fundingTargetTotal = sumExact(
    fundedGoals.flatMap((goal) => {
      const target = goal.definition.funding_plan.target_amount
      return target === null ? [] : [target]
    })
  )
  return { fundingTotal, fundingTargetTotal, unavailableReason: null }
}
