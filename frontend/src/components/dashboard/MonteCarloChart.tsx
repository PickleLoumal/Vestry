import '@/lib/chartjsLineRegister'
import { formatCurrency } from '@/lib/utils'
import type { MonteCarloResult } from '@/shared/api/types'
import { useMemo } from 'react'
import { Line } from 'react-chartjs-2'

export interface MonteCarloChartProps {
  data: MonteCarloResult | undefined
}

type SimulationPathPoint = {
  year: number
  p10: number
  p50: number
  p90: number
}

export function MonteCarloChart({ data }: MonteCarloChartProps) {
  const chartPayload = useMemo(() => {
    if (!data?.simulated_paths?.length) {
      return { labels: [] as string[], p10: [] as number[], p50: [] as number[], p90: [] as number[] }
    }
    const paths = (data.simulated_paths as SimulationPathPoint[])
      .filter((p) => Number.isFinite(p.year))
      .sort((a, b) => a.year - b.year)
    return {
      labels: paths.map((p) => `Year ${p.year}`),
      p10: paths.map((p) => p.p10),
      p50: paths.map((p) => p.p50),
      p90: paths.map((p) => p.p90),
    }
  }, [data])

  if (!data) return null

  if (chartPayload.labels.length === 0) {
    return (
      <div className="relative flex h-full w-full items-center justify-center text-sm text-zinc-400">
        No simulation paths
      </div>
    )
  }

  return (
    <div className="relative h-full min-h-[200px] w-full">
      <Line
        data={{
          labels: chartPayload.labels,
          datasets: [
            {
              label: 'P90',
              data: chartPayload.p90,
              borderColor: 'rgba(24, 24, 27, 0.35)',
              backgroundColor: 'transparent',
              borderWidth: 1,
              pointRadius: 0,
              fill: false,
              tension: 0,
            },
            {
              label: 'P10',
              data: chartPayload.p10,
              borderColor: 'rgba(24, 24, 27, 0.35)',
              backgroundColor: 'transparent',
              borderWidth: 1,
              pointRadius: 0,
              fill: false,
              tension: 0,
            },
            {
              label: 'P50',
              data: chartPayload.p50,
              borderColor: '#18181b',
              backgroundColor: 'rgba(24, 24, 27, 0.06)',
              borderWidth: 2,
              pointRadius: 2,
              fill: true,
              tension: 0,
            },
          ],
        }}
        options={{
          responsive: true,
          maintainAspectRatio: false,
          interaction: { mode: 'index', intersect: false },
          plugins: {
            legend: {
              display: true,
              position: 'top',
              align: 'end',
              labels: {
                boxWidth: 10,
                color: '#71717a',
                font: { size: 10 },
              },
            },
            tooltip: {
              displayColors: true,
              callbacks: {
                label: (ctx) => `${ctx.dataset.label}: ${formatCurrency(Number(ctx.raw))}`,
              },
            },
          },
          scales: {
            x: {
              border: { display: false },
              grid: { display: false },
              ticks: {
                color: '#a1a1aa',
                font: { size: 10 },
                maxRotation: 0,
              },
            },
            y: {
              border: { display: false },
              grid: { color: 'rgba(24, 24, 27, 0.06)' },
              ticks: {
                color: '#a1a1aa',
                font: { size: 10, family: 'ui-monospace, "SF Mono", monospace' },
                callback: (value) => formatCurrency(Number(value)),
              },
            },
          },
        }}
      />
    </div>
  )
}
