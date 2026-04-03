import type { ShockCase } from '@/shared/api/types'
import { Chart, registerables } from 'chart.js'
import { useEffect, useRef } from 'react'
import { formatCurrency } from '../../lib/utils'

Chart.register(...registerables)

export interface StressTestChartProps {
  shockCase: ShockCase | null
  baseBurn: number
}

export function StressTestChart({ shockCase, baseBurn }: StressTestChartProps) {
  const chartRef = useRef<HTMLCanvasElement>(null)
  const chartInstance = useRef<Chart | null>(null)

  useEffect(() => {
    if (!chartRef.current || !shockCase) return

    const ctx = chartRef.current.getContext('2d')
    if (!ctx) return

    if (chartInstance.current) {
      chartInstance.current.destroy()
    }

    chartInstance.current = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: ['Income', 'Expense', 'Net'],
        datasets: [
          {
            label: 'Baseline',
            data: [shockCase.baseline_income, shockCase.baseline_expense, shockCase.baseline_net],
            backgroundColor: '#18181b', // zinc-900
            borderRadius: 1,
            barPercentage: 0.5,
          },
          {
            label: 'Shock',
            data: [shockCase.shock_income, shockCase.shock_expense, shockCase.shock_net],
            backgroundColor: '#a1a1aa', // zinc-400
            borderRadius: 1,
            barPercentage: 0.5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: {
            grid: { color: 'rgba(24, 24, 27, 0.03)' },
            ticks: {
              color: '#a1a1aa',
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
              callback: (value) => Number(value) / 1000 + 'k',
            },
            border: { display: false },
          },
          x: {
            grid: { display: false },
            ticks: {
              color: '#a1a1aa',
              font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 },
            },
            border: { display: false },
          },
        },
      },
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [shockCase])

  const shockPct = shockCase ? (shockCase.expense_increase_pct * 100).toFixed(0) : '--'

  return (
    <div className="h-full flex flex-col">
      <div className="flex-1 relative min-h-0">
        <canvas ref={chartRef}></canvas>
      </div>
      <div className="grid grid-cols-2 gap-8 mt-8 border-t border-zinc-100 pt-6">
        <div>
          <div className="text-[10px] uppercase tracking-widest text-zinc-400 mb-1">
            Baseline Burn
          </div>
          <div className="text-xl font-light text-zinc-900">{formatCurrency(baseBurn)}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-widest text-zinc-400 mb-1">
            Shock Burn (+{shockPct}%)
          </div>
          <div className="text-xl font-light text-rose-600">
            {shockCase ? formatCurrency(shockCase.shock_expense) : '--'}
          </div>
        </div>
      </div>
    </div>
  )
}
