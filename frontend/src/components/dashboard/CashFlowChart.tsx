import { useEffect, useRef } from 'react'
import { Chart, registerables } from 'chart.js'
import { Card } from '../ui'
import { formatCurrency } from '../../lib/utils'
import type { CashFlowItem } from '@/shared/api/types'

Chart.register(...registerables)

export interface CashFlowChartProps {
  cashFlow: CashFlowItem[]
}

export function CashFlowChart({ cashFlow }: CashFlowChartProps) {
  const chartRef = useRef<HTMLCanvasElement>(null)
  const chartInstance = useRef<Chart | null>(null)

  useEffect(() => {
    if (!chartRef.current || cashFlow.length === 0) return

    const ctx = chartRef.current.getContext('2d')
    if (!ctx) return

    if (chartInstance.current) {
      chartInstance.current.destroy()
    }

    const labels = [...cashFlow.map(d => d.period), 'Total']
    
    let runningTotal = 0
    const waterfallData: [number, number][] = []
    const backgroundColors: string[] = []
    const borderColors: string[] = []

    cashFlow.forEach(d => {
      const start = runningTotal
      const change = d.net
      const end = runningTotal + change
      
      waterfallData.push([start, end])
      
      if (change >= 0) {
        backgroundColors.push('#8C6B50')
        borderColors.push('#4A3B32')
      } else {
        backgroundColors.push('rgba(196, 181, 168, 0.6)')
        borderColors.push('#8C6B50')
      }
      
      runningTotal = end
    })

    waterfallData.push([0, runningTotal])
    backgroundColors.push('#261C19')
    borderColors.push('#261C19')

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
            borderWidth: 1,
            barPercentage: 0.8,
            borderRadius: 2,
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
            backgroundColor: 'rgba(74, 59, 50, 0.95)',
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
        }
      }
    })

    return () => {
      if (chartInstance.current) {
        chartInstance.current.destroy()
      }
    }
  }, [cashFlow])

  return (
    <Card className="p-8">
      <div className="flex justify-between items-center mb-8">
        <h3 className="text-2xl font-sans italic text-brown-900">Cash Flow History</h3>
        <div className="flex gap-4 text-[10px] font-mono uppercase tracking-widest">
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-600 rounded-full"></span> Net
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-brown-900/20 rounded-full"></span> Inc
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 bg-red-800/20 rounded-full"></span> Exp
          </span>
        </div>
      </div>
      <div className="relative h-64 w-full">
        <canvas ref={chartRef}></canvas>
      </div>
      <div className="mt-8 border-t border-brown-900/5 pt-6 text-xs text-brown-900/50 font-mono">
        Visualization of monthly income, expenses, and net position over the last 12 months.
      </div>
    </Card>
  )
}

