import { yearStartUtcMs } from '@/lib/livelineTime'
import { formatCurrency } from '@/lib/utils'
import type { MonteCarloResult } from '@/shared/api/types'
import { Liveline, type LivelineSeries } from 'liveline'
import { useMemo } from 'react'

export interface MonteCarloChartProps {
  data: MonteCarloResult | undefined
}

export function MonteCarloChart({ data }: MonteCarloChartProps) {
  const { lineData, lineValue, series } = useMemo(() => {
    if (!data?.simulated_paths?.length) {
      return {
        lineData: [] as { time: number; value: number }[],
        lineValue: 0,
        series: [] as LivelineSeries[],
      }
    }
    const paths = [...data.simulated_paths].sort((a, b) => a.year - b.year)
    const toPoints = (pick: (p: (typeof paths)[0]) => number) =>
      paths.map((p) => ({
        time: yearStartUtcMs(p.year),
        value: pick(p),
      }))
    const p50 = toPoints((p) => p.p50)
    const p90 = toPoints((p) => p.p90)
    const p10 = toPoints((p) => p.p10)
    const last = p50[p50.length - 1]
    return {
      lineData: p50,
      lineValue: last?.value ?? 0,
      series: [
        {
          id: 'p90',
          label: 'P90',
          color: 'rgba(24, 24, 27, 0.35)',
          data: p90,
          value: p90[p90.length - 1]?.value ?? 0,
        },
        {
          id: 'p10',
          label: 'P10',
          color: 'rgba(24, 24, 27, 0.35)',
          data: p10,
          value: p10[p10.length - 1]?.value ?? 0,
        },
      ],
    }
  }, [data])

  if (!data) return null

  if (lineData.length === 0) {
    return (
      <div className="relative flex h-full w-full items-center justify-center text-sm text-zinc-400">
        No simulation paths
      </div>
    )
  }

  return (
    <div className="relative h-full w-full min-h-[200px]">
      <Liveline
        className="h-full w-full min-h-[200px]"
        theme="light"
        color="#18181b"
        data={lineData}
        value={lineValue}
        series={series}
        grid
        scrub
        badge={false}
        momentum={false}
        fill
        formatValue={(v) => formatCurrency(v)}
        formatTime={(t) => `Year ${new Date(t).getUTCFullYear()}`}
      />
    </div>
  )
}
