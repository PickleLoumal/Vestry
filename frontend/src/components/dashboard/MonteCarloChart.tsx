import { useEffect, useRef } from 'react'
import { Chart, registerables } from 'chart.js'
import { Card } from '../ui'
import { formatCurrency } from '../../lib/utils'
import type { MonteCarloResult } from '@/shared/api/types'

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
        labels: data.simulated_paths.map(p => `Year ${p.year}`),
        datasets: [
          {
            label: 'Optimistic (P90)',
            data: data.simulated_paths.map(p => p.p90),
            borderColor: 'transparent',
            backgroundColor: 'rgba(140, 107, 80, 0.1)', // brown-600 very light
            fill: '+1', // fill to next dataset (Median)
            pointRadius: 0,
            tension: 0.4
          },
          {
            label: 'Median (P50)',
            data: data.simulated_paths.map(p => p.p50),
            borderColor: '#8C6B50', // brown-600
            backgroundColor: 'rgba(140, 107, 80, 0.1)',
            borderWidth: 2,
            fill: '+1', // fill to next dataset (P10)
            pointRadius: 0,
            tension: 0.4
          },
          {
            label: 'Pessimistic (P10)',
            data: data.simulated_paths.map(p => p.p10),
            borderColor: 'transparent',
            backgroundColor: 'transparent',
            fill: false,
            pointRadius: 0,
            tension: 0.4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { 
          legend: { display: false },
          tooltip: {
            mode: 'index',
            intersect: false,
            backgroundColor: 'rgba(74, 59, 50, 0.95)',
            titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            padding: 12,
            callbacks: {
              label: (context) => `${context.dataset.label}: ${formatCurrency(context.raw as number)}`
            }
          }
        },
        scales: {
          y: {
            grid: { color: 'rgba(38, 28, 25, 0.05)' },
            ticks: { 
              color: '#8C6B50', 
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
              callback: (value) => Number(value) / 1000 + 'k'
            },
            border: { display: false }
          },
          x: {
            grid: { display: false },
            ticks: { 
              color: '#4A3B32', 
              font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 } 
            },
            border: { display: false }
          }
        },
        interaction: {
          mode: 'nearest',
          axis: 'x',
          intersect: false
        }
      }
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [data])

  if (!data) return null

  return (
    <Card className="p-8">
      <div className="flex justify-between items-center mb-8">
        <h3 className="text-2xl font-sans italic text-brown-900">Monte Carlo Projection</h3>
        <div className="flex gap-4 text-[10px] font-mono uppercase tracking-widest">
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-600 rounded-full"></span> Median
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-600/20 rounded-full"></span> Confidence
          </span>
        </div>
      </div>
      <div className="relative h-64 w-full">
        <canvas ref={chartRef}></canvas>
      </div>
      <div className="mt-8 border-t border-brown-900/5 pt-6 grid grid-cols-3 gap-4 text-center">
        <div>
          <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-1">Iterations</div>
          <div className="font-mono text-brown-900">{data.iterations.toLocaleString()}</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-1">Success Rate</div>
          <div className="font-mono text-green-700">{(data.success_rate * 100).toFixed(1)}%</div>
        </div>
        <div>
          <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-1">Median End</div>
          <div className="font-mono text-brown-900">{formatCurrency(data.median_outcome)}</div>
        </div>
      </div>
    </Card>
  )
}

