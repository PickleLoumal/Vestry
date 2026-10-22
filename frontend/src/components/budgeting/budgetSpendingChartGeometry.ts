import { getNiceTickValues } from 'recharts'
import type { BudgetSpendingRow } from './budgetHistoryProjection'

export const SPENDING_CHART_TOP = 24
export const SPENDING_CHART_AXIS = 32

const finite = (value: number | null | undefined) =>
  value != null && Number.isFinite(value) ? value : null
export const roundChartCoordinate = (value: number) => Math.round(value * 10000) / 10000

/** Same two series and implicit linear domain as the existing activity BarChart. */
export function spendingChartData(rows: BudgetSpendingRow[], today: string) {
  const series = rows.map((row) => {
    const actual = finite(row.actual)
    const projected = finite(row.projected)
    return {
      total:
        row.date < today
          ? actual
          : row.date > today
            ? projected
            : actual != null && projected != null
              ? actual + projected
              : null,
      comparable: row.date === today ? actual : row.date < today ? finite(row.comparable) : null,
    }
  })
  const values = series
    .flatMap(({ total, comparable }) => [total, comparable])
    .filter((v): v is number => v != null)
  const min = Math.min(0, ...values)
  const max = Math.max(0, ...values)
  // Reuse Recharts' public scale helper; do not introduce a different financial
  // scale or a second approximation of its tick rounding.
  const ticks = getNiceTickValues([min, max], 5, true, 'adaptive')
  const domain: [number, number] = [Math.min(min, ticks[0]), Math.max(max, ticks[ticks.length - 1])]
  return { series, domain }
}

export function spendingChartColumns(rawWidth: number, count: number) {
  const width = Math.round(rawWidth)
  const reservedRight = Math.min(rawWidth / 6, Math.max(0, rawWidth - count * 28))
  const band = (width - reservedRight) / Math.max(1, count)
  let barWidth = Math.max(6, Math.min(40, ((rawWidth - reservedRight) / Math.max(1, count)) * 0.58))
  let gap = -barWidth
  let total = barWidth
  // Match the existing two explicit-size series, including very narrow widths.
  if (total >= band) {
    total = barWidth * 2
    gap = 0
  }
  if (total >= band && band > 0) {
    barWidth = band * 0.45
    total = barWidth * 2
  }
  const offset = Math.trunc((band - total) / 2)
  return { width, band, barWidth, offset, comparisonOffset: offset + barWidth + gap }
}

export function spendingChartY(value: number, height: number, domain: [number, number]) {
  const plotHeight = Math.max(0, Math.round(height) - SPENDING_CHART_TOP - SPENDING_CHART_AXIS)
  return SPENDING_CHART_TOP + (plotHeight * (domain[1] - value)) / (domain[1] - domain[0] || 1)
}

export function spendingBarGeometry(
  value: number,
  height: number,
  domain: [number, number],
  width: number,
  showZero: boolean
) {
  const baseline = spendingChartY(0, height, domain)
  const endpoint = spendingChartY(value, height, domain)
  const barHeight = value === 0 && showZero ? 2 : Math.abs(baseline - endpoint)
  return {
    y: roundChartCoordinate(value === 0 && showZero ? baseline - 2 : Math.min(baseline, endpoint)),
    height: roundChartCoordinate(barHeight),
    radius: Math.min(
      6,
      Math.abs(roundChartCoordinate(width)) / 2,
      Math.abs(roundChartCoordinate(barHeight)) / 2
    ),
  }
}
