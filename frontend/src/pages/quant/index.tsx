import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { useQuantOverviewPeriod } from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { useQueryClient } from '@tanstack/react-query'
import { type CSSProperties, useEffect, useMemo, useState } from 'react'
import { OverviewAutomationPreview, OverviewExpertTeam } from './OverviewAutomationPreview'
import { OverviewKpiRow } from './OverviewKpiRow'
import { OVERVIEW_RECENT_ACTIVITY_LIMIT, OverviewRecentActivity } from './OverviewRecentActivity'
import { OverviewSidebar } from './OverviewSidebar'
import { OverviewSpendingPanel } from './OverviewWealthSpendPanel'
import { prefetchOverviewPresetData } from './overviewPeriodPrefetch'

const OVERVIEW_TYPOGRAPHY_STYLE = {
  '--vestry-type-display-weight': 500,
  '--vestry-type-money-weight': 400,
} as CSSProperties

export function QuantPage() {
  const queryClient = useQueryClient()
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

  const { data: overviewPeriod, isPending: overviewPeriodPending } = useQuantOverviewPeriod(
    startDate,
    endDate
  )
  const overviewReady = Boolean(overviewPeriod)

  useEffect(() => {
    if (!overviewReady) return

    let active = true
    const prefetch = () => {
      void prefetchOverviewPresetData(
        queryClient,
        timezone,
        OVERVIEW_RECENT_ACTIVITY_LIMIT,
        () => active
      )
    }

    if (!window.requestIdleCallback) {
      const timeout = window.setTimeout(prefetch, 250)
      return () => {
        active = false
        window.clearTimeout(timeout)
      }
    }

    const idleCallback = window.requestIdleCallback(
      () => {
        prefetch()
      },
      { timeout: 1_500 }
    )
    return () => {
      active = false
      window.cancelIdleCallback(idleCallback)
    }
  }, [overviewReady, queryClient, timezone])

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

      <div className="scrollbar-hide @container/overview min-h-0 flex-1 overflow-y-auto">
        <main
          className="vestry-page-container mx-auto flex min-h-full w-full flex-col gap-8 overflow-x-hidden p-4 pb-8 select-none @min-[96rem]/overview:w-[70%] [&_input]:select-text [&_textarea]:select-text"
          aria-label="Overview"
        >
          <OverviewAutomationPreview
            showExpertTeam={false}
            kpiRow={
              <OverviewKpiRow
                period={overviewPeriod}
                reportingCurrency={reportingCurrency}
                selectedPeriod={period}
                startDate={startDate}
                endDate={endDate}
                isLoading={overviewPeriodPending || reportingCurrencyLoading || !reportingCurrency}
              />
            }
          />

          <section aria-label="Financial position">
            <div className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,25rem)]">
              <div className="flex min-w-0 flex-col gap-4">
                <OverviewExpertTeam />

                <OverviewRecentActivity
                  startDate={startDate}
                  endDate={endDate}
                  timezone={timezone}
                />
              </div>

              <aside className="flex min-w-0 flex-col gap-4">
                <OverviewSpendingPanel
                  period={overviewPeriod}
                  startDate={startDate}
                  endDate={endDate}
                  isLoading={overviewPeriodPending}
                  baseCurrency={reportingCurrency ?? undefined}
                />
                {reportingCurrency ? (
                  <OverviewSidebar stacked className="min-w-0" baseCurrency={reportingCurrency} />
                ) : null}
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
