import type { BudgetPlanResponse } from '@/shared/api/budgetPlan'
import { BudgetInsight } from './BudgetInsight'
import { BudgetOverviewPanels } from './BudgetOverviewPanels'
import { BudgetUtilizationHistory } from './BudgetUtilizationHistory'
import { MonthlyPaceCard } from './MonthlyPaceCard'

/** The same budget history, pace and daily insight on Budgeting and Overview. */
export function BudgetOverview({
  plan,
  onSelectMonth,
}: {
  plan: BudgetPlanResponse
  onSelectMonth: (month: string) => void
}) {
  return (
    <BudgetOverviewPanels>
      <BudgetUtilizationHistory
        timezone={plan.timezone}
        selectedMonth={plan.month}
        onSelectMonth={onSelectMonth}
      />
      <MonthlyPaceCard plan={plan} insight={<BudgetInsight plan={plan} />} />
    </BudgetOverviewPanels>
  )
}
