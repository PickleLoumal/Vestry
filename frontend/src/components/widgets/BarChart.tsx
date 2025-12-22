import React from 'react'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  Title,
  Tooltip,
  Legend,
  type TooltipItem
} from 'chart.js'
import { Bar } from 'react-chartjs-2'
import { formatCurrency } from '../../lib/utils'
import type { BarChartWidget } from './types'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend)

export const BarChart: React.FC<BarChartWidget> = ({
  title,
  data,
  x_axis = 'period',
  bars,
  currency,
}) => {
  const colors = {
    income: '#059669',
    expense: '#DC2626',
    net: '#111111',
    default: '#111111',
  }

  const chartData = {
    labels: data.map(d => d[x_axis]),
    datasets: (bars || ['value']).map(key => ({
      label: key.charAt(0).toUpperCase() + key.slice(1),
      data: data.map(d => d[key]),
      backgroundColor: colors[key as keyof typeof colors] || colors.default,
      borderRadius: 0,
      barThickness: 16,
    })),
  }

  const options = {
    maintainAspectRatio: false,
    responsive: true,
    scales: {
      x: {
        grid: { display: false },
        ticks: {
          font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 9 },
          color: '#AAA',
        },
        border: { display: true, color: '#F0F0F0' }
      },
      y: {
        grid: { color: '#F9F9F9', drawBorder: false },
        ticks: {
          font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 9 },
          color: '#AAA',
          callback: (value: any) => currency === 'HKD' 
            ? new Intl.NumberFormat('en-US', { notation: "compact" }).format(value)
            : value
        },
        border: { display: false }
      }
    },
    plugins: {
      legend: {
        position: 'bottom' as const,
        labels: {
          font: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 9 },
          color: '#666',
          usePointStyle: true,
          boxWidth: 4,
          padding: 15
        }
      },
      tooltip: {
        backgroundColor: '#111',
        titleFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        bodyFont: { family: 'ui-monospace, "SF Mono", SFMono-Regular, monospace', size: 10 },
        padding: 8,
        cornerRadius: 0,
        displayColors: false,
      }
    }
  }

  return (
    <div className="w-full py-4">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] mb-6">
          {title}
        </div>
      )}
      <div className="h-[240px] w-full">
        <Bar options={options} data={chartData} />
      </div>
    </div>
  )
}
