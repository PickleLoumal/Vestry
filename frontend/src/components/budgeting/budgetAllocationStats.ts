import type { ReactNode } from 'react'

export type BudgetPlanAllocationStats = {
  meanAmount: number | null
  standardDeviationAmount: number | null
  coefficientOfVariation: number | null
  p75Amount: number | null
  p90Amount: number | null
  p95Amount: number | null
  activeMonths: number | null
  zeroMonths: number | null
}

const budgetPlanVolatilityLabel = (coefficientOfVariation: number | null): string | null => {
  if (coefficientOfVariation === null) return null
  if (coefficientOfVariation < 0.15) return 'Stable'
  if (coefficientOfVariation < 0.6) return 'Variable'
  return 'Volatile'
}

type BudgetPlanStatsHoverRow = { label: string; value: ReactNode }
type BudgetPlanStatsHoverGroup = { title: string; rows: BudgetPlanStatsHoverRow[] }

const isBudgetPlanStatNumber = (value: number | null | undefined): value is number =>
  value !== null && value !== undefined

const budgetPlanStatsCvLabel = (stats: BudgetPlanAllocationStats | null): string | null => {
  if (!isBudgetPlanStatNumber(stats?.coefficientOfVariation)) return null
  const volatilityLabel = budgetPlanVolatilityLabel(stats.coefficientOfVariation) ?? 'Measured'
  return `${volatilityLabel} · ${Math.round(stats.coefficientOfVariation * 100)}%`
}

const budgetPlanMoneyStatsRow = (
  label: string,
  amount: number | null | undefined,
  renderMoney: (amount: number) => ReactNode
): BudgetPlanStatsHoverRow | null =>
  isBudgetPlanStatNumber(amount) ? { label, value: renderMoney(amount) } : null

const budgetPlanTextStatsRow = (
  label: string,
  value: ReactNode | null | undefined
): BudgetPlanStatsHoverRow | null => (value ? { label, value } : null)

const compactBudgetPlanRows = (
  rows: Array<BudgetPlanStatsHoverRow | null>
): BudgetPlanStatsHoverRow[] =>
  rows.filter((entry): entry is BudgetPlanStatsHoverRow => entry !== null)

export const budgetAllocationStatsGroups = (
  row: {
    amount: number
    threeMonthAverage: number | null
    allocationStats: BudgetPlanAllocationStats | null
  },
  renderMoney: (amount: number) => ReactNode
): BudgetPlanStatsHoverGroup[] => {
  const stats = row.allocationStats
  const meanAmount = stats?.meanAmount ?? row.threeMonthAverage
  const reserveHint =
    isBudgetPlanStatNumber(stats?.p90Amount) && isBudgetPlanStatNumber(stats?.p75Amount)
      ? Math.max(0, stats.p90Amount - stats.p75Amount)
      : null
  const bufferNeed = isBudgetPlanStatNumber(stats?.p90Amount)
    ? Math.max(0, stats.p90Amount - row.amount)
    : null
  const cvLabel = budgetPlanStatsCvLabel(stats)
  const totalSampleMonths =
    isBudgetPlanStatNumber(stats?.activeMonths) && isBudgetPlanStatNumber(stats?.zeroMonths)
      ? stats.activeMonths + stats.zeroMonths
      : null

  return [
    {
      title: 'Sample',
      rows: compactBudgetPlanRows([
        totalSampleMonths !== null ? { label: 'Window', value: `${totalSampleMonths} mo` } : null,
        isBudgetPlanStatNumber(stats?.activeMonths)
          ? { label: 'Active', value: `${stats.activeMonths} mo` }
          : null,
        isBudgetPlanStatNumber(stats?.zeroMonths)
          ? { label: 'Zero', value: `${stats.zeroMonths} mo` }
          : null,
      ]),
    },
    {
      title: 'Center',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('Mean', meanAmount, renderMoney),
        budgetPlanMoneyStatsRow('3 mo avg', row.threeMonthAverage, renderMoney),
      ]),
    },
    {
      title: 'Spread',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('SD', stats?.standardDeviationAmount, renderMoney),
        budgetPlanTextStatsRow('CV', cvLabel),
      ]),
    },
    {
      title: 'Percentiles',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('P75 target', stats?.p75Amount, renderMoney),
        budgetPlanMoneyStatsRow('P90 reserve', stats?.p90Amount, renderMoney),
        budgetPlanMoneyStatsRow('P95 tail', stats?.p95Amount, renderMoney),
      ]),
    },
    {
      title: 'Budget read',
      rows: compactBudgetPlanRows([
        budgetPlanMoneyStatsRow('Current target', row.amount, renderMoney),
        budgetPlanMoneyStatsRow('Reserve hint', reserveHint, renderMoney),
        budgetPlanMoneyStatsRow('Buffer need', bufferNeed, renderMoney),
      ]),
    },
  ].filter((group) => group.rows.length > 0)
}
