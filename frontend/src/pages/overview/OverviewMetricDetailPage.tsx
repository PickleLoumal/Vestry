import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { type Period, PeriodSelector } from '@/components/transactions/PeriodSelector'
import { TransactionDateRangeDialog } from '@/components/transactions/TransactionDateRangeDialog'
import {
  OVERVIEW_CASH_FLOW_MONTHS,
  useFinancialReport,
  useOverviewPeriod,
} from '@/components/transactions/api'
import { getPeriodDates } from '@/components/transactions/periodRange'
import { useProfileTimezone } from '@/hooks/useProfileTimezone'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'
import { type CSSProperties, useMemo, useState } from 'react'
import { Navigate, useParams, useSearchParams } from 'react-router'
import { OverviewWealthTrendPanel } from './OverviewWealthSpendPanel'
import { OVERVIEW_METRIC_ROUTES, isOverviewMetricRouteKey } from './overviewMetricRoutes'

const DETAIL_TYPOGRAPHY_STYLE = {
  '--vestry-type-display-weight': 500,
  '--vestry-type-money-weight': 400,
} as CSSProperties

const PERIODS = new Set<Period>(['3m', '6m', '30d', 'mtd', 'last_month', 'ytd', 'custom'])

function periodFromSearch(value: string | null): Period {
  return value != null && PERIODS.has(value as Period) ? (value as Period) : 'mtd'
}

export function OverviewMetricDetailPage() {
  const { metric: routeMetric } = useParams<{ metric: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const timezone = useProfileTimezone()
  const { currency: reportingCurrency, isLoading: reportingCurrencyLoading } =
    useReportingCurrency()
  const [period, setPeriodState] = useState<Period>(() =>
    periodFromSearch(searchParams.get('period'))
  )
  const [customStartDate, setCustomStartDate] = useState(() => searchParams.get('start') ?? '')
  const [customEndDate, setCustomEndDate] = useState(() => searchParams.get('end') ?? '')
  const [customPickerOpen, setCustomPickerOpen] = useState(false)
  const periodDates = useMemo(() => getPeriodDates(period, timezone), [period, timezone])
  const startDate = period === 'custom' ? customStartDate : periodDates?.start
  const endDate = period === 'custom' ? customEndDate : periodDates?.end

  const { data: overviewPeriod, isPending: overviewPeriodPending } = useOverviewPeriod(
    startDate,
    endDate
  )
  const { data: financialReport, isLoading: reportLoading } = useFinancialReport({
    cashFlowMonths: OVERVIEW_CASH_FLOW_MONTHS,
    enabled: routeMetric === 'net-worth',
  })

  if (!isOverviewMetricRouteKey(routeMetric)) {
    return <Navigate to="/overview" replace />
  }

  const config = OVERVIEW_METRIC_ROUTES[routeMetric]
  const resilienceFloor =
    config.metric === 'net_worth' ? financialReport?.metrics?.resilience_floor : undefined

  const setPeriod = (nextPeriod: Period) => {
    setPeriodState(nextPeriod)
    setSearchParams({ period: nextPeriod }, { replace: true })
  }

  return (
    <div
      style={DETAIL_TYPOGRAPHY_STYLE}
      className="vestry-compact-typography vestry-overview-typography flex min-h-0 w-full flex-1 flex-col bg-background font-sans text-foreground"
    >
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Overview', to: '/overview' }, { label: config.label }]}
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
          className="vestry-page-container mx-auto min-h-full w-full overflow-x-hidden p-4 pb-8 select-none lg:w-[70%]"
          aria-label={`${config.label} detail`}
        >
          <OverviewWealthTrendPanel
            period={overviewPeriod}
            resilienceFloor={resilienceFloor}
            isLoading={
              overviewPeriodPending ||
              reportingCurrencyLoading ||
              !reportingCurrency ||
              (config.metric === 'net_worth' && reportLoading)
            }
            baseCurrency={reportingCurrency ?? undefined}
            metric={config.metric}
            showMetricToggle={false}
            className="[&>div]:ring-1 [&>div]:ring-black/[0.035] [&>div]:shadow-[0_1px_4px_rgba(0,0,0,calc(0.012*var(--shadow-strength)))]"
          />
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
          setPeriodState('custom')
          setSearchParams({ period: 'custom', start: nextStart, end: nextEnd }, { replace: true })
          setCustomPickerOpen(false)
        }}
      />
    </div>
  )
}

export default OverviewMetricDetailPage
