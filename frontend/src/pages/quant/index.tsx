import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { useGoals } from '@/components/goals/api'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { QUANT_OVERVIEW_CASH_FLOW_MONTHS, useQuantDeepscan } from '@/components/transactions/api'
import {
  DAILY_TREND_MAX_DAYS,
  daySpanInclusive,
  getPeriodDates,
} from '@/components/transactions/periodRange'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { useMemo, useState } from 'react'
import { OverviewBudgetPaceCard } from './OverviewBudgetPaceCard'
import { OverviewKpiRow } from './OverviewKpiRow'
import { OverviewRecentActivity } from './OverviewRecentActivity'
import { OverviewSidebar } from './OverviewSidebar'
import { OverviewSpendingPanel, OverviewWealthTrendPanel } from './OverviewWealthSpendPanel'

/**
 * Pin deepscan overview daily series to the page PeriodSelector range when the
 * span is short enough for day granularity (30d, MTD, Last month, short custom).
 */
function overviewDailyWindow(
  startDate: string | undefined,
  endDate: string | undefined
): { rangeStart?: string; anchorDate?: string } {
  if (!startDate || !endDate) return {}
  if (daySpanInclusive(startDate, endDate) > DAILY_TREND_MAX_DAYS) return {}
  return { rangeStart: startDate, anchorDate: endDate }
}

export function QuantPage() {
  const timezone = useProfileTimezone()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const [period, setPeriod] = useState<Period>('mtd')
  const [customStartDate, setCustomStartDate] = useState('')
  const [customEndDate, setCustomEndDate] = useState('')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const today = useMemo(() => new Date(), [])

  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end
  const { rangeStart: overviewRangeStart, anchorDate: overviewAnchorDate } = useMemo(
    () => overviewDailyWindow(startDate, endDate),
    [startDate, endDate]
  )

  const { data: quantReport, isLoading: quantLoading } = useQuantDeepscan({
    cashFlowMonths: QUANT_OVERVIEW_CASH_FLOW_MONTHS,
    overviewAnchorDate,
    overviewRangeStart,
  })

  const { data: goalsData, isLoading: goalsLoading } = useGoals(false)

  const expenseOverview1m = quantReport?.metrics?.expense_overview_1m
  const incomeOverview1m = quantReport?.metrics?.income_overview_1m
  const monthlySnapshots = quantReport?.metrics?.monthly_snapshots
  const resilienceFloor = quantReport?.metrics?.resilience_floor

  return (
    <div className="vestry-compact-typography vestry-quant-typography flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Overview' }]} />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto xl:overflow-hidden">
        <main
          className="vestry-page-container grid min-h-full w-full grid-cols-1 gap-4 overflow-x-hidden p-4 select-none xl:h-full xl:min-h-0 xl:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] xl:grid-rows-[auto_minmax(0,1fr)] [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          {/* Full-width period chrome so KPI cards and the aside share one top edge. */}
          <div className="col-span-full -mt-2 pt-2">
            <PeriodSelector
              value={period}
              onChange={setPeriod}
              onCustomRequest={() => setCustomPickerOpen(true)}
              startDate={startDate}
              endDate={endDate}
              timezone={timezone}
            />
          </div>

          <section className="relative flex min-h-0 w-full flex-col overflow-visible xl:min-h-0">
            <div className="scrollbar-hide -mx-2 min-h-0 flex-1 overflow-visible px-2 xl:overflow-y-auto xl:pr-3">
              <div className="flex flex-col gap-4 pb-4">
                <OverviewKpiRow
                  report={quantReport}
                  reportingCurrency={reportingCurrency}
                  isLoading={
                    quantLoading || goalsLoading || reportingCurrencyLoading || !reportingCurrency
                  }
                  savingsGoals={goalsData?.goals}
                  startDate={startDate}
                  endDate={endDate}
                />

                <OverviewWealthTrendPanel
                  monthlySnapshots={monthlySnapshots}
                  resilienceFloor={resilienceFloor}
                  expenseOverview1m={expenseOverview1m}
                  incomeOverview1m={incomeOverview1m}
                  cashFlow={quantReport?.metrics?.cash_flow}
                  liveNetWorth={quantReport?.metrics?.net_worth?.net_worth}
                  startDate={startDate}
                  endDate={endDate}
                  isLoading={quantLoading}
                  baseCurrency={reportingCurrency}
                />

                <OverviewRecentActivity startDate={startDate} endDate={endDate} />
              </div>
            </div>
          </section>

          <aside className="scrollbar-hide -mx-2 min-w-0 px-2 xl:min-h-0 xl:overflow-y-auto">
            <div className="flex min-w-0 flex-col gap-4 pb-4">
              <OverviewBudgetPaceCard date={today} />
              <OverviewSpendingPanel
                startDate={startDate}
                endDate={endDate}
                isLoading={quantLoading}
                baseCurrency={reportingCurrency}
              />
              <OverviewSidebar className="min-w-0" baseCurrency={reportingCurrency} />
            </div>
          </aside>
        </main>
      </div>

      <TransactionDateRangeDialog
        open={customPickerOpen}
        onOpenChange={setCustomPickerOpen}
        startDate={customStartDate || startDate || ''}
        endDate={customEndDate || endDate || ''}
        onApply={(nextStart, nextEnd) => {
          setCustomStartDate(nextStart)
          setCustomEndDate(nextEnd)
          setPeriod('custom')
          setCustomPickerOpen(false)
        }}
      />
    </div>
  )
}

export default QuantPage
