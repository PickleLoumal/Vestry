import { useNavigationState, useNavigationScroll } from '@/components/layout/NavigationState'
import { WORKSPACE_PAGE_CONTAINER_CLASS } from '@/components/layout/workspacePageLayout'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { BudgetOverview } from '@/components/budgeting/BudgetOverview'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import { useQuantOverviewPeriod } from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useLocalDateKey } from '@/hooks/useLocalDateKey'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { cn } from '@/lib/utils'
import { useBudgetPlan } from '@/shared/api/budgetPlan'
import { useQueryClient } from '@tanstack/react-query'
import { type CSSProperties, useEffect, useMemo, useState } from 'react'
import { OverviewAutomationPreview, OverviewExpertTeam } from './OverviewAutomationPreview'
import { OverviewKpiRow } from './OverviewKpiRow'
import { WeeklySummary } from './WeeklySummary'
import { OverviewSidebar } from './OverviewSidebar'
import { prefetchOverviewPresetData } from './overviewPeriodPrefetch'

const OVERVIEW_TYPOGRAPHY_STYLE = {
  '--vestry-type-display-weight': 500,
  '--vestry-type-money-weight': 400,
} as CSSProperties

export function QuantPage() {
  const scrollRef = useNavigationScroll<HTMLDivElement>('overview')
  const queryClient = useQueryClient()
  const timezone = useProfileTimezone()
  const today = useLocalDateKey(timezone)
  const [budgetMonth, setBudgetMonth] = useState<string | null>(null)
  const { data: budgetPlan } = useBudgetPlan(budgetMonth ?? today.slice(0, 7), { asOfDate: today })
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const [period, setPeriod] = useNavigationState<Period>('overview:period', 'mtd')
  const [customStartDate, setCustomStartDate] = useNavigationState('overview:customStartDate', '')
  const [customEndDate, setCustomEndDate] = useNavigationState('overview:customEndDate', '')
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

    const controller = new AbortController()
    const prefetch = () => {
      void prefetchOverviewPresetData(
        queryClient,
        timezone,
        controller.signal
      )
    }

    if (!window.requestIdleCallback) {
      const timeout = window.setTimeout(prefetch, 250)
      return () => {
        controller.abort()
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
      controller.abort()
      window.cancelIdleCallback(idleCallback)
    }
  }, [overviewReady, queryClient, timezone])

  return (
    <div
      style={OVERVIEW_TYPOGRAPHY_STYLE}
      className="vestry-compact-typography vestry-quant-typography flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground"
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

      <div ref={scrollRef} data-overview-scroll className="scrollbar-hide min-h-0 flex-1 overflow-y-auto">
        <main
          className={cn(WORKSPACE_PAGE_CONTAINER_CLASS, 'overflow-x-hidden pb-8')}
          aria-label="Overview"
        >
          <OverviewAutomationPreview
            showExpertTeam={false}
            kpiRow={
              <div className="flex min-w-0 flex-col gap-8">
                <OverviewKpiRow
                  cardGridClassName="gap-x-5"
                  period={overviewPeriod}
                  reportingCurrency={reportingCurrency}
                  selectedPeriod={period}
                  startDate={startDate}
                  endDate={endDate}
                  isLoading={overviewPeriodPending || reportingCurrencyLoading || !reportingCurrency}
                />
                {budgetPlan?.availability === 'available' ? (
                  <BudgetOverview plan={budgetPlan} onSelectMonth={setBudgetMonth} className="gap-x-8" />
                ) : null}
              </div>
            }
          />

          <section aria-label="Financial position">
            <div className="grid min-w-0 grid-cols-1 gap-y-6 gap-x-8 lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)]">
              <div className="flex min-w-0 flex-col gap-8">
                <OverviewExpertTeam />
                <WeeklySummary />
              </div>

              <aside className="flex min-w-0 flex-col gap-8">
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
