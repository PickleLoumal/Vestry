import type { Goal } from './api'

export type SavingsGoalKpiUnavailableReason = 'mixed-currencies' | 'reporting-conversion-required'

export type SavingsGoalKpi = {
  savingsTotal: number | null
  savingsTargetTotal: number | null
  unavailableReason: SavingsGoalKpiUnavailableReason | null
}

export function savingsGoalKpiUnavailableText(
  reason: SavingsGoalKpiUnavailableReason | null
): string | null {
  if (reason === 'mixed-currencies') return 'Mixed currencies · reporting total unavailable'
  if (reason === 'reporting-conversion-required') return 'FX conversion unavailable'
  return null
}

/**
 * Goal savings amounts are native-currency values. Until the Goal API exposes a
 * reporting-currency amount, only aggregate rows already denominated in the
 * requested reporting currency. Returning null is intentional: a partial or
 * cross-currency native sum would be a fabricated reporting total.
 */
export function aggregateSavingsGoalKpi(
  goals: Goal[] | undefined,
  reportingCurrency: string | null | undefined
): SavingsGoalKpi {
  const savingsGoals = (goals ?? []).filter(
    (goal) =>
      goal.kind === 'savings' &&
      goal.savings != null &&
      (goal.status === 'active' || goal.status === 'completed')
  )
  const normalizedReportingCurrency = reportingCurrency?.trim().toUpperCase() ?? ''
  const nativeCurrencies = new Set(
    savingsGoals.map((goal) => goal.savings?.funding_account.currency_code.trim().toUpperCase())
  )
  const unavailableReason =
    nativeCurrencies.size > 1
      ? 'mixed-currencies'
      : nativeCurrencies.size === 1 && !nativeCurrencies.has(normalizedReportingCurrency)
        ? 'reporting-conversion-required'
        : null
  if (unavailableReason) {
    return { savingsTotal: null, savingsTargetTotal: null, unavailableReason }
  }
  const savingsTotal = savingsGoals.reduce((sum, goal) => {
    const amount = goal.savings?.current_amount
    return typeof amount === 'number' && Number.isFinite(amount) ? sum + amount : sum
  }, 0)
  const savingsTargetTotal = savingsGoals.reduce((sum, goal) => {
    const target = goal.savings?.target_amount
    return typeof target === 'number' && Number.isFinite(target) && target > 0 ? sum + target : sum
  }, 0)
  return { savingsTotal, savingsTargetTotal, unavailableReason: null }
}
