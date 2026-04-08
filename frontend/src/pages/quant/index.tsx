import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { usePiggyBanks } from '@/components/savings'
import { useQuantDeepscan } from '@/components/transactions/api'
import { Separator } from '@/components/ui/separator'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import { OverviewKpiRow } from './OverviewKpiRow'
import { OverviewSidebar } from './OverviewSidebar'
import { RecentTransactionsCard } from './RecentTransactionsCard'
import { OVERVIEW_CASHFLOW_MONTHS, SpendingSummaryCard } from './SpendingSummaryCard'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

export function QuantPage() {
  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan(OVERVIEW_CASHFLOW_MONTHS)
  const { data: piggyData, isLoading: piggyLoading } = usePiggyBanks()
  const budgetMonth = getCurrentBudgetMonthValue()
  const { data: tagBudgetData, isLoading: tagBudgetLoading } =
    useBudgetComparisonBudgetsComparisonGet({
      period_type: 'month',
      period_value: budgetMonth,
      scope_family: 'tag',
    })

  const cashFlow = quantReport?.metrics?.cash_flow
  const expenseOverview1m = quantReport?.metrics?.expense_overview_1m
  const expenseMtdMonth = quantReport?.metrics?.expense_mtd_month

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Overview' }]} />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-8 p-6 lg:p-8 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          <OverviewKpiRow
            report={quantReport}
            isLoading={quantLoading || piggyLoading || tagBudgetLoading}
            piggyBanks={piggyData?.piggy_banks}
            tagBudgetComparison={tagBudgetData}
          />

          <Separator className="bg-zinc-200/70" decorative />

          <div className="grid w-full grid-cols-1 gap-8 lg:grid-cols-3 lg:gap-10">
            <div className="flex min-w-0 flex-col gap-8 lg:col-span-2">
              <SpendingSummaryCard
                cashFlow={cashFlow}
                isLoading={quantLoading}
                expenseOverview1m={expenseOverview1m}
                expenseMtdMonth={expenseMtdMonth}
              />
              <RecentTransactionsCard />
            </div>
            <OverviewSidebar className="min-w-0" />
          </div>
        </main>
      </div>
    </div>
  )
}

export default QuantPage
