import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { usePiggyBanks } from '@/components/savings'
import { useQuantDeepscan } from '@/components/transactions/api'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Separator } from '@/components/ui/separator'
import { useBudgetComparisonBudgetsComparisonGet } from '@/shared/api/generated/endpoints/budgets/budgets'
import { BUSINESS_TAG_FALLBACK } from '@/shared/businessTags'
import { useMemo, useState } from 'react'
import { OverviewKpiRow } from './OverviewKpiRow'
import { OverviewSidebar } from './OverviewSidebar'
import { RecentTransactionsCard } from './RecentTransactionsCard'
import { OVERVIEW_CASHFLOW_MONTHS, SpendingSummaryCard } from './SpendingSummaryCard'
import { getCurrentBudgetMonthValue } from './overviewBudgetPeriod'

/** Quant spending card default filter: 日常开支 + expense + W are set in `SpendingSummaryCard`. */
const DEFAULT_QUANT_SPEND_TAG = BUSINESS_TAG_FALLBACK[1]

export function QuantPage() {
  const [spendTag, setSpendTag] = useState<string | undefined>(DEFAULT_QUANT_SPEND_TAG)
  const { data: businessTagsData } = useTransactionBusinessTags()
  const spendTagOptions = useMemo(
    () => resolveBusinessTagOptions(businessTagsData),
    [businessTagsData]
  )

  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan(OVERVIEW_CASHFLOW_MONTHS)
  const { data: spendTaggedReport, isLoading: spendTaggedLoading } = useQuantDeepscan({
    cashFlowMonths: OVERVIEW_CASHFLOW_MONTHS,
    tag: spendTag,
    enabled: Boolean(spendTag),
  })
  const spendReport = spendTag ? spendTaggedReport : quantReport
  const spendLoading = quantLoading || (Boolean(spendTag) && spendTaggedLoading)

  const { data: piggyData, isLoading: piggyLoading } = usePiggyBanks()
  const budgetMonth = getCurrentBudgetMonthValue()
  const { data: tagBudgetData, isLoading: tagBudgetLoading } =
    useBudgetComparisonBudgetsComparisonGet({
      period_type: 'month',
      period_value: budgetMonth,
      scope_family: 'tag',
    })

  const cashFlow = spendReport?.metrics?.cash_flow
  const expenseOverview1m = spendReport?.metrics?.expense_overview_1m
  const incomeOverview1m = spendReport?.metrics?.income_overview_1m
  const topExpenses = spendReport?.metrics?.top_expenses
  const incomeSummary = spendReport?.metrics?.income_summary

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

          <div className="flex w-full min-w-0 flex-col gap-8">
            <SpendingSummaryCard
              cashFlow={cashFlow}
              isLoading={spendLoading}
              expenseOverview1m={expenseOverview1m}
              incomeOverview1m={incomeOverview1m}
              topExpenses={topExpenses}
              incomeSummary={incomeSummary}
              spendTag={spendTag}
              onSpendTagChange={setSpendTag}
              spendTagOptions={spendTagOptions}
            />
            <div className="grid w-full grid-cols-1 gap-8 lg:grid-cols-3 lg:gap-10">
              <div className="min-w-0 lg:col-span-2">
                <RecentTransactionsCard />
              </div>
              <OverviewSidebar className="min-w-0" />
            </div>
          </div>
        </main>
      </div>
    </div>
  )
}

export default QuantPage
