import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ledgerPeriodToUtcMs, yearStartUtcMs } from '@/lib/livelineTime'
import { formatCurrency } from '@/lib/utils'
import type { CashFlowItem } from '@/shared/api/types'
import { Liveline, type LivelineSeries } from 'liveline'
import { useMemo, useState } from 'react'

const CASHFLOW_MONTHS = 60

export type SpendingGranularity = 'monthly' | 'yearly'

function buildMonthlyPoints(flow: CashFlowItem[]) {
  const sorted = [...flow].sort((a, b) => a.period.localeCompare(b.period))
  return sorted.map((row) => ({
    period: row.period,
    income: row.income,
    expense: row.expense,
  }))
}

function buildYearlyPoints(flow: CashFlowItem[]) {
  const byYear = new Map<string, { income: number; expense: number }>()
  for (const row of flow) {
    const y = row.period.slice(0, 4)
    const cur = byYear.get(y) ?? { income: 0, expense: 0 }
    cur.income += row.income
    cur.expense += row.expense
    byYear.set(y, cur)
  }
  const years = [...byYear.keys()].sort()
  return years.map((y) => {
    const bucket = byYear.get(y)
    return {
      period: y,
      income: bucket?.income ?? 0,
      expense: bucket?.expense ?? 0,
    }
  })
}

function rowToTime(row: { period: string }, granularity: SpendingGranularity): number {
  if (granularity === 'yearly') {
    const y = Number.parseInt(row.period.slice(0, 4), 10)
    return Number.isFinite(y) ? yearStartUtcMs(y) : 0
  }
  return ledgerPeriodToUtcMs(`${row.period}-01`)
}

export interface SpendingSummaryCardProps {
  cashFlow: CashFlowItem[] | null | undefined
  isLoading: boolean
  className?: string
}

export function SpendingSummaryCard({ cashFlow, isLoading, className }: SpendingSummaryCardProps) {
  const [granularity, setGranularity] = useState<SpendingGranularity>('monthly')

  const rows = useMemo(() => {
    if (!cashFlow?.length) return []
    return granularity === 'monthly' ? buildMonthlyPoints(cashFlow) : buildYearlyPoints(cashFlow)
  }, [cashFlow, granularity])

  const { expenseSeries, primaryData, primaryValue } = useMemo(() => {
    if (rows.length === 0) {
      return {
        expenseSeries: [] as LivelineSeries['data'],
        primaryData: [] as { time: number; value: number }[],
        primaryValue: 0,
      }
    }
    const incomeData = rows.map((r) => ({
      time: rowToTime(r, granularity),
      value: r.income,
    }))
    const expenseData = rows.map((r) => ({
      time: rowToTime(r, granularity),
      value: r.expense,
    }))
    const last = rows[rows.length - 1]
    return {
      expenseSeries: expenseData,
      primaryData: incomeData,
      primaryValue: last.income,
    }
  }, [rows, granularity])

  const series: LivelineSeries[] = useMemo(
    () => [
      {
        id: 'expense',
        label: 'Expense',
        color: '#52525b',
        data: expenseSeries,
        value: rows.length ? rows[rows.length - 1].expense : 0,
      },
    ],
    [expenseSeries, rows]
  )

  return (
    <Card className={className}>
      <CardHeader className="flex flex-row items-center justify-between space-y-0">
        <CardTitle>Spending Summary</CardTitle>
        <Tabs
          value={granularity}
          onValueChange={(v) => setGranularity(v as SpendingGranularity)}
        >
          <TabsList>
            <TabsTrigger value="monthly">Monthly</TabsTrigger>
            <TabsTrigger value="yearly">Yearly</TabsTrigger>
          </TabsList>
        </Tabs>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <Skeleton className="h-[320px] w-full rounded-md" />
        ) : rows.length === 0 ? (
          <div className="flex h-[320px] items-center justify-center rounded-md border border-dashed text-sm text-muted-foreground">
            No cash-flow data yet. Add transactions and run analysis.
          </div>
        ) : (
          <div className="h-[320px] w-full" aria-label="Income and expense chart">
            <Liveline
              className="h-[320px] w-full"
              theme="light"
              color="#d97706"
              data={primaryData}
              value={primaryValue}
              series={series}
              grid
              scrub
              badge={false}
              momentum={false}
              fill
              formatValue={(v) => formatCurrency(v)}
              formatTime={(t) => {
                const d = new Date(t)
                return granularity === 'yearly'
                  ? String(d.getUTCFullYear())
                  : d.toLocaleDateString('en-HK', { month: 'short', year: '2-digit' })
              }}
            />
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export { CASHFLOW_MONTHS as OVERVIEW_CASHFLOW_MONTHS }
