import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { usePiggyBanks } from '@/components/savings'
import { useQuantDeepscan } from '@/components/transactions/api'
import {
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Separator } from '@/components/ui/separator'
import { useMemo, useState } from 'react'
import { type IncomeKpiWindow, OverviewKpiRow } from './OverviewKpiRow'
import { OverviewSidebar } from './OverviewSidebar'
import { RecentTransactionsCard } from './RecentTransactionsCard'
import { OVERVIEW_CASHFLOW_MONTHS, SpendingSummaryCard } from './SpendingSummaryCard'

function getLocalIsoDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function QuantPage() {
  /** Overview summary defaults to the unfiltered ledger view; user can opt into a business tag. */
  const [spendTag, setSpendTag] = useState<string | undefined>(undefined)
  const [kpiWindow, setKpiWindow] = useState<IncomeKpiWindow>('month')
  const [periodAnchorDate, setPeriodAnchorDate] = useState(() => new Date())
  const overviewAnchorDate = useMemo(() => getLocalIsoDate(periodAnchorDate), [periodAnchorDate])
  const { data: businessTagsData } = useTransactionBusinessTags()
  const spendTagOptions = useMemo(
    () => resolveBusinessTagOptions(businessTagsData),
    [businessTagsData]
  )

  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan({
    cashFlowMonths: OVERVIEW_CASHFLOW_MONTHS,
    overviewAnchorDate,
  })
  const { data: spendTaggedReport, isLoading: spendTaggedLoading } = useQuantDeepscan({
    cashFlowMonths: OVERVIEW_CASHFLOW_MONTHS,
    tag: spendTag,
    overviewAnchorDate,
    enabled: Boolean(spendTag),
  })
  const spendReport = spendTag ? spendTaggedReport : quantReport
  const spendLoading = quantLoading || (Boolean(spendTag) && spendTaggedLoading)

  const { data: piggyData, isLoading: piggyLoading } = usePiggyBanks()

  const cashFlow = spendReport?.metrics?.cash_flow
  const expenseOverview1m = spendReport?.metrics?.expense_overview_1m
  const incomeOverview1m = spendReport?.metrics?.income_overview_1m
  const topExpenses = spendReport?.metrics?.top_expenses
  const incomeSummary = spendReport?.metrics?.income_summary

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Overview' }]} className="px-4" />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <main
          className="flex w-full flex-col gap-8 p-4 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          <OverviewKpiRow
            report={quantReport}
            isLoading={quantLoading || piggyLoading}
            piggyBanks={piggyData?.piggy_banks}
            kpiWindow={kpiWindow}
            onKpiWindowChange={setKpiWindow}
            periodAnchorDate={periodAnchorDate}
            onPeriodAnchorDateChange={setPeriodAnchorDate}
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
              kpiWindow={kpiWindow}
              periodAnchorDate={periodAnchorDate}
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
