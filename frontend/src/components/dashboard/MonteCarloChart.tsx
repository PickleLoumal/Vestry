import type { MonteCarloResult } from '@/shared/api/types'
import { Chart, registerables } from 'chart.js'
import { useEffect, useRef } from 'react'
import { formatCurrency } from '../../lib/utils'

Chart.register(...registerables)

export interface MonteCarloChartProps {
  data: MonteCarloResult | undefined
}

export function MonteCarloChart({ data }: MonteCarloChartProps) {
  const chartRef = useRef<HTMLCanvasElement>(null)
  const chartInstance = useRef<Chart | null>(null)

  useEffect(() => {
    if (!chartRef.current || !data) return

    const ctx = chartRef.current.getContext('2d')
    if (!ctx) return

    if (chartInstance.current) {
      chartInstance.current.destroy()
    }

    chartInstance.current = new Chart(ctx, {
      type: 'line',
      data: {
        labels: data.simulated_paths.map((p) => `Year ${p.year}`),
        datasets: [
          {
            label: 'Optimistic (P90)',
            data: data.simulated_paths.map((p) => p.p90),
            borderColor: 'transparent',
            backgroundColor: 'rgba(24, 24, 27, 0.03)', // zinc-900 very light
            fill: '+1', // fill to next dataset (Median)
            pointRadius: 0,
            tension: 0.4,
          },
          {
            label: 'Median (P50)',
            data: data.simulated_paths.map((p) => p.p50),
            borderColor: '#18181b', // zinc-900
            backgroundColor: 'rgba(24, 24, 27, 0.05)',
            borderWidth: 1.5,
            fill: '+1', // fill to next dataset (P10)
            pointRadius: 0,
            tension: 0.4,
          },
          {
            label: 'Pessimistic (P10)',
            data: data.simulated_paths.map((p) => p.p10),
            borderColor: 'transparent',
            backgroundColor: 'transparent',
            fill: false,
            pointRadius: 0,
            tension: 0.4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            mode: 'index',
            intersect: false,
            backgroundColor: 'rgba(24, 24, 27, 0.95)',
            titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            padding: 12,
            callbacks: {
              label: (context) =>
                `${context.dataset.label}: ${formatCurrency(context.raw as number)}`,
            },
          },
        },
        scales: {
          y: {
            grid: { color: 'rgba(24, 24, 27, 0.03)' },
            ticks: {
              color: '#a1a1aa', // zinc-400
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
              callback: (value) => Number(value) / 1000 + 'k',
            },
            border: { display: false },
          },
          x: {
            grid: { display: false },
            ticks: {
              color: '#a1a1aa', // zinc-400
              font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 },
            },
            border: { display: false },
          },
        },
        interaction: {
          mode: 'nearest',
          axis: 'x',
          intersect: false,
        },
      },
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [data])

  if (!data) return null

  return (
    <div className="relative h-full w-full">
      <canvas ref={chartRef}></canvas>
    </div>
  )
}
