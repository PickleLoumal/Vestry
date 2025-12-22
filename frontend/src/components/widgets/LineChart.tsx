import React from 'react'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler,
  type TooltipItem
} from 'chart.js'
import { Line } from 'react-chartjs-2'
import { Card } from '../ui/Card'
import { formatCurrency } from '../../lib/utils'
import type { LineChartWidget } from './types'

ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler
)

export const LineChart: React.FC<LineChartWidget> = ({
  title,
  data,
  x_axis = 'period',
  lines,
  currency,
}) => {
  // Swiss Style: Black, Emerald, Red
  const colors = {
    income: '#059669',  // Emerald-600
    expense: '#DC2626', // Red-600
    net: '#111111',     // Black
    default: '#111111', // Black
  }

  const chartData = {
    labels: data.map(d => d[x_axis]),
    datasets: (lines || ['value']).map(key => ({
      label: key.charAt(0).toUpperCase() + key.slice(1),
      data: data.map(d => d[key]),
      borderColor: colors[key as keyof typeof colors] || colors.default,
      backgroundColor: (colors[key as keyof typeof colors] || colors.default) + '10', // 10% opacity for area
      borderWidth: 1.5,
      pointRadius: 0,
      pointHoverRadius: 4,
      pointHoverBackgroundColor: colors[key as keyof typeof colors] || colors.default,
      pointHoverBorderColor: '#FFF',
      pointHoverBorderWidth: 2,
      tension: 0.1, // Minimal curve
      fill: true,
    })),
  }

  const options = {
    maintainAspectRatio: false,
    responsive: true,
    interaction: {
      intersect: false,
      mode: 'index' as const,
    },
    scales: {
      x: {
        grid: { display: false },
        ticks: {
          font: { family: '"Inter Variable", ui-sans-serif, system-ui, sans-serif', size: 10 },
          color: '#888888',
        },
        border: { display: true, color: '#E6E6E6' }
      },
      y: {
        grid: {
          color: '#F0F0F0',
          drawBorder: false,
        },
        ticks: {
          font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
          color: '#888888',
          padding: 8,
          callback: (value: any) => {
            if (currency === 'HKD') return new Intl.NumberFormat('en-US', { notation: "compact" }).format(value)
            return value
          }
        },
        border: { display: false }
      }
    },
    plugins: {
      legend: {
        position: 'bottom' as const,
        labels: {
          font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
          color: '#333333',
          usePointStyle: true,
          boxWidth: 6,
          padding: 20
        }
      },
      tooltip: {
        backgroundColor: '#111111',
        titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        padding: 10,
        cornerRadius: 0,
        displayColors: false,
        callbacks: {
          label: (context: TooltipItem<'line'>) => {
            const val = context.raw as number
            const formatted = currency === 'HKD' ? formatCurrency(val) : val.toLocaleString()
            return `${context.dataset.label}: ${formatted}`
          }
        }
      }
    }
  }

  return (
    <Card className="p-8 h-full flex flex-col min-h-[350px]">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#888] mb-6">
          {title}
        </div>
      )}
      <div className="flex-1 w-full">
        <Line options={options} data={chartData} />
      </div>
    </Card>
  )
}

