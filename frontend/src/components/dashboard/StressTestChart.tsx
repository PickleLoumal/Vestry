import { useEffect, useRef } from 'react'
import { Chart, registerables } from 'chart.js'
import { Card } from '../ui'
import { formatCurrency } from '../../lib/utils'
import type { ShockCase } from '@/shared/api/types'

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
            backgroundColor: '#4A3B32',
            borderRadius: 2,
            barPercentage: 0.6
          },
          {
            label: 'Shock',
            data: [shockCase.shock_income, shockCase.shock_expense, shockCase.shock_net],
            backgroundColor: '#C4B5A8',
            borderRadius: 2,
            barPercentage: 0.6
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: {
            grid: { color: 'rgba(38, 28, 25, 0.05)' },
            ticks: { 
              color: '#8C6B50', 
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
              callback: (value) => Number(value) / 1000 + 'k'
            },
            border: { display: false }
          },
          x: {
            grid: { display: false },
            ticks: { color: '#4A3B32', font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif' } },
            border: { display: false }
          }
        }
      }
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [shockCase])

  const shockPct = shockCase ? (shockCase.expense_increase_pct * 100).toFixed(0) : '--'

  return (
    <Card className="p-8">
      <div className="flex justify-between items-center mb-8">
        <h3 className="text-2xl font-sans italic text-brown-900">Stress Test Simulation</h3>
        <div className="flex gap-4 text-[10px] font-mono uppercase tracking-widest">
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-900 rounded-full"></span> Baseline
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-400 rounded-full"></span> Shock
          </span>
        </div>
      </div>
      <div className="relative h-64 w-full">
        <canvas ref={chartRef}></canvas>
      </div>
      <div className="grid grid-cols-2 gap-8 mt-8 border-t border-brown-900/5 pt-6">
        <div>
          <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-1">Baseline Burn</div>
          <div className="text-2xl font-sans text-brown-900">{formatCurrency(baseBurn)}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-1">
            Shock Burn (+{shockPct}%)
          </div>
          <div className="text-2xl font-sans text-red-800">
            {shockCase ? formatCurrency(shockCase.shock_expense) : '--'}
          </div>
        </div>
      </div>
    </Card>
  )
}

