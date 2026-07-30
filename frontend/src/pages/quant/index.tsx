import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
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
import { type CSSProperties, useMemo, useState } from 'react'
import { OverviewAutomationPreview, OverviewExpertTeam } from './OverviewAutomationPreview'
import { OverviewKpiRow } from './OverviewKpiRow'
import { OverviewQuickActions } from './OverviewQuickActions'
import { OverviewRecentActivity } from './OverviewRecentActivity'
import { OverviewSidebar } from './OverviewSidebar'
import { OverviewSpendingPanel, OverviewWealthTrendPanel } from './OverviewWealthSpendPanel'

const FINANCIAL_POSITION_CARD_EDGE_CLASS =
  '[&>div]:ring-1 [&>div]:ring-black/[0.035] [&>div]:shadow-[0_1px_4px_rgba(0,0,0,0.012)]'

const OVERVIEW_TYPOGRAPHY_STYLE = {
  '--vestry-type-display-weight': 500,
  '--vestry-type-money-weight': 400,
} as CSSProperties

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

  const expenseOverview1m = quantReport?.metrics?.expense_overview_1m
  const incomeOverview1m = quantReport?.metrics?.income_overview_1m
  const monthlySnapshots = quantReport?.metrics?.monthly_snapshots
  const resilienceFloor = quantReport?.metrics?.resilience_floor

  return (
    <div
      style={OVERVIEW_TYPOGRAPHY_STYLE}
      className="vestry-compact-typography vestry-quant-typography flex min-h-0 w-full flex-1 flex-col bg-white font-sans text-foreground"
    >
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Overview' }]}
        actions={
          <PeriodSelector
            value={period}
            onChange={setPeriod}
            onCustomRequest={() => setCustomPickerOpen(true)}
            startDate={startDate}
            endDate={endDate}
            timezone={timezone}
            className="electron-no-drag flex-nowrap"
          />
        }
      />

      <div className="scrollbar-hide min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 pb-8 select-none [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          <OverviewAutomationPreview
            showExpertTeam={false}
            kpiRow={
              <OverviewKpiRow
                report={quantReport}
                reportingCurrency={reportingCurrency}
                isLoading={quantLoading || reportingCurrencyLoading || !reportingCurrency}
                startDate={startDate}
                endDate={endDate}
              />
            }
          />

          <section aria-label="Financial position">
            <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,25rem)]">
              <div className="flex min-w-0 flex-col gap-4">
                <OverviewExpertTeam />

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
                  className={FINANCIAL_POSITION_CARD_EDGE_CLASS}
                />

                <OverviewSidebar
                  className={`min-w-0 ${FINANCIAL_POSITION_CARD_EDGE_CLASS}`}
                  baseCurrency={reportingCurrency}
                />
              </div>

              <aside className="flex min-w-0 flex-col gap-4">
                <OverviewSpendingPanel
                  startDate={startDate}
                  endDate={endDate}
                  isLoading={quantLoading}
                  baseCurrency={reportingCurrency}
                  className={FINANCIAL_POSITION_CARD_EDGE_CLASS}
                />
                <OverviewQuickActions className={FINANCIAL_POSITION_CARD_EDGE_CLASS} />
                <OverviewRecentActivity
                  startDate={startDate}
                  endDate={endDate}
                  className={FINANCIAL_POSITION_CARD_EDGE_CLASS}
                />
              </aside>
            </div>
          </section>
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
