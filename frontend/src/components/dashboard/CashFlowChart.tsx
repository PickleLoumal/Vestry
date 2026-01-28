import { useEffect, useRef } from 'react'
import { Chart, registerables } from 'chart.js'
import { formatCurrency } from '../../lib/utils'
import type { CashFlowItem } from '@/shared/api/types'

Chart.register(...registerables)

export interface CashFlowChartProps {
  cashFlow: CashFlowItem[]
  /** Starting balance before the cash flow period. If provided, Total will equal current net worth */
  startingBalance?: number
}

export function CashFlowChart({ cashFlow, startingBalance = 0 }: CashFlowChartProps) {
  const chartRef = useRef<HTMLCanvasElement>(null)
  const chartInstance = useRef<Chart | null>(null)

  useEffect(() => {
    if (!chartRef.current || cashFlow.length === 0) return

    const ctx = chartRef.current.getContext('2d')
    if (!ctx) return

    if (chartInstance.current) {
      chartInstance.current.destroy()
    }

    // Sort by period ascending (oldest first) for correct chronological display
    const sortedCashFlow = [...cashFlow].sort((a, b) => a.period.localeCompare(b.period))

    const labels = [...sortedCashFlow.map(d => d.period), 'Total']
    
    // Start from the initial balance so Total equals current net worth
    let runningTotal = startingBalance
    const waterfallData: [number, number][] = []
    const backgroundColors: string[] = []
    const borderColors: string[] = []

    sortedCashFlow.forEach(d => {
      const start = runningTotal
      const change = d.net
      const end = runningTotal + change
      
      waterfallData.push([start, end])
      
      if (change >= 0) {
        backgroundColors.push('#059669') // emerald-600
        borderColors.push('#059669')
      } else {
        backgroundColors.push('#e11d48') // rose-600
        borderColors.push('#e11d48')
      }
      
      runningTotal = end
    })

    waterfallData.push([0, runningTotal])
    backgroundColors.push('#18181b') // zinc-900
    borderColors.push('#18181b')

    chartInstance.current = new Chart(ctx, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Cumulative Wealth',
            data: waterfallData,
            backgroundColor: backgroundColors,
            borderColor: borderColors,
            borderWidth: 0,
            barPercentage: 0.6,
            borderRadius: 1,
            borderSkipped: false
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { 
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(24, 24, 27, 0.95)',
            titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace' },
            padding: 12,
            cornerRadius: 2,
            displayColors: false,
            callbacks: {
              label: (context) => {
                const raw = context.raw as [number, number]
                const val = raw[1] - raw[0]
                if (context.dataIndex === (context.dataset.data?.length ?? 0) - 1) {
                  return `Total: ${formatCurrency(raw[1])}`
                }
                return `Net Change: ${formatCurrency(val)}`
              },
              afterLabel: (context) => {
                const raw = context.raw as [number, number]
                return `Cumulative: ${formatCurrency(raw[1])}`
              }
            }
          }
        },
        scales: {
          y: {
            grid: { color: 'rgba(24, 24, 27, 0.03)' },
            ticks: { 
              color: '#a1a1aa', 
              font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
              callback: (value) => Number(value) / 1000 + 'k'
            },
            border: { display: false }
          },
          x: {
            grid: { display: false },
            ticks: { 
              color: '#a1a1aa', 
              font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 } 
            },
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
  }, [cashFlow, startingBalance])

  return (
    <div className="relative h-full w-full">
      <canvas ref={chartRef}></canvas>
    </div>
  )
}
