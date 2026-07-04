import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { usePiggyBanks } from '@/components/savings'
import { useQuantDeepscan } from '@/components/transactions/api'
import { useMemo, useState } from 'react'
import { OverviewBudgetPaceCard } from './OverviewBudgetPaceCard'
import { type IncomeKpiWindow, OverviewKpiRow } from './OverviewKpiRow'
import { OverviewSidebar } from './OverviewSidebar'
import { OverviewSpendingPanel, OverviewWealthTrendPanel } from './OverviewWealthSpendPanel'
import { QuantOverviewChatDock } from './QuantOverviewChatDock'
import { OVERVIEW_CASHFLOW_MONTHS } from './SpendingSummaryCard'

function getLocalIsoDate(date: Date): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function QuantPage() {
  const [kpiWindow, setKpiWindow] = useState<IncomeKpiWindow>('month')
  const [periodAnchorDate, setPeriodAnchorDate] = useState(() => new Date())
  const overviewAnchorDate = useMemo(() => getLocalIsoDate(periodAnchorDate), [periodAnchorDate])

  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan({
    cashFlowMonths: OVERVIEW_CASHFLOW_MONTHS,
    overviewAnchorDate,
  })

  const { data: piggyData, isLoading: piggyLoading } = usePiggyBanks()

  const cashFlow = quantReport?.metrics?.cash_flow
  const expenseOverview1m = quantReport?.metrics?.expense_overview_1m
  const incomeOverview1m = quantReport?.metrics?.income_overview_1m
  const monthlySnapshots = quantReport?.metrics?.monthly_snapshots
  const resilienceFloor = quantReport?.metrics?.resilience_floor
  const reportingCurrency = quantReport?.metrics?.net_worth?.reporting_currency ?? 'HKD'

  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Overview' }]} />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto xl:overflow-hidden">
        <main
          className="mx-auto grid min-h-full w-full max-w-[82rem] grid-cols-1 gap-4 p-3 select-none xl:h-full xl:min-h-0 xl:grid-cols-[minmax(0,56rem)_minmax(0,25rem)] [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          <section className="relative flex min-h-[calc(100vh-7rem)] w-full max-w-4xl flex-col overflow-visible xl:min-h-0">
            <div className="scrollbar-hide -mx-2 min-h-0 flex-1 overflow-visible px-2 xl:overflow-y-auto xl:pr-3">
              <div className="-mt-2 flex flex-col gap-4 pb-40 pt-2">
                <OverviewKpiRow
                  report={quantReport}
                  isLoading={quantLoading || piggyLoading}
                  piggyBanks={piggyData?.piggy_banks}
                  piggySummary={piggyData}
                  kpiWindow={kpiWindow}
                  onKpiWindowChange={setKpiWindow}
                  periodAnchorDate={periodAnchorDate}
                  onPeriodAnchorDateChange={setPeriodAnchorDate}
                  cardGridClassName="xl:grid-cols-2"
                />

                <OverviewWealthTrendPanel
                  monthlySnapshots={monthlySnapshots}
                  resilienceFloor={resilienceFloor}
                  expenseOverview1m={expenseOverview1m}
                  incomeOverview1m={incomeOverview1m}
                  periodAnchorDate={periodAnchorDate}
                  isLoading={quantLoading}
                  baseCurrency={reportingCurrency}
                />
              </div>
            </div>

            <QuantOverviewChatDock />
          </section>

          <aside className="scrollbar-hide -mx-2 -mt-3 min-w-0 px-2 pt-3 xl:min-h-0 xl:overflow-y-auto">
            <div className="flex min-w-0 flex-col gap-4 pb-4">
              <OverviewBudgetPaceCard date={periodAnchorDate} />
              <OverviewSpendingPanel
                cashFlow={cashFlow}
                expenseOverview1m={expenseOverview1m}
                kpiWindow={kpiWindow}
                periodAnchorDate={periodAnchorDate}
                isLoading={quantLoading}
                baseCurrency={reportingCurrency}
              />
              <OverviewSidebar className="min-w-0" baseCurrency={reportingCurrency} />
            </div>
          </aside>
        </main>
      </div>
    </div>
  )
}

export default QuantPage
